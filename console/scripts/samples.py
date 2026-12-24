"""Run only committed examples in a new empty workspace, stopping before any approval."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from taskforge.console_jobs import build_job, public_view, PRESETS
from taskforge.local import MODEL, local_model
from taskforge.workflow import execute


def capture():
    samples = []
    with TemporaryDirectory(dir="var") as scratch, local_model() as model:
        for key in ("investigation", "files", "plan", "audit"):
            job = build_job({"kind": key, "mode": "local"}, ["local"])
            run = execute(Path(scratch), key, "start", job=job, model=model)
            if key == "plan":
                run = execute(Path(scratch), key, "resume")
            print(key, run["status"], len(run["steps"]), flush=True)
            if run["status"] != "awaiting_approval":
                raise ValueError("Keep the previous gallery until the new examples have been checked.")
            samples.append(dict(public_view(run), title=PRESETS[key][0], source=PRESETS[key][2], model=MODEL))
    Path("console/src/samples.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")


if __name__ == "__main__":
    capture()
