#!/usr/bin/env python3
"""Review any repository: python review.py <folder or Git address>"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

from reviewer import project, report, rules, verify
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


def summary(data, folder):
    print()
    for level in LEVELS:
        print(f"  {level:7}{sum(f['level'] == level for f in data['findings'])}")
    notes = report.call_notes(data)
    if notes:
        print("\nFirst things to raise:")
    for text, _, _ in notes:
        print("  - " + text)
    print(f"\nReport: {os.path.join(folder, 'report.html')}")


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
        return findings
    with open(path, encoding="utf-8-sig") as fh:
        ids = {line.split("#")[0].strip() for line in fh} - {""}
    kept = [f for f in findings if f["id"] not in ids]
    if len(kept) < len(findings):
        limits.append(f"{len(findings) - len(kept)} findings were hidden by ignore.txt.")
    return kept


def scan(args):
    root, name = fetch(args.target, args.out)
    repo = Repo(root)
    if not repo.files:
        sys.exit("No readable files found.")
    print(f"Reading {len(repo.files)} files ...")
    info, limits = project.profile(repo), []
    found = list(rules.run(repo)) + list(project.run(repo, info))

    if args.no_history or not repo.is_git:
        limits.append("Old commits were not searched for passwords.")
    else:
        print("Searching old commits ...")
        found += project.history(repo, project.current_tokens(repo))
        limits.append("Old commits were searched for known token formats only, up to the latest 3,000 commits.")
        if info["shallow"]:
            limits.append("This is a partial copy, so older commits were not searched.")
    if args.deps:
        print("Asking OSV.dev about library versions ...")
        try:
            found += project.known_holes(repo)
            limits.append(f"{len(project.packages(repo))} exact library versions were looked up "
                          "(requirements.txt and package-lock.json only).")
        except OSError as err:
            limits.append(f"The library check failed: {err}")
    else:
        limits.append("Libraries were not checked for known security problems. Add --deps to do that.")

    if args.only:
        wanted = tuple(p.strip().replace("\\", "/").strip("/") for p in args.only.split(",") if p.strip())
        found = [f for f in found if f.line == 0 and f.path.startswith("(") or f.path in wanted
                 or f.path.startswith(tuple(w + "/" for w in wanted))]
        limits.append("Only these parts are in this report: " + ", ".join(wanted) + ".")
    unique = {(f.finish().id, f.line): f.as_dict() for f in found}
    folder = os.path.join(args.out, name)
    findings = without_ignored(list(unique.values()), folder, limits)
    data = {"name": name, "root": root, "commit": repo.commit, "date": datetime.date.today().isoformat(), "profile": info,
            "findings": report.order(findings), "rejected": [], "limits": limits, "skipped": repo.skipped}
    save(data, folder)
    summary(data, folder)


def ai(args):
    data = load(args.review)
    folder = args.review if os.path.isdir(args.review) else os.path.dirname(args.review)
    repo = Repo(data["root"])
    if repo.commit != data["commit"]:
        sys.exit("The repository changed since the review. Run the review again first.")
    try:
        accepted, rejected = verify.check(repo, load(args.claims))
    except ValueError as err:
        sys.exit(str(err))
    kept = [f for f in data["findings"] if f["rule"] != "ai"]
    data["findings"] = report.order(kept + [f.as_dict() for f in accepted])
    data["rejected"] = rejected
    save(data, folder)
    print(f"AI findings accepted: {len(accepted)}   rejected: {len(rejected)}")
    for r in rejected:
        print(f"  rejected: {r['title']} ({r['reason']})")
    summary(data, folder)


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
    if argv and argv[0] not in ("scan", "ai", "compare", "-h", "--help"):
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
    p = sub.add_parser("compare", help="see what was fixed between two reviews")
    p.add_argument("old")
    p.add_argument("new")
    p.set_defaults(run=compare)
    args = parser.parse_args(argv)
    if args.command == "scan":
        args.out = os.path.abspath(args.out)
    elif args.command == "ai":
        args.review = os.path.abspath(args.review)
    args.run(args)


if __name__ == "__main__":
    main()
