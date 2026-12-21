import sys
from pathlib import Path
import unittest
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "filter_plugins"))
from patch_report import (build_patch_report, parse_nevra, parse_result,
                          make_patch_window, select_patch_transactions)

WINDOW = make_patch_window(24, end="2026-12-21T10:00:15Z")
HEADER = "ID | Command line | Date and time | Action(s) | Altered\n" + "-"*79 + "\n"

def tx(tid, lines, date="Mon Dec 21 09:00:00 2026", code="Success"):
    return f"""Transaction ID : {tid}
Begin time     : {date}
Return-Code    : {code}
Command Line   : update -y
Packages Altered:
{lines}
"""

def host(rows, details=()):
    listing = {"rc": 0, "stdout": HEADER + "\n".join(f"{i} | update -y | {d} | U | 2" for i,d in rows)}
    return {"patch_history_list": listing, "patch_history_details":
            {"rc": 0, "stdout": ("\n"+"-"*79+"\n").join(details)}}

def report(data, window=WINDOW):
    return build_patch_report(list(data), data, window)

class TestReport(unittest.TestCase):
    def test_default_rolling_window(self):
        w = make_patch_window(now=datetime(2026,12,21,10,0,15,tzinfo=timezone.utc))
        self.assertEqual(w, WINDOW)
        self.assertEqual(w["start"], "2026-12-20T10:00:15+00:00")

    def test_explicit_window_timezone(self):
        w = make_patch_window(24, "2026-12-20T11:00:00+01:00", "2026-12-21T11:00:00+01:00")
        self.assertEqual(w["start"], "2026-12-20T10:00:00+00:00")
        with self.assertRaises(ValueError):
            make_patch_window(0, end="2026-12-21T10:00:00Z")

    def test_multiple_transactions_and_repeated_action(self):
        a = "    Upgrade openssl-1:3.2.2-6.el9.x86_64 @baseos\n    Upgraded openssl-1:3.2.2-5.el9.x86_64"
        h = host([(1,"2026-12-21 08:00"),(2,"2026-12-21 09:00")],
                 [tx(1,a+"\n    Install kernel-5.14.0-503.el9.x86_64",
                     "Mon Dec 21 08:00:00 2026"),tx(2,a)])
        r = report({"a":h,"b":host([(3,"2026-12-21 09:00")],[tx(3,a)])})
        self.assertEqual(r["total_transactions"],3)
        self.assertEqual(r["total_changes"],4)
        self.assertEqual(r["packages"][0]["events"],3)
        self.assertEqual(r["packages"][0]["count"],2)
        self.assertEqual(r["packages"][0]["label"],"ALL HOSTS")
        self.assertEqual(r["packages"][0]["version"],"1:3.2.2-6.el9")

    def test_boundaries_exact_seconds(self):
        h = host([(1,"2026-12-20 10:00"),(2,"2026-12-20 10:00"),
                  (3,"2026-12-21 10:00"),(4,"2026-12-21 10:00"),(5,"2026-12-20 09:59")],
                 [tx(1,"    Install a-1-1.noarch","Sun Dec 20 10:00:14 2026"),
                  tx(2,"    Install b-1-1.noarch","Sun Dec 20 10:00:15 2026"),
                  tx(3,"    Install c-1-1.noarch","Mon Dec 21 10:00:14 2026"),
                  tx(4,"    Install d-1-1.noarch","Mon Dec 21 10:00:15 2026")])
        plan=select_patch_transactions(h["patch_history_list"],WINDOW)
        self.assertEqual(plan["ids"],["1","2","3","4"])
        r=report({"a":h})
        self.assertEqual(r["total_transactions"],2)
        self.assertEqual({p["name"] for p in r["packages"]},{"b","c"})

    def test_no_activity_vs_unreachable(self):
        r=report({"a":host([(1,"2026-11-21 09:00")]),
                  "b":{"patch_history_list":{"unreachable":True}},
                  "c":host([(2,"2026-12-21 09:00")],[tx(2,"    Install a-1-1.noarch")])})
        self.assertEqual(r["complete_hosts"],2)
        self.assertEqual(r["no_activity_hosts"],1)
        self.assertEqual(r["packages"][0]["matrix"],["no","unknown","yes"])

    def test_missing_detail(self):
        r=report({"a":host([(1,"2026-12-21 09:00"),(2,"2026-12-21 09:00")],
                           [tx(1,"    Install a-1-1.noarch")])})
        self.assertEqual(r["complete_hosts"],0)
        self.assertIn("Missing detail for transaction 2",r["host_summary"][0]["detail"])
        self.assertEqual(r["total_changes"],1)

    def test_failed_tx_and_successful_tx(self):
        r=report({"a":host([(1,"2026-12-21 09:00"),(2,"2026-12-21 09:00")],
                           [tx(1,"    Install a-1-1.noarch",code="Failure: 1"),
                            tx(2,"    Install b-1-1.noarch")])})
        self.assertEqual(r["total_transactions"],2)
        self.assertEqual(r["successful_transactions"],1)
        self.assertEqual(r["total_changes"],1)
        self.assertEqual(r["complete_hosts"],0)

    def test_unknown_list_not_no_activity(self):
        for stdout in ["", "No transactions", HEADER+"    123 | update | invalid | U | 2"]:
            r=report({"a":{"patch_history_list":{"rc":0,"stdout":stdout}}})
            self.assertEqual(r["complete_hosts"],0)
            self.assertEqual(r["no_activity_hosts"],0)

    def test_more_than_twenty_ids(self):
        h=host([(i,"2026-12-21 09:00") for i in range(1,31)])
        self.assertEqual(len(select_patch_transactions(h["patch_history_list"],WINDOW)["ids"]),30)

    def test_partial_parser(self):
        s, changes=parse_result("a",{"rc":0,"stdout":tx(1,"    Install a-1-1.noarch\n    Unsupported b-1-1.noarch")},None)
        self.assertEqual(s["status"],"Parse incomplete")
        self.assertEqual(len(changes),1)

    def test_scriptlet_not_parsed(self):
        s, changes=parse_result("a",{"rc":0,"stdout":tx(1,"    Erase a-1-1.noarch\nScriptlet output:\n    Install fake-1-1.noarch")},None)
        self.assertEqual(s["status"],"Success")
        self.assertEqual(len(changes),1)

    def test_nevra(self):
        self.assertEqual(parse_nevra("kernel-core-5.14.0-503.el9.x86_64"),
                         ("kernel-core","5.14.0-503.el9","x86_64"))

if __name__ == "__main__":
    unittest.main()
