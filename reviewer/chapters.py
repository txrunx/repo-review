"""Chapters that explain a project in plain words. Every code quote and every path is checked against the real files."""
import textwrap

from .findings import mask_text
from .pdf import cover, e, items, page, table
from .verify import locate, squash

BLOCKS = ("text", "like", "steps", "list", "flow", "table", "files", "code", "remember")


def rows_of(value, width):
    return (isinstance(value, list) and value and
            all(isinstance(r, list) and len(r) == width and all(isinstance(c, str) for c in r) for r in value))


def problem(repo, kind, value):
    """Why this block cannot be used, or None. Corrects the line number of code in place."""
    if kind in ("text", "like", "remember"):
        return None if isinstance(value, str) and value.strip() else "must be text"
    if kind in ("steps", "list", "flow"):
        return None if isinstance(value, list) and value and all(isinstance(v, str) for v in value) else "must be a list of texts"
    if kind == "table":
        head = value.get("head") if isinstance(value, dict) else None
        return None if rows_of([head], len(head or [])) and rows_of(value.get("rows"), len(head)) else "needs head, and rows of the same width"
    if kind == "files":
        if not rows_of(value, 2):
            return "must be a list of [path, meaning]"
        missing = [p for p, _ in value if not any(a == p.rstrip("/") or a.startswith(p.rstrip("/") + "/") for a in repo.all_paths)]
        return "not in the project: " + ", ".join(missing) if missing else None
    if not isinstance(value, dict) or any(not isinstance(value.get(k), str) for k in ("file", "quote", "explain")):
        return "needs file, line, quote and explain"
    f = repo.by_path.get(value["file"])
    if f is None:
        return f"the file {value['file']} does not exist or was not read"
    if type(value.get("line")) is not int or len(squash(value["quote"])) < 8:
        return "the line number is missing or the quote is too short"
    real = locate(f, value["quote"], value["line"])
    if real is None:
        return f"the quoted code is not in {value['file']}"
    value["line"] = real
    return None


def check(repo, book):
    """A list of everything that is wrong. Empty means that the chapters can be used."""
    if not isinstance(book, dict) or not isinstance(book.get("about"), str) or not isinstance(book.get("chapters"), list) or not book["chapters"]:
        return ["The file needs \"about\" and a list of \"chapters\"."]
    wrong = []
    for number, chapter in enumerate(book["chapters"], 1):
        if (not isinstance(chapter, dict) or not isinstance(chapter.get("title"), str)
                or not isinstance(chapter.get("blocks"), list) or not chapter["blocks"]):
            wrong.append(f"Chapter {number}: needs a title and blocks")
            continue
        for block in chapter["blocks"]:
            if not isinstance(block, dict) or not block or set(block) - {"title"} - set(BLOCKS) or len(set(block) - {"title"}) != 1:
                wrong.append(f"Chapter {number}: a block needs exactly one of {', '.join(BLOCKS)}")
                continue
            kind = next(k for k in block if k != "title")
            reason = problem(repo, kind, block[kind])
            if reason:
                wrong.append(f"Chapter {number}, {kind}: {reason}")
    return wrong


def draw(kind, value):
    if kind == "text":
        return "".join(f"<p>{e(p)}</p>" for p in value.split("\n") if p.strip())
    if kind == "like":
        return f'<p class="note"><b>Like in real life:</b> {e(value)}</p>'
    if kind == "remember":
        return f'<p class="note keep"><b>Remember:</b> {e(value)}</p>'
    if kind == "list":
        return items(value)
    if kind == "steps":
        return "<ol>" + "".join(f"<li>{e(v)}</li>" for v in value) + "</ol>"
    if kind == "flow":
        return '<div class="flow">' + "<i>&rarr;</i>".join(f"<span>{e(v)}</span>" for v in value) + "</div>"
    if kind == "table":
        return table(value["head"], [[f"<b>{e(r[0])}</b>", *map(e, r[1:])] for r in value["rows"]])
    if kind == "files":
        return table(["Where", "What it does"], [[f"<code>{e(p)}</code>", e(text)] for p, text in value])
    code = mask_text(textwrap.dedent(value["quote"].strip("\n")))
    return (f'<div class="code"><span class="label">{e(value["file"])}:{value["line"]}</span><pre>{e(code)}</pre>'
            f"<p>{e(value['explain'])}</p></div>")


def book_page(data, book):
    chapters = book["chapters"]
    quotes = sum("code" in b for c in chapters for b in c["blocks"])
    out = [cover(f"How it works: {data['name']}", book["about"], [(len(chapters), "Chapters"), (quotes, "Code examples from the project")], data)]
    out.append('<h1 class="part first">Chapters</h1><ol class="toc">' +
               "".join(f'<li><a href="#c{n}">{e(c["title"])}</a></li>' for n, c in enumerate(chapters, 1)) + "</ol>")
    out.append("<p>The code was read, not run. The tool checked that every code example is in the file shown above it. "
               "The explanations were written by an AI, so open the file before you rely on a detail.</p>")
    for n, chapter in enumerate(chapters, 1):
        out.append(f'<h1 class="part" id="c{n}">{n}. {e(chapter["title"])}</h1>')
        out.append('<div class="chapter">')
        for block, after in zip(chapter["blocks"], [*chapter["blocks"][1:], {}]):
            kind = next(k for k in block if k != "title")
            heading = f"<h2>{e(block['title'])}</h2>" if block.get("title") else ""
            body = draw(kind, block[kind])
            # A sentence that introduces code stays on the same page as the code.
            out.append(heading + (f'<div class="lead">{body}</div>' if kind == "text" and "code" in after else body))
        out.append("</div>")
    return page(f"How it works: {data['name']}", "".join(out))
