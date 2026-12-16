"""Write the report as Markdown and as a web page."""
import html
import re
from collections import defaultdict

from .findings import LEVELS

SHOW = 5
STATUS = {"CONFIRMED": "Confirmed", "CHECK": "Needs a person to check"}


def order(findings):
    return sorted(findings, key=lambda f: (LEVELS.index(f["level"]), f["status"] != "CONFIRMED",
                                           f["area"] != "Security", f["title"], f["path"], f["line"]))


def place(f):
    return f"{f['path']}:{f['line']}" if f["line"] else f["path"]


def groups(findings):
    """The same problem in many places becomes one entry."""
    out = defaultdict(list)
    for f in order(findings):
        out[(f["level"], f["status"], f["title"])].append(f)
    return list(out.items())


def call_notes(data):
    notes, used = [], set()
    for (level, status, title), items in groups(data["findings"]):
        if level == "Low" or title in used:
            continue
        used.add(title)
        where = place(items[0]) + (f" and {len(items) - 1} more" if len(items) > 1 else "")
        lead = "" if status == "CONFIRMED" else "Please check: "
        notes.append((f"{lead}{title}, in {where}.", items[0]["fix"], items[0]["area"] == "Security"))
    return notes[:6]


def blocks(data):
    """The report as simple pieces, so both formats always say the same."""
    info, findings = data["profile"], data["findings"]
    count = [sum(f["level"] == level for f in findings) for level in LEVELS]
    sure = sum(f["status"] == "CONFIRMED" for f in findings)
    yield "h1", f"Review of {data['name']}"
    yield "p", f"Commit {data['commit'][:10] or 'none (not a Git repository)'}. Reviewed {data['date']}."
    yield "table", ([*LEVELS, STATUS["CONFIRMED"], STATUS["CHECK"]], [[*count, sure, len(findings) - sure]])
    yield "p", ("\"Confirmed\" means the files prove it. \"Needs a person to check\" means the pattern is there, "
                "but you must open the code and decide whether it is a real problem.")

    yield "h2", "Say this on the call"
    notes = call_notes(data)
    if notes:
        yield "list", [f"{text} Suggested fix: {fix}" + (" (Tell the owner privately.)" if private else "")
                       for text, fix, private in notes]
    else:
        yield "p", "The checks found no High or Medium problems. That is not proof that there are none."
    if info["good"]:
        yield "h2", "What is good"
        yield "list", info["good"]

    yield "h2", "Project at a glance"
    yield "table", (["What", "Found"], [
        ["Languages", ", ".join(f"{name} ({lines:,} lines)" for name, lines in info["languages"]) or "none"],
        ["Files read", f"{info['files_read']} of {info['files_total']}"],
        ["API endpoints (estimate)", info["routes"]],
        ["Test files", info["test_files"]],
        ["Commits", info["commits"]]])

    yield "h2", "Findings"
    if not findings:
        yield "p", "None."
    for (level, status, title), items in groups(findings):
        first = items[0]
        yield "h3", f"{level}: {title}"
        yield "p", f"Status: {STATUS[status]}. Found by: {first['source']}."
        for f in items[:SHOW]:
            yield "code", (f"{place(f)}   [id {f['id']}]", f["evidence"])
        if len(items) > SHOW:
            yield "p", f"And {len(items) - SHOW} more. See findings.json."
        yield "p", f"Why it matters: {first['why']}"
        yield "p", f"Fix: {first['fix']}"

    if data["rejected"]:
        yield "h2", "AI claims that were rejected"
        yield "p", "The AI said these, but the files do not support them. Do not repeat them on the call."
        yield "list", [f"{r['title']}: {r['reason']}." for r in data["rejected"]]

    yield "h2", "Questions to ask"
    yield "list", [f"{a['name']}: {a['question']}" + (f" (start at {a['start']})" if a["start"] else "")
                   for a in info["areas"]]

    yield "h2", "What was not checked"
    limits = ["The project was not started and its tests were not run.",
              "Passwords in unusual places can be missed.", *data["limits"]]
    if data["skipped"]:
        some = "; ".join(f"{path} ({reason})" for path, reason in data["skipped"][:6])
        limits.append(f"{len(data['skipped'])} files or folders were not read, for example: {some}. "
                      "The full list is in findings.json.")
    yield "list", limits


def markdown(data):
    def safe(value):
        return re.sub(r"([|\[\]*`])", r"\\\1", str(value)).replace("<", "&lt;").replace("\n", " ")

    out = []
    for kind, value in blocks(data):
        if kind in ("h1", "h2", "h3"):
            out.append("#" * int(kind[1]) + " " + safe(value))
        elif kind == "p":
            out.append(safe(value))
        elif kind == "list":
            out.append("\n".join("- " + safe(v) for v in value))
        elif kind == "table":
            head, rows = value
            out.append("\n".join(["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)] +
                                 ["| " + " | ".join(safe(c) for c in row) + " |" for row in rows]))
        elif kind == "code":
            out.append("\n".join("    " + row for row in [value[0], *value[1].splitlines()]))
            out.append("<!-- -->")   # keeps neighbouring code blocks apart
    return "\n\n".join(out) + "\n"


STYLE = """body{font:16px/1.55 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#1c2430;background:#fff}
h1{font-size:1.8rem;overflow-wrap:anywhere}h2{margin-top:2.2rem;border-bottom:1px solid #d5dbe3;padding-bottom:.3rem}
h3{margin:1.8rem 0 .3rem}table{border-collapse:collapse;display:block;overflow-x:auto}
td,th{border:1px solid #d5dbe3;padding:.4rem .7rem;text-align:left}
pre{background:#f3f5f8;padding:.6rem .8rem;overflow-x:auto;border-radius:6px;font-size:.85rem}
li{margin:.35rem 0;overflow-wrap:anywhere}
@media(prefers-color-scheme:dark){body{background:#14181f;color:#e3e8ef}pre{background:#1f2631}h2,td,th{border-color:#3a4452}}"""


def webpage(data):
    def e(value):
        return html.escape(str(value))

    # Text from the reviewed project is escaped, and the page is not allowed to run or load anything.
    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
           "<meta name=\"viewport\" content=\"width=device-width\">"
           "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
           f"<title>Review of {e(data['name'])}</title><style>{STYLE}</style></head><body>"]
    for kind, value in blocks(data):
        if kind == "list":
            out.append("<ul>" + "".join(f"<li>{e(v)}</li>" for v in value) + "</ul>")
        elif kind == "table":
            head, rows = value
            out.append("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr>" +
                       "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in row) + "</tr>" for row in rows) + "</table>")
        elif kind == "code":
            out.append(f"<pre>{e(chr(10).join(v for v in value if v))}</pre>")
        else:
            out.append(f"<{kind}>{e(value)}</{kind}>")
    return "\n".join(out) + "</body></html>\n"
