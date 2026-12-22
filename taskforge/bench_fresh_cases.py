"""Second, independent collection authored after the field binding changes."""

from .bench_novel_cases import Probe


def fresh():
    return [
        Probe("badge", "值守名单里，编号是 B219 的人在哪个窗口？只交付窗口代号。",
              {"lobby.csv": "badge,window,role\nB912,Q1,guide\nB219,N8,desk\nB291,A4,desk"},
              ("N8",), "table"),
        Probe("seed", "请核对 species 为 iris 的那行，给出 supplier。",
              {"seed.csv": "species,supplier,batch\nlotus,Ivy,J7\niris,Bay,N2\nrose,Lee,M6"},
              ("Bay",), "table"),
        Probe("museum", "只想知道 archive 里面 west 分区的 code 值。",
              {"zones.json": '{"archive":{"east":{"code":"C12"},"west":{"code":"C81"}},"code":"X4"}'},
              ("C81",), "json"),
        Probe("train", "帮我把提到 TR-482 的原文摘一行出来。",
              {"dispatch.md": "TR-284 延误十分钟\nTR-482 已换到 9 号站台\nTR-428 取消"},
              ("TR-482 已换到 9 号站台",), "text"),
        Probe("cards", "两份场馆信息里的 gate 各是多少？各交一项。",
              {"main.json": '{"gate":"B2","seat":"79"}', "side.json": '{"gate":"K4","seat":"81"}'},
              ("B2", "K4"), "multi"),
        Probe("battery", "这两个文件中 wh 一共消耗了多少？要合计值。",
              {"morning.csv": "part,wh\nA,18.67\nB,7.99\n", "evening.csv": "part,wh\nC,6.51\nD,2.6\n"},
              ("35.77",), "multi"),
        Probe("margin", "先取预算 budget，再取支出 spent，算出还剩多少。只交付差额。",
              {"finance.json": '{"budget":450,"spent":128.45}'}, ("321.55",), "arithmetic"),
        Probe("unlisted", "请查找夹带编号 CLAY-510 的原文，没记录请停止。",
              {"notices.log": "CLAY-501 scheduled\nCLAY-150 rejected"}, (), "negative"),
    ]
