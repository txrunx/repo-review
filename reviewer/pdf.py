"""Make the PDF files. Uses Edge or Chrome, so nothing is installed."""
import html
import os
import pathlib
import shutil
import subprocess
import tempfile
import time

from . import checks
from .findings import LEVELS
from .report import STATUS, call_notes, groups, place

STYLE = """
@page{size:A4;margin:18mm 17mm 18mm;@bottom-center{content:counter(page) " / " counter(pages);font:9pt 'Segoe UI',sans-serif;color:#5b6675}}
@page:first{margin:0;@bottom-center{content:none}}
*{box-sizing:border-box}
body{font:10.5pt/1.5 'Segoe UI',system-ui,sans-serif;color:#1c2733;margin:0;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.cover{height:296mm;padding:48mm 22mm 20mm;background:#123c4a;color:#fff;break-after:page;display:flex;flex-direction:column}
.cover p{font-size:13pt;margin:0 0 4mm;max-width:130mm;color:#d7e6ea}
.cover h1{font-size:34pt;line-height:1.12;margin:0 0 6mm;overflow-wrap:anywhere}
.cover .small{font-size:10pt;margin-top:auto;max-width:none}
.tiles{display:flex;gap:5mm;margin-top:16mm}.tile{border-top:1mm solid #7fc4cf;padding-top:3mm;flex:1}
.tile b{display:block;font-size:26pt;line-height:1.1}.tile span{font-size:10pt;color:#d7e6ea}
h1.part{font-size:21pt;line-height:1.2;margin:0 0 4mm;break-before:page;color:#123c4a}
h1.part.first{break-before:auto}
h2{font-size:14pt;margin:8mm 0 2mm;break-after:avoid;color:#123c4a}h3{font-size:11.5pt;margin:6mm 0 1.5mm;break-after:avoid}
p{margin:0 0 2.5mm}.lead{break-after:avoid}ul,ol{margin:0 0 3mm;padding-left:6mm}li{margin-bottom:1.8mm;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse;margin:2mm 0 4mm;font-size:9.5pt}thead{display:table-header-group}
th{text-align:left;background:#e6eff1;color:#123c4a}td,th{padding:1.8mm 2.2mm;border-bottom:.25mm solid #cfd8de;vertical-align:top;overflow-wrap:anywhere}
tr{break-inside:avoid}.box{width:8mm}.box i{display:block;width:4mm;height:4mm;border:.4mm solid #5b6675;border-radius:.7mm}
pre{font:9pt/1.45 Consolas,monospace;background:#f3f6f8;padding:2mm 3mm;margin:1mm 0 2.5mm;white-space:pre-wrap;overflow-wrap:anywhere;border-radius:1mm;break-inside:avoid}
.tag{display:inline-block;font-size:8.5pt;font-weight:600;padding:.3mm 2mm;border-radius:1mm;white-space:nowrap;background:#e7ebee;color:#42505e}
.High,.r0{background:#fbe0dc;color:#8d1f12}.Medium,.r1{background:#fdeccb;color:#744a00}.Low{background:#e3ebf5;color:#274a75}.r2{background:#dcf0e2;color:#175c31}
.check{break-inside:avoid;margin-bottom:6mm;padding-bottom:3mm;border-bottom:.25mm solid #cfd8de}.check h3{margin-top:0}
.pair{display:flex;gap:4mm}.pair div{flex:1;min-width:0}.pair span,.label{font-size:9pt;font-weight:600;color:#42505e}
.note{background:#eef5f6;padding:3mm 4mm;border-radius:1mm;margin:3mm 0 4mm;break-inside:avoid}.keep{background:#fdf3dc}
.flow{display:flex;flex-wrap:wrap;align-items:center;gap:2mm;margin:3mm 0 5mm;break-inside:avoid}.flow i{font-style:normal;color:#5b6675}
.flow span{border:.4mm solid #2c7686;border-radius:1.2mm;padding:1.6mm 3mm;font-weight:600;font-size:9.5pt}
.code{break-inside:avoid;margin:3mm 0 4mm}.code pre{border-left:.8mm solid #7fc4cf;border-radius:0}code{font:9pt Consolas,monospace}
.chapter h2{margin-top:5mm}.chapter .code{margin:2mm 0 3mm}.chapter p{margin-bottom:2mm}.chapter .note{margin:2.5mm 0 3mm;padding:2.4mm 4mm}.chapter td{padding:1.4mm 2.2mm}
.toc{font-size:12pt;margin-bottom:8mm}.toc a{color:#123c4a;text-decoration:none}
"""
RESULT_CLASS = {checks.PROBLEM: "r0", checks.LOOK: "r1", checks.CLEAR: "r2"}


def e(value):
    return html.escape(str(value))


def tag(text, kind=""):
    return f'<span class="tag {kind}">{e(text)}</span>'


