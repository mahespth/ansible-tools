"""Render an example with synthetic records; requires Jinja2."""
from pathlib import Path
import sys
from jinja2 import Environment, FileSystemLoader, StrictUndefined

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "filter_plugins"))
from patch_report import build_patch_report, make_patch_window

hosts = [f"rhel-prod-{i:02d}.example.com" for i in range(1, 8)]
window = make_patch_window(24, end="2026-12-21T12:00:00Z")
header = "ID | Command line | Date and time | Action(s) | Altered\n" + "-"*79 + "\n"
common = """    Install  kernel-5.14.0-503.23.1.el9.x86_64 @baseos
    Upgrade  openssl-1:3.2.2-6.el9.x86_64 @baseos
    Upgraded openssl-1:3.2.2-5.el9.x86_64 @@System
    Upgrade  glibc-2.34-125.el9.x86_64 @baseos
    Upgrade  systemd-252-46.el9.x86_64 @baseos
"""

def txn(tid, time, lines, command):
    return f"""Transaction ID : {tid}
Begin time     : Mon Dec 21 {time}:00 2026
Return-Code    : Success
Command Line   : {command}
Packages Altered:
{lines}"""

data = {}
for i, host in enumerate(hosts, 1):
    if i == 6:
        data[host] = {"patch_history_list": {"unreachable": True, "msg": "Example: SSH unavailable"}}
        continue
    if i == 7:
        data[host] = {"patch_history_list": {"rc":0, "stdout": header+"100 | update | 2026-12-01 08:00 | U | 1"}}
        continue
    tid = 140 + i*2
    lines = common
    if i <= 4:
        lines += "    Upgrade curl-7.76.1-31.el9.x86_64 @baseos\n"
    list_rows = [f"{tid} | update -y | 2026-12-21 09:00 | I, U | 5"]
    detail_rows = [txn(tid, "09:00", lines, "update -y")]
    if i <= 2:
        list_rows.append(f"{tid+1} | update httpd | 2026-12-21 10:30 | U | 1")
        detail_rows.append(txn(tid+1, "10:30", "    Upgrade httpd-2.4.62-1.el9.x86_64 @appstream", "update httpd"))
    if i == 3:
        list_rows.append(f"{tid+1} | update postgresql | 2026-12-21 10:30 | U | 1")
        detail_rows.append(txn(tid+1, "10:30", "    Upgrade postgresql-13.18-1.el9.x86_64 @appstream", "update postgresql"))
    data[host] = {"patch_history_list": {"rc":0,"stdout":header+"\n".join(list_rows)},
                  "patch_history_details":{"rc":0,"stdout":("\n"+"-"*79+"\n").join(detail_rows)}}
report = build_patch_report(hosts, data, window)
report["generated"] = "2026-12-21 12:00:00 UTC (synthetic example)"
env = Environment(loader=FileSystemLoader(root / "templates"), undefined=StrictUndefined)
html = env.get_template("patch_report.html.j2").render(
    patch_report=report, target_group="production — synthetic example", matrix_max_hosts=15)
(root / "examples" / "sample_report.html").write_text(html, encoding="utf-8")
print("Rendered examples/sample_report.html")
