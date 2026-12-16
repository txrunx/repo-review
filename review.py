#!/usr/bin/env python3
"""Review any repository: python review.py <folder or Git address>"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

from reviewer import chapters, checks, pdf, project, report, rules, verify
from reviewer.files import Repo
from reviewer.findings import LEVELS

HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(target, out_root):
    """A folder is used as it is. An address is copied once and updated on later runs."""
    if os.path.isdir(target):
        return os.path.abspath(target), os.path.basename(os.path.abspath(target))
    if re.fullmatch(r"[\w.-]+/[\w.-]+", target):
        target = "https://github.com/" + target
    if not re.fullmatch(r"(https://|ssh://|git@)[\w.@:/~+-]+", target):
        sys.exit(f"Not a folder or a Git address: {target}")
    name = "-".join(re.split(r"[/:]", re.sub(r"\.git$", "", target.rstrip("/")))[-2:])
    if not re.fullmatch(r"\w[\w.-]*", name):
        sys.exit("Could not work out a name for this repository.")
    place = os.path.join(out_root, "_copies", name)
    # Settings that stop a repository from starting programs or making links while it is copied.
    safe = ["git", "-c", "core.symlinks=false", "-c", "core.longpaths=true", "-c", "core.hooksPath=" + os.devnull]
    if os.path.isdir(os.path.join(place, ".git")):
        print("Updating the copy ...")
        steps = [["-C", place, "fetch", "-q", "origin", "HEAD"], ["-C", place, "reset", "-q", "--hard", "FETCH_HEAD"]]
    else:
        print("Copying the repository ...")
        os.makedirs(os.path.dirname(place), exist_ok=True)
        steps = [["clone", "-q", "--no-recurse-submodules", "--", target, place]]
    for step in steps:
        if subprocess.run(safe + step, env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}).returncode:
            sys.exit("Git could not get the repository. Check the address and your access.")
    return place, name


def save(data, folder):
    os.makedirs(folder, exist_ok=True)
    for name, text in (("findings.json", json.dumps(data, indent=2, ensure_ascii=False)),
                       ("report.md", report.markdown(data)), ("report.html", report.webpage(data))):
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print("Making the PDF files ...")
    return pdf.make(data, folder)


def summary(data, folder, pdfs):
    print()
    for level in LEVELS:
        print(f"  {level:7}{sum(f['level'] == level for f in data['findings'])}")
    notes = report.call_notes(data)
    if notes:
        print("\nFirst things to raise:")
    for text, _, _ in notes:
        print("  - " + text)
    print()
    if len(pdfs) < 2:
        print("Not every PDF could be made. Edge or Chrome is needed. The web page below has the same findings.")
    print(f"Web page: {os.path.join(folder, 'report.html')}")
    status(folder)


PDFS = (("codebase-explained.pdf", "How the project works, in chapters"),
        ("review.pdf", "What is wrong and what to fix"),
        ("checks-explained.pdf", "Every check explained"))


def status(folder):
    """Show which PDF files are ready, so that nobody has to look for them."""
    ready = [name for name, _ in PDFS if pdf.finished(os.path.join(folder, name))]
    print("\n" + "=" * 70)
    print(f"  {os.path.basename(folder)}: {len(ready)} of {len(PDFS)} PDF files are ready")
    print("=" * 70)
    for name, text in PDFS:
        print(f"  {'[READY]  ' if name in ready else '[MISSING]'} {name:24} {text}")
    if PDFS[0][0] not in ready:
        print("\n  The chapters need Claude. Type /crack-review and the link in Claude.")
    print(f"\n  Folder: {folder}\n" + "=" * 70)
    return [os.path.join(folder, name) for name in ready]


def done(args):
    folder = os.path.abspath(args.review)
    if not os.path.isdir(folder):
        sys.exit(f"No review folder: {folder}")
    ready = status(folder)
    if not args.no_open and hasattr(os, "startfile"):
        for path in reversed(ready):     # the chapters come last, so they are in front
            os.startfile(path)


def load(path):
    if os.path.isdir(path):
        path = os.path.join(path, "findings.json")
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError) as err:
        sys.exit(f"Could not read {path}: {err}")


def without_ignored(findings, folder, limits):
    path = os.path.join(folder, "ignore.txt")
    if not os.path.exists(path):
        return findings, []
    with open(path, encoding="utf-8-sig") as fh:
        ids = {line.split("#")[0].strip() for line in fh} - {""}
    kept = [f for f in findings if f["id"] not in ids]
    if len(kept) < len(findings):
        limits.append(f"{len(findings) - len(kept)} findings were hidden by ignore.txt.")
    return kept, sorted({f["rule"] for f in findings if f["id"] in ids})


def chosen(only):
    """The folders from --only, and a test that tells whether a path is inside them."""
    parts = tuple(p.strip().replace("\\", "/").strip("/") for p in (only or "").split(",") if p.strip())
    return parts, lambda path: not parts or path in parts or path.startswith(tuple(p + "/" for p in parts))


def scan(args):
    root, name = fetch(args.target, args.out)
    repo = Repo(root)
    if not repo.files:
        sys.exit("No readable files found.")
    print(f"Reading {len(repo.files)} files ...")
    info, limits = project.profile(repo), []
    parts, wanted = chosen(args.only)
    kinds = checks.kinds(repo, info, wanted)
    found = list(rules.run(repo)) + list(project.run(repo, info))

    if args.no_history or not repo.is_git:
        limits.append("Old commits were not searched for passwords.")
    else:
        print("Searching old commits ...")
        found += project.history(repo, project.current_tokens(repo))
        kinds.append("history")
        limits.append("Old commits were searched for known token formats only, up to the latest 3,000 commits.")
        if info["shallow"]:
            limits.append("This is a partial copy, so older commits were not searched.")
    if args.deps:
        print("Asking OSV.dev about library versions ...")
        try:
            found += project.known_holes(repo)
            kinds.append("deps" if any(wanted(path) for path, _ in project.packages(repo).values()) else "no libraries")
            limits.append(f"{len(project.packages(repo))} exact library versions were looked up "
                          "(requirements.txt and package-lock.json only).")
        except OSError as err:
            limits.append(f"The library check failed: {err}")
    else:
        limits.append("Libraries were not checked for known security problems. Add --deps to do that.")

    if parts:
        found = [f for f in found if f.path == "(whole project)" or wanted(f.path)]
        limits.append("Only these parts are in this report: " + ", ".join(parts) + ".")
    unique = {(f.finish().id, f.line): f.as_dict() for f in found}
    folder = os.path.join(args.out, name)
    findings, hidden = without_ignored(list(unique.values()), folder, limits)
    data = {"name": name, "root": root, "commit": repo.commit, "date": datetime.date.today().isoformat(), "profile": info,
            "findings": report.order(findings), "rejected": [], "limits": limits, "skipped": repo.skipped,
            "kinds": kinds, "hidden_rules": hidden}
    pdfs = save(data, folder)
    summary(data, folder, pdfs)
    return pdfs or [os.path.join(folder, "report.html")]


def reopen(path):
    """An earlier review, its folder, and the same version of the project."""
    data = load(path)
    repo = Repo(data["root"])
    if repo.commit != data["commit"]:
        sys.exit("The repository changed since the review. Run the review again first.")
    return data, path if os.path.isdir(path) else os.path.dirname(path), repo


def explain(args):
    data, folder, repo = reopen(args.review)
    book = load(args.chapters)
    wrong = chapters.check(repo, book)
    if wrong:
        sys.exit("No PDF was made. Correct these first:\n" + "\n".join("  - " + w for w in wrong))
    target = os.path.join(folder, "codebase-explained.pdf")
    if not pdf.write(chapters.book_page(data, book), target):
        sys.exit("The PDF could not be made. Edge or Chrome is needed.")
    status(folder)


def ai(args):
    data, folder, repo = reopen(args.review)
    try:
        accepted, rejected = verify.check(repo, load(args.claims))
    except ValueError as err:
        sys.exit(str(err))
    kept = [f for f in data["findings"] if f["rule"] != "ai"]
    data["findings"] = report.order(kept + [f.as_dict() for f in accepted])
    data["rejected"] = rejected
    pdfs = save(data, folder)
    print(f"AI findings accepted: {len(accepted)}   rejected: {len(rejected)}")
    for r in rejected:
        print(f"  rejected: {r['title']} ({r['reason']})")
    summary(data, folder, pdfs)


def install_skill(args):
    """Copy the Claude skill to the user's own skills, with the address of this folder in it."""
    with open(os.path.join(HERE, ".claude", "skills", "crack-review", "SKILL.md"), encoding="utf-8") as fh:
        text = fh.read()
    folder = os.path.join(args.to, "crack-review")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.replace("the one that contains `review.py`", f"`{HERE}`"))
    print(f"Installed in {folder}\nStart a new Claude Code session and type /crack-review")


