"""Controller-side DNF 4 history parser and compact report aggregation."""
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

# Old sides of a paired action are not new package changes.
OLD_ACTIONS = {"Upgraded", "Downgraded", "Reinstalled"}
NEW_ACTIONS = {
    "Upgrade", "Install", "Installed", "Downgrade", "Reinstall",
    "Erase", "Remove", "Removed", "Obsoleted", "Obsoleting",
    "Obsolete", "Reason Change", "Reason change", "Dep-Install",
}
ALIASES = {"Installed": "Install", "Remove": "Erase", "Removed": "Erase",
           "Obsoleting": "Obsolete", "Dep-Install": "Install", "Reason change": "Reason Change"}
ACTION_RE = re.compile(
    r"^\s+(" + "|".join(re.escape(x) for x in sorted(OLD_ACTIONS | NEW_ACTIONS,
                                                    key=len, reverse=True))
    + r")\s+(\S+)(?:\s+.*)?$"
)


def field(output, label):
    m = re.search(r"^" + re.escape(label) + r"[ \t]*:[ \t]*(.*)$", output, re.M)
    return m.group(1).strip() if m else ""


def parse_nevra(nevra):
    name, version, release_arch = nevra.rsplit("-", 2)
    release, arch = release_arch.rsplit(".", 1)
    if not all((name, version, release, arch)) or not re.fullmatch(r"[a-zA-Z0-9_]+", arch):
        raise ValueError("Invalid NEVRA")
    return name, version + "-" + release, arch


def iso_cutoff(value):
    if not value:
        return None
    try:
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError()
        return value.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise ValueError("Window timestamps must be ISO-8601 with an explicit timezone")


