"""Rank a small task-scoped snapshot. No durable vectors or network calls."""

from contextlib import closing
from functools import lru_cache
from pathlib import Path
import re
import sqlite3

MODEL = "BAAI/bge-small-zh-v1.5"
WEIGHTS = Path("var/model/bge-small-zh-v1.5")
MIN_SIMILARITY = 0.48
TOP_GAP = 0.055
RRF_K = 60
INJECT_BOTH = 0.60
INJECT_DENSE = 0.65


def eligible(item):
    """A search result may be useful to inspect yet too weak for automatic injection."""
    reason = item.get("retrieval", {})
    if not reason or reason.get("exact") or reason.get("default"):
        return True
    if reason.get("vector_rank") is None:
        return False
    threshold = INJECT_BOTH if reason.get("bm25_rank") else INJECT_DENSE
    return reason["similarity"] >= threshold


def terms(text):
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold()):
        if word.isascii() or len(word) == 1:
            yield word
        else:
            yield from (word[i:i + 2] for i in range(len(word) - 1))


def lexical(query, documents):
    tokens = sorted(set(terms(query)))
    if not tokens or not documents:
        return []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, body)")
        db.executemany("INSERT INTO docs VALUES (?, ?)",
                       [(key, " ".join(terms(text))) for key, text in documents.items()])
        expression = " OR ".join(f'"{t}"' for t in tokens)
        return [row[0] for row in db.execute(
            "SELECT id FROM docs WHERE docs MATCH ? ORDER BY bm25(docs), id", (expression,))]


@lru_cache(maxsize=1)
def encoder(folder):
    if not (folder / "model_optimized.onnx").is_file():
        raise FileNotFoundError("本地 BGE 权重未安装。")
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=MODEL, specific_model_path=str(folder), threads=2,
                         cache_dir=str(folder.parent), local_files_only=True)


def similarities(query, documents):
    model = encoder(WEIGHTS.resolve())
    query_vector, = model.query_embed(query)
    vectors = model.passage_embed(list(documents.values()))
    return {key: float(vector @ query_vector)
            for key, vector in zip(documents, vectors, strict=True)}


def rank(question, documents, exact, method="hybrid"):
    """Return per-candidate evidence. Exact triggers have priority in the hybrid arm."""
    if method not in {"keyword", "bm25", "vector", "hybrid"}:
        raise ValueError("未知记忆检索模式。")
    info = {"requested": method, "used": method, "candidates": len(documents)}
    if not documents:
        info["used"] = "empty"
        return {}, info
    query = question[:1024]
    fulltext, cosine = [], {}
    if method in {"bm25", "hybrid"}:
        try:
            fulltext = lexical(query, documents)
        except sqlite3.Error as exc:
            info.update(used="keyword", fallback=type(exc).__name__)
    if info["used"] in {"vector", "hybrid"}:
        try:
            cosine = similarities(query, documents)
        except Exception as exc:
            # The optional ONNX provider defines its own classes for corrupt weights.
            info.update(used="keyword", fallback=type(exc).__name__)
    if info["used"] == "keyword":
        return {key: {"exact": True} for key in exact}, info

    floor = max(MIN_SIMILARITY, max(cosine.values(), default=0) - TOP_GAP)
    dense = sorted((k for k, score in cosine.items() if score >= floor),
                   key=lambda k: (-cosine[k], k))
    lexical_rank = {k: i for i, k in enumerate(fulltext, 1)}
    dense_rank = {k: i for i, k in enumerate(dense, 1)}
    agreement = lexical_rank.keys() & dense_rank.keys()
    matches = {}
    for key in documents:
        pinned = method == "hybrid" and key in exact
        # A single coincident bigram should not override an unrelated semantic score.
        if method == "hybrid" and not pinned and cosine.get(key, 0) < MIN_SIMILARITY:
            continue
        if method == "hybrid" and agreement and key not in agreement and not pinned:
            continue
        ranks = [r for r in (lexical_rank.get(key), dense_rank.get(key)) if r]
        if not (pinned or ranks):
            continue
        matches[key] = dict(exact=pinned, bm25_rank=lexical_rank.get(key), vector_rank=dense_rank.get(key),
                            similarity=round(cosine[key], 5) if key in cosine else None,
                            rrf=round(sum(1 / (RRF_K + r) for r in ranks), 8))
    return matches, info


def choose(question, candidates, *, threshold=False, method="hybrid"):
    """Rank notes and lessons together, retaining independent injection limits."""
    documents, exact = {}, []
    for key, item in candidates.items():
        if item.get("topic") == "threshold":
            # A threshold is an explicit setting, never a fuzzy default.
            if threshold or item["matched"]:
                exact.append(key)
            continue
        if item["matched"]:
            exact.append(key)
        if item["text"]:
            documents[key] = item["text"]
    matches, info = rank(question, documents, [k for k in exact if k in documents], method)
    selected = []
    for layer, limit in (("preference", 3), ("experience", 2)):
        options = []
        for key, item in candidates.items():
            entry = item["entry"]
            if entry["layer"] != layer:
                continue
            match = matches.get(key)
            if item.get("topic") == "threshold" and key in exact:
                match = dict(exact=True, required=threshold)
            if not match and item["text"]:
                continue
            options.append(dict(entry, retrieval=match or {"default": True}))
        # Ties preserve the scope, recency and name ordering in the snapshot.
        def priority(entry):
            reason = entry["retrieval"]
            return (reason.get("required", False), reason.get("exact", False), reason.get("rrf", 0))
        selected.extend(sorted(options, key=priority, reverse=True)[:limit])
    return selected, info