def compare(args):
    old, new = ({f["id"]: f for f in load(p)["findings"]} for p in (args.old, args.new))
    for title, ids in (("Fixed", old.keys() - new.keys()), ("New", new.keys() - old.keys()),
                       ("Still there", old.keys() & new.keys())):
        print(f"\n{title}: {len(ids)}")
        for f in report.order([{**old, **new}[i] for i in ids]):
            print(f"  {f['level']:7}{f['title']}  {report.place(f)}")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:]
    asked = not argv     # started with a double-click
    if asked:
        try:
            target = input("Paste a Git link or a folder path, then press Enter: ").strip().strip('"')
        except EOFError:
            target = ""
        if not target:
            sys.exit("Nothing was entered.")
        argv = ["scan", target]
    if argv and argv[0] not in ("scan", "ai", "explain", "done", "compare", "install-skill", "-h", "--help"):
        argv.insert(0, "scan")
    parser = argparse.ArgumentParser(
        prog="review", description="Review any repository. Nothing in it is run, and no code leaves your computer.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scan", help="review a folder or a Git address (the default)")
    p.add_argument("target")
    p.add_argument("--out", default=os.path.join(HERE, "reviews"), help="where reports go")
    p.add_argument("--deps", action="store_true",
                   help="also look up library versions on OSV.dev (sends names and versions, not code)")
    p.add_argument("--no-history", action="store_true", help="skip old commits")
    p.add_argument("--only", metavar="FOLDERS", help="report only these files or folders, separated by commas")
    p.set_defaults(run=scan)
    p = sub.add_parser("ai", help="check AI findings against the real files and add the proven ones")
    p.add_argument("review", help="review folder")
    p.add_argument("claims", help="JSON file written by the AI")
    p.set_defaults(run=ai)
    p = sub.add_parser("explain", help="make a PDF with chapters that explain the project")
    p.add_argument("review", help="review folder")
    p.add_argument("chapters", help="JSON file written by the AI")
    p.set_defaults(run=explain)
    p = sub.add_parser("done", help="show which PDF files are ready, and open them")
    p.add_argument("review", help="review folder")
    p.add_argument("--no-open", action="store_true", help="only show the list")
    p.set_defaults(run=done)
    p = sub.add_parser("compare", help="see what was fixed between two reviews")
    p.add_argument("old")
    p.add_argument("new")
    p.set_defaults(run=compare)
    p = sub.add_parser("install-skill", help="add the /crack-review skill to Claude Code")
    p.add_argument("--to", default=os.path.join(os.path.expanduser("~"), ".claude", "skills"), help=argparse.SUPPRESS)
    p.set_defaults(run=install_skill)
    args = parser.parse_args(argv)
    if args.command == "scan":
        args.out = os.path.abspath(args.out)
    elif args.command in ("ai", "explain"):
        args.review = os.path.abspath(args.review)
    files = args.run(args)
    if asked and hasattr(os, "startfile"):
        for path in files or []:
            os.startfile(path)


if __name__ == "__main__":
    main()