def parse_date(value):
    # LC_ALL=C, TZ=UTC. DNF 4 has used both ctime-style and day-first dates.
    value = re.sub(r"\s+(?:UTC|GMT|\+0000)$", "", value.strip())
    for fmt in ("%a %b %d %H:%M:%S %Y", "%a %d %b %Y %I:%M:%S %p",
                "%a %d %b %Y %H:%M:%S", "%a %b %d %Y %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def parse_result(host, result, cutoff):
    s = dict(hostname=host, transaction="", date="", command="", status="Unknown",
             count=0, detail="")
    if not result:
        s.update(status="Not collected", detail="No result returned")
        return s, set()
    if result.get("unreachable"):
        s.update(status="Unreachable", detail=str(result.get("msg", ""))[:350])
        return s, set()
    if result.get("rc") != 0 or result.get("failed"):
        s.update(status="Collection failed",
                 detail=str(result.get("stderr") or result.get("msg") or "")[:350])
        return s, set()

    out = result.get("stdout", "")
    s.update(transaction=field(out, "Transaction ID"),
             date=field(out, "Begin time"), command=field(out, "Command Line"))
    end = field(out, "Return-Code")
    if not s["transaction"] or not end:
        s.update(status="History unavailable", detail="Transaction ID or return code absent")
        return s, set()
    if end != "Success":
        s.update(status="Transaction failed", detail="DNF return code: " + end)
        return s, set()
    if cutoff:
        begin = parse_date(s["date"])
        if begin is None:
            s.update(status="Date unknown", detail="Cannot verify transaction time against cutoff")
            return s, set()
        if begin < cutoff:
            s.update(status="Before cutoff", detail="Selected transaction predates report_since")
            return s, set()

    section = re.search(r"^Packages Altered:\s*$", out, re.M)
    if not section:
        s.update(status="History format unknown", detail="Packages Altered section absent")
        return s, set()

    changes, unknown = set(), []
    for line in out[section.end():].splitlines():
        if not line.strip():
            continue
        if re.match(r"^\s*(?:Scriptlet output|Errors|Transaction performed with):", line):
            break
        m = ACTION_RE.match(line)
        if not m:
            unknown.append(line.strip())
            continue
        action, nevra = m.groups()
        if action in OLD_ACTIONS:
            continue
        try:
            changes.add((*parse_nevra(nevra), ALIASES.get(action, action)))
        except ValueError:
            unknown.append(line.strip())
    s["count"] = len(changes)
    if unknown or not changes:
        s.update(status="Parse incomplete", detail=(
            "Unrecognised lines: " + "; ".join(unknown) if unknown
            else "No supported package actions found"
        )[:350])
    else:
        s["status"] = "Success"
    return s, changes


def make_patch_window(hours=24, start="", end="", now=None):
    """Single controller clock; inclusive start, exclusive end, UTC."""
    end_dt = iso_cutoff(end) if end else (now or datetime.now(timezone.utc))
    end_dt = end_dt.astimezone(timezone.utc).replace(microsecond=0)
    if start:
        start_dt = iso_cutoff(start)
    else:
        try:
            hours = float(hours)
            if not 0 < hours <= 87600:
                raise ValueError()
            start_dt = end_dt - timedelta(hours=hours)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("report_window_hours must be positive and at most 87600")
    if start_dt >= end_dt:
        raise ValueError("report_window_start must precede report_window_end")
    return {"start": start_dt.isoformat(), "end": end_dt.isoformat()}


LIST_ROW = re.compile(
    r"^\s*(\d+)\s*\|.*?\|\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*\|"
)
LIST_HEADER = re.compile(r"^\s*ID\s*\|.*\|\s*Date\s+and\s+time\s*\|", re.I)
INFO_HEADER = re.compile(r"^Transaction ID[ \t]*:[ \t]*(.*)$", re.M)


def select_patch_transactions(result, window):
    """List has minute precision; fetch all overlapping minutes then refine."""
    plan = {"ids": [], "status": "Ready", "detail": ""}
    if not result:
        return dict(plan, status="Not collected", detail="No list result")
    if result.get("unreachable"):
        return dict(plan, status="Unreachable", detail=str(result.get("msg", ""))[:350])
    if result.get("rc") != 0 or result.get("failed"):
        return dict(plan, status="Collection failed",
                    detail=str(result.get("stderr") or result.get("msg") or "")[:350])
    start, end = iso_cutoff(window["start"]), iso_cutoff(window["end"])
    floor = start.replace(second=0, microsecond=0)
    ids, unknown = set(), []
    header = False
    for line in result.get("stdout", "").splitlines():
        if not line.strip() or re.fullmatch(r"\s*[-+|]+\s*", line):
            continue
        if LIST_HEADER.match(line):
            header = True
            continue
        m = LIST_ROW.match(line)
        if not m:
            unknown.append(line.strip())
            continue
        try:
            minute = datetime.strptime(m.group(2), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        except ValueError:
            unknown.append(line.strip())
            continue
        if floor <= minute < end:
            ids.add(m.group(1))
    plan["ids"] = sorted(ids, key=int)
    if not header:
        plan.update(status="History unavailable", detail="DNF history table header absent")
    elif unknown:
        plan.update(status="List incomplete", detail=("Unrecognised list lines: " + "; ".join(unknown))[:350])
    return plan


def split_transaction_details(output):
    """Individual ID requests produce distinct Transaction ID sections."""
    matches = list(INFO_HEADER.finditer(output))
    sections = {}
    for i, match in enumerate(matches):
        tid = match.group(1).strip()
        stop = matches[i+1].start() if i+1 < len(matches) else len(output)
        section = output[match.start():stop]
        # DNF separates sections with a horizontal line.
        section = re.sub(r"(?m)^-{20,}\s*$", "", section).rstrip()
        if tid in sections:
            raise ValueError("Duplicate detail block: " + tid)
        sections[tid] = section
    return sections


def collect_host(host, hv, window):
    plan = hv.get("patch_history_plan") or select_patch_transactions(hv.get("patch_history_list", {}), window)
    summary = dict(hostname=host, status="Unknown", detail="", count=0,
                   transactions=0, successful=0, transaction_ids=[])
    problems, tx_rows, events = [], [], Counter()
    ids = [str(i) for i in plan["ids"]]
    if plan["status"] != "Ready":
        problems.append(plan["status"] + ": " + plan["detail"])
        summary["status"] = plan["status"]
    if not ids:
        if not problems:
            summary["status"] = "No activity"
        summary["detail"] = "; ".join(problems)
        return summary, tx_rows, events

    details = hv.get("patch_history_details", {})
    if details.get("unreachable") or details.get("rc") != 0 or details.get("failed"):
        summary.update(status="Unreachable" if details.get("unreachable") else "Detail collection failed",
                       detail="; ".join(problems + [str(details.get("stderr") or details.get("msg") or "No detail result")])[:500],
                       transaction_ids=ids)
        return summary, tx_rows, events
    try:
        sections = split_transaction_details(details.get("stdout", ""))
    except ValueError as exc:
        summary.update(status="Detail parse failed", detail=str(exc), transaction_ids=ids)
        return summary, tx_rows, events
    start, end = iso_cutoff(window["start"]), iso_cutoff(window["end"])
    if set(sections) - set(ids):
        problems.append("Unexpected transaction detail IDs: " + ", ".join(sorted(set(sections) - set(ids))))
    for tid in ids:
        if tid not in sections:
            problems.append("Missing detail for transaction " + tid)
            continue
        section = sections[tid]
        begin = parse_date(field(section, "Begin time"))
        if begin is None:
            problems.append("Unknown begin time for transaction " + tid)
            summary["transaction_ids"].append(tid)
            tx_rows.append(dict(hostname=host, transaction=tid, date=field(section, "Begin time"),
                                command=field(section, "Command Line"), count=0,
                                status="Date unknown", detail="Cannot verify window"))
            continue
        if not start <= begin < end:
            continue  # Candidate minute touched boundary; exact timestamp is outside.
        row, changes = parse_result(host, {"rc": 0, "stdout": section}, None)
        tx_rows.append(row)
        summary["transaction_ids"].append(tid)
        summary["transactions"] += 1
        if row["status"] == "Success":
            summary["successful"] += 1
        else:
            problems.append("Transaction " + tid + ": " + row["status"])
        events.update(changes)
    summary["count"] = sum(events.values())
    if problems:
        summary["status"] = "Incomplete"
        summary["detail"] = "; ".join(problems)[:500]
    elif summary["transactions"]:
        summary["status"] = "Success"
    else:
        summary["status"] = "No activity"
    return summary, tx_rows, events


def build_patch_report(hosts, hostvars, window):
    hosts = sorted(set(hosts))
    packages = defaultdict(set)
    event_counts = Counter()
    summary, transactions = [], []
    for host in hosts:
        s, tx_rows, events = collect_host(host, hostvars[host], window)
        summary.append(s)
        transactions.extend(tx_rows)
        event_counts.update(events)
        for key in events:
            packages[key].add(host)

    complete = {h["hostname"] for h in summary if h["status"] in ("Success", "No activity")}
    unavailable = sorted(set(hosts) - complete)
    rows = []
    for key, members in packages.items():
        name, version, arch, action = key
        no_match = sorted(complete - members)
        unknown = sorted(set(unavailable) - members)
        if len(members) == len(hosts):
            label = "ALL HOSTS"
        elif complete and members == complete and unavailable:
            label = "ALL COMPLETE HOSTS"
        elif not unknown and len(no_match) < len(members):
            label = "ALL EXCEPT: " + ", ".join(no_match)
        else:
            label = ", ".join(sorted(members))
        rows.append(dict(name=name, version=version, arch=arch, action=action,
                         hosts=sorted(members), count=len(members), events=event_counts[key],
                         coverage=round(100 * len(members) / len(hosts)),
                         label=label, unknown=unknown, no_match=no_match,
                         matrix=["yes" if h in members else "no" if h in complete
                                 else "unknown" for h in hosts]))
    rows.sort(key=lambda r: (-r["count"], r["name"], r["arch"], r["version"], r["action"]))
    return dict(generated=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                window=window, hosts=hosts, host_summary=summary, transactions=transactions,
                packages=rows, total_hosts=len(hosts), complete_hosts=len(complete),
                active_hosts=sum(h["transactions"] > 0 for h in summary),
                no_activity_hosts=sum(h["status"] == "No activity" for h in summary),
                total_transactions=sum(h["transactions"] for h in summary),
                successful_transactions=sum(h["successful"] for h in summary),
                unavailable_hosts=unavailable,
                total_packages=len({(r["name"], r["arch"]) for r in rows}),
                total_changes=sum(event_counts.values()))


class FilterModule:
    def filters(self):
        return {"make_patch_window": make_patch_window,
                "select_patch_transactions": select_patch_transactions,
                "build_patch_report": build_patch_report}
