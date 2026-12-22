"""Release check created after policy revision 3. Keep its first run separate from regressions."""

from .bench_novel_cases import Probe


def blind():
    return [
        Probe("notice", "麻烦从公告摘录涉及 ORBIT-29 的那行文字，完整保留。",
              {"bulletin.md": "# Night programme\nORBIT-92 moves to Friday\nORBIT-29 starts at 19:35\nROOM-29 closed"},
              ("ORBIT-29 starts at 19:35",), "text"),
        Probe("canteen", "菜单上第 3 行写了什么？",
              {"daily.txt": "豆花 4 元\n烧麦 5 元\n豆浆 2 元\n面条 9 元"}, ("豆浆 2 元",), "text"),
        Probe("tram", "我要工作日首班车的发车时刻。只交付时间。",
              {"times.json": '{"weekend":{"first":"07:50","last":"21:15"},"weekday":{"first":"05:45","last":"23:10"}}'},
              ("05:45",), "json"),
        Probe("boxes", "包裹 QE-731 最终放在哪个货架？只要编号。",
              {"bins.csv": "parcel,rack,mass_kg\nQE-173,H52,4.3\nQE-731,K12,3.7\nQE-317,K17,7.8\n"},
              ("K12",), "table"),
        Probe("signals", "状态 state 为 muted 的信道有几条？",
              {"channels.csv": "ch,state\nA,live\nB,muted\nC,live\nD,muted\nE,muted\nF,live\n"},
              ("3",), "aggregate"),
        Probe("compile", "两份编译清单的 seconds 合计是多少？只报最终秒数。",
              {"mac.csv": "name,seconds\nview,12.80\ncore,7.20\n", "linux.csv": "name,seconds\nview,6.55\ncore,8.95\n"},
              ("35.5",), "multi"),
        Probe("booking", "根据预约单里的 room 查房间清单，给我对应的投影设备 projector。",
              {"desk.json": '{"room":"S60","staff":"S33"}',
               "rooms.csv": "room,projector,floor\nS60,PR-5,4\nS33,PR-2,2\n"},
              ("PR-5",), "multi"),
        Probe("stamps", "检索 STAMP-77 所在原文行。如果没有匹配请停止。",
              {"dispatch.log": "STAMP-17 08:20\nSTAMP-70 08:30\nSTAMP-27 08:35"}, (), "negative"),
    ]