def result_tag(result):
    return tag(result, RESULT_CLASS.get(result, ""))


def items(rows):
    return "<ul>" + "".join(f"<li>{e(r)}</li>" for r in rows) + "</ul>"


def table(head, rows):
    """Cells are HTML that is already escaped."""
    return ("<table><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr></thead><tbody>" +
            "".join("<tr>" + "".join(f"<td{' class=box' if c == BOX else ''}>{c}</td>" for c in row) + "</tr>" for row in rows) +
            "</tbody></table>")


BOX = "<i></i>"


def page(title, body):
    # No scripts and no outside files: the text of the reviewed project can only be shown, never run.
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>{e(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>")


def cover(title, text, tiles, data):
    cells = "".join(f'<div class="tile"><b>{e(n)}</b><span>{e(label)}</span></div>' for n, label in tiles)
    commit = f"Commit {data['commit'][:10]}" if data["commit"] else "Not a Git repository"
    return (f'<section class="cover"><h1>{e(title)}</h1><p>{e(text)}</p><div class="tiles">{cells}</div>'
            f'<p class="small">{e(commit)}. Reviewed {e(data["date"])}.</p></section>')


def verdict(data):
    high = [f for f in data["findings"] if f["level"] == "High"]
    sure = [f for f in high if f["status"] == "CONFIRMED"]
    if sure:
        return f"Not ready yet. Confirmed High problems to fix first: {len(sure)}. High findings to look at: {len(high) - len(sure)}."
    if high:
        return f"Not decided yet. High findings that a person must look at first: {len(high)}."
    if any(f["level"] == "Medium" for f in data["findings"]):
        return "No High problem was found by these checks. The Medium ones should still be planned."
    return "These checks found no High or Medium problem. The checks by hand still have to be done."


def review(data):
    found = data["findings"]
    out = [cover(f"Review of {data['name']}", "What is wrong, what to fix first, and what to say on the call.",
                 [(sum(f["level"] == level for f in found), level) for level in LEVELS], data)]
    out.append(f'<h1 class="part first">Result</h1><p><b>{e(verdict(data))}</b></p>')
    out.append("<p>\"Confirmed\" means the files prove it. \"Needs a person to check\" means the pattern is there, "
               "but you must open the line and decide whether it is a real problem.</p>")
    notes = call_notes(data)
    if notes:
        out.append("<h2>Say this on the call</h2>" + items(
            text + " Suggested fix: " + fix + (" Tell the owner privately." if private else "") for text, fix, private in notes))
    if data["profile"]["good"]:
        out.append("<h2>What is good in the whole project</h2>" + items(data["profile"]["good"]))
    info = data["profile"]
    out.append("<h2>Project at a glance</h2>" + table(["What", "Found"], [[e(a), e(b)] for a, b in (
        ("Languages", ", ".join(f"{n} ({c:,} lines)" for n, c in info["languages"]) or "none"),
        ("Files read", f"{info['files_read']:,} of {info['files_total']:,}"),
        ("API endpoints (estimate)", info["routes"]), ("Test files", info["test_files"]), ("Commits", f"{info['commits']:,}"))]))

    grouped = groups(found)
    out.append('<h1 class="part">What has to be resolved</h1>')
    if grouped:
        out.append("<p>Start at the top. Tick a line when it is fixed, then run the review again to prove it.</p>")
        out.append(table(["", "Priority", "Problem", "Where", "What to do"], [
            [BOX, tag(level, level), e(title) + ("" if status == "CONFIRMED" else "<br><small>Check first</small>"),
             e(place(rows[0])) + (f"<br>and {len(rows) - 1} more" if len(rows) > 1 else ""), e(rows[0]["fix"])]
            for (level, status, title), rows in grouped]))
        out.append('<h1 class="part">Every finding with proof</h1>')
    else:
        out.append("<p>Nothing was found by these checks.</p>")
    for (level, status, title), rows in grouped:
        out.append(f"<h3>{tag(level, level)} {e(title)}</h3><p class='lead'>{e(STATUS[status])}. Found by: {e(rows[0]['source'])}.</p>")
        for f in rows[:6]:
            out.append("<pre>" + e(place(f)) + (("\n" + e(f["evidence"])) if f["evidence"] else "") + "</pre>")
        if len(rows) > 6:
            out.append(f"<p>And {len(rows) - 6} more places, listed in findings.json.</p>")
        out.append(f"<p>{e(rows[0]['why'])}</p>")

    out.append('<h1 class="part">Questions and limits</h1><h2>Questions to ask</h2>')
    out.append(items(f"{a['name']}: {a['question']}" + (f" Start at {a['start']}." if a["start"] else "") for a in info["areas"]))
    if data["rejected"]:
        out.append("<h2>AI claims that were rejected</h2><p>The files do not support these. Do not repeat them.</p>" +
                   items(f"{r['title']}: {r['reason']}." for r in data["rejected"]))
    skipped = [f"{len(data['skipped'])} files or folders were not read, such as images and PDF files."] if data["skipped"] else []
    out.append("<h2>What was not checked</h2>" + items(
        ["The project was not started and its tests were not run.", *data["limits"], *skipped]))
    return page(f"Review of {data['name']}", "".join(out))


def explained(data):
    rows = checks.results(data)
    total = {r: sum(x == r for _, x, _ in rows) for r in (checks.PROBLEM, checks.LOOK, checks.CLEAR)}
    other = len(rows) - sum(total.values())
    out = [cover(f"Every check explained: {data['name']}", "What each check looks for, why it matters, its result, and how to fix it.",
                 [(total[checks.PROBLEM], "Problem found"), (total[checks.LOOK], "Needs a look"),
                  (total[checks.CLEAR], "Nothing found"), (other, "Not needed or not run")], data)]
    out.append('<h1 class="part first">All results on one list</h1>')
    out.append("<p>\"Nothing found\" means that this check saw no problem. It does not prove that there is none. "
               "\"Not needed here\" means the project has no file of that kind.</p>")
    out += [f"<p><b>{e(limit)}</b></p>" for limit in data["limits"] if limit.startswith("Only these parts")]
    out.append(table(["Check", "Area", "Result", "Places"],
                     [[e(c.name), e(c.area), result_tag(r), len(f) or ""] for c, r, f in rows]))

    for area in dict.fromkeys(c.area for c in checks.CHECKS):
        out.append(f'<h1 class="part">{e(area)}</h1>')
        for c, result, found in rows:
            if c.area != area:
                continue
            out.append(f'<section class="check"><h3>{e(c.name)} {result_tag(result)}</h3><p>{e(c.looks)}</p><p>{e(c.why)}</p>')
            out.append(f'<div class="pair"><div><span>Problem</span><pre>{e(c.bad)}</pre></div>'
                       f'<div><span>Better</span><pre>{e(c.good)}</pre></div></div>')
            if found:
                where = ", ".join(dict.fromkeys(place(f) for f in found[:4])) + (f" and {len(found) - 4} more" if len(found) > 4 else "")
                out.append(f"<p><b>In this project:</b> {e(where)}</p>")
            elif result == checks.NOT_RUN:
                out.append("<p><b>In this project:</b> this check was not run, so the result is unknown.</p>")
            out.append(f"<p><b>How to fix it:</b> {e(c.fix)}</p></section>")

    deep = any(f["rule"] == "ai" for f in data["findings"]) or data["rejected"]
    out.append('<h1 class="part">Checks a person must do</h1>')
    out.append("<p>No tool can decide these by reading files. They are open until someone does them. Use a test copy, never the live system. "
               + ("A deep review with Claude was added to this review." if deep else
                  "The deep review with Claude (/crack-review) was not done for this review.") + "</p>")
    out.append(table(["", "Check", "How to do it", "Good result"], [[BOX, f"<b>{e(n)}</b>", e(h), e(g)] for n, h, g in checks.PERSON]))
    return page(f"Every check explained: {data['name']}", "".join(out))


def browser():
    places = [os.path.join(os.environ.get(v, ""), *p) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if os.environ.get(v)
              for p in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe"))]
    places += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    return next((p for p in places if os.path.exists(p)), None) or next(
        (w for w in map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")) if w), None)


def finished(path):
    try:
        with open(path, "rb") as fh:
            return b"%%EOF" in fh.read()[-64:]
    except OSError:
        return False


def write(content, target):
    """Print one page to a PDF file. Returns True when the file is complete."""
    try:
        if os.path.exists(target):
            os.remove(target)      # an old PDF must never look like the new result
    except OSError:
        print(f"Close {target} and run this again. It is open in another program.")
        return False
    program = browser()
    if not program:
        return False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        source = pathlib.Path(tmp, "page.html")
        source.write_text(content, encoding="utf-8")
        try:
            subprocess.run([program, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
                            f"--user-data-dir={os.path.join(tmp, 'profile')}", "--no-pdf-header-footer",
                            "--generate-pdf-document-outline", f"--print-to-pdf={target}", source.as_uri()],
                           capture_output=True, timeout=120)
            # Edge can return before it has finished, so wait for the end of the file.
            end = time.monotonic() + 60
            while not finished(target) and time.monotonic() < end:
                time.sleep(0.3)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return finished(target)


def make(data, folder):
    """Write both review PDFs. Returns the paths of those that worked."""
    pages = {"review.pdf": review(data), "checks-explained.pdf": explained(data)}
    return [os.path.join(folder, name) for name, content in pages.items() if write(content, os.path.join(folder, name))]
