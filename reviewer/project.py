"""Checks on the project as a whole: what is there, what is missing, and which areas to review."""
import json
import os
import re
import urllib.parse
import urllib.request
from collections import Counter

from .files import SKIP_DIRS, git, is_test
from .findings import TOKENS, Finding, mask

LANG = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".ts": "TypeScript",
        ".tsx": "TypeScript", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
        ".php": "PHP", ".cs": "C#", ".c": "C", ".cpp": "C++", ".swift": "Swift", ".dart": "Dart", ".vue": "Vue",
        ".sh": "Shell", ".sql": "SQL", ".html": "HTML", ".css": "CSS"}
CODE = set(LANG) - {".html", ".css", ".sql", ".sh"}
ROUTE = re.compile(
    r"@\w+\.(?:get|post|put|patch|delete|route|websocket)\(\s*[\"']|@(?:Get|Post|Put|Patch|Delete|Request)Mapping\b|"
    r"\b(?:app|router|server)\.(?:get|post|put|patch|delete)\(\s*[\"'`]/|@(?:GET|POST|PUT|PATCH|DELETE)\b|"
    r"^\s*(?:re_)?path\(\s*r?[\"']")
AREAS = [
    ("Product", "What problem does it solve, and does the code really do it?", None),
    ("API", "Is the login and permission check on every endpoint that needs one? Is input checked?", "routes"),
    ("Database", "Do tables have keys, indexes and limits? Can two requests at once break the data?",
     r"\.sql$|(^|/)(models?|migrations?|schema|entities)(/|\.|$)|changelog.*\.xml$|\.prisma$"),
    ("Architecture", "What happens to the rest when one part stops?", r"compose.*\.ya?ml$|(^|/)(services?|k8s|helm)/"),
    ("Background jobs", "What if a job runs twice, or stops halfway?",
     r"(?i)(^|/)(tasks?|jobs?|workers?|queues?|cron|schedul\w*)(/|\.)"),
    ("Screens", "Are loading, empty and error states handled?", r"\.(jsx|tsx|vue|svelte)$"),
    ("AI and data", "Is the AI real? Is it tested on real data that it has not seen before?",
     r"(?i)(^|/)(ml|train\w*|predict\w*|forecast\w*|notebooks?)(/|\.)|\.ipynb$"),
    ("Deployment", "Can it be released and rolled back safely?",
     r"(?i)(^|/)(dockerfile[^/]*|[^/]*compose[^/]*\.ya?ml|[^/]*\.tf|jenkinsfile)$|\.github/workflows/"),
    ("Tests", "Are the riskiest parts tested, including wrong input?", "tests"),
]
CI = re.compile(r"\.github/workflows/|\.gitlab-ci|jenkinsfile|\.circleci/|azure-pipelines|bitbucket-pipelines|\.travis")
LOCKS = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "npm-shrinkwrap.json")


def missing(rule, level, title, why, fix, status="CONFIRMED"):
    return Finding(rule, level, title, "(whole project)", 0, "", why, fix, status, "Project")


def profile(repo):
    langs, routes, tests, code = Counter(), 0, 0, 0
    for f in repo.files:
        if f.kind != "text":
            continue
        count = sum(1 for _, line in f.lines if line.strip())
        if f.ext in LANG:
            langs[LANG[f.ext]] += count
        if f.ext in CODE:
            code += count
            if f.test:
                tests += 1
            else:
                routes += sum(1 for _, line in f.lines if ROUTE.search(line))
    areas = []
    for name, question, pattern in AREAS:
        if pattern == "routes":
            hits = routes
        elif pattern == "tests" or pattern is None:
            hits = True
        else:
            hits = [p for p in repo.all_paths if re.search(pattern, p)]
        if hits:
            areas.append({"name": name, "question": question, "start": hits[0] if isinstance(hits, list) else ""})
    return {"languages": langs.most_common(6), "routes": routes, "test_files": tests, "code_lines": code,
            "files_read": len(repo.files), "files_total": len(repo.all_paths), "areas": areas,
            "commits": int(git(repo.root, "rev-list", "--count", "HEAD").strip() or 0),
            "shallow": git(repo.root, "rev-parse", "--is-shallow-repository").strip() == "true"}


def run(repo, info):
    low = {p.lower() for p in repo.all_paths}
    good = info["good"] = []

    readme = next((f for f in repo.files if re.fullmatch(r"readme(\.\w+)?", f.path.lower())), None)
    words = len(re.findall(r"\w+", readme.text)) if readme else 0
    if not readme:
        yield missing("no-readme", "Medium", "No main README", "A new person cannot tell what this is or how to start it.",
                      "Add a README with what it does, how to start it, and how to test it.")
    elif words < 40:
        yield Finding("thin-readme", "Medium", f"Main README is almost empty ({words} words)", readme.path, 1,
                      readme.text[:80], "A new person cannot tell what this is or how to start it.",
                      "Explain what it does, how to start it, and how to test it.", area="Project")
    else:
        good.append(f"The main README has real content ({words} words).")
    if any(re.match(r"(licen[cs]e|copying)", p) for p in low if "/" not in p):
        good.append("It has a licence file.")
    else:
        yield missing("no-licence", "Low", "No licence file",
                      "For a public project, others have no clear right to use the code. For a private company project this may be fine.",
                      "Add a LICENSE file if others should use it.", "CHECK")
    if info["code_lines"] > 100:
        if info["test_files"]:
            good.append(f"It has {info['test_files']} test files.")
        else:
            yield missing("no-tests", "High", "No automated tests found", "Nobody can tell whether a change breaks something.",
                          "Start with tests for the riskiest feature.", "CHECK")
        if any(CI.match(p) for p in low):
            good.append("It has automatic checks (CI).")
        else:
            yield missing("no-ci", "Medium", "No automatic checks (CI)", "Broken code can be merged without anyone noticing.",
                          "Run the tests automatically on every push.", "CHECK")
    if repo.is_git and ".gitignore" not in low:
        yield missing("no-gitignore", "Low", "No .gitignore file", "Passwords and build files are easily committed by accident.",
                      "Add a .gitignore for this language.")
    for folder in sorted({p.split("/")[0] for p in repo.tracked if "/" in p} & {"node_modules", "venv", ".venv", "__pycache__"}):
        yield Finding("deps-in-git", "Medium", "Downloaded libraries are committed", folder + "/", 0, "",
                      "It makes the repository huge and hides real changes.", "Remove the folder and add it to .gitignore.",
                      area="Project")
    for path in repo.all_paths:
        yield from one_file(repo, path)
    yield from links(repo)
    yield from recordings(repo)


def one_file(repo, path):
    name, f = os.path.basename(path), repo.by_path.get(path)
    if repo.tracked and re.fullmatch(r"\.env(\.(local|prod|production|dev|development|staging))?", name):
        risky = f is None or any(re.match(r"(?i)\s*(?:export\s+)?\w*(pass|secret|key|token|_url|_uri|dsn)\w*\s*=\s*\S", t) for _, t in f.lines)
        yield Finding("env-file", "Low" if not risky or f.test else "Medium", "Settings file is committed", path, 1, "", "These files often hold passwords.",
                      "Open it and check. Commit a .env.example with empty values instead.", "CHECK", "Security")
    if repo.tracked and repo.sizes.get(path, 0) > 10_000_000:
        yield Finding("big-file", "Low", f"Very large file in Git ({repo.sizes[path] / 1e6:.0f} MB)", path, 1, "",
                      "Every copy of the repository downloads it, even after it is deleted.",
                      "Use Git LFS or a release download.", area="Project")
    if name == "package.json" and f and not f.test:
        try:
            data = json.loads(f.text)
        except ValueError:
            data = {}
        folders = [os.path.dirname(path)]
        while folders[-1]:
            folders.append(os.path.dirname(folders[-1]))
        locked = any((d + "/" + n).lstrip("/") in repo.sizes for d in folders for n in LOCKS)
        if isinstance(data, dict) and data.get("dependencies") and not locked:
            yield Finding("no-lock", "Medium", "Library versions are not locked", path, 1, "",
                          "Two installs can give different versions, so it may work for one person only.",
                          "Commit the lock file.", area="Project")
    if f and re.fullmatch(r"requirements[\w.-]*\.txt", name):
        loose = [(n, t.strip()) for n, t in f.lines if re.match(r"\s*[A-Za-z0-9]", t) and "==" not in t and " @ " not in t]
        if loose:
            yield Finding("loose-req", "Low", "Python libraries without an exact version", path, loose[0][0],
                          f"{loose[0][1]}  ({len(loose)} in this file)",
                          "A new install can get a newer version that breaks the project.",
                          "Pin versions, or use a lock file.", area="Project")


def links(repo):
    """Links in Markdown that point to files which are not in the repository."""
    for f in repo.files:
        if f.ext != ".md":
            continue
        fenced = False
        for number, line in f.lines:
            if re.match(r"\s*(```|~~~)", line):
                fenced = not fenced
            if fenced:
                continue
            for target in re.findall(r"\]\(<?([^)\s>]+)>?(?:\s+[\"'][^)]*)?\)", re.sub(r"`[^`]*`", "", line)):
                if re.match(r"[a-z][a-z0-9+.-]*:|#|/|\{|<|\$", target, re.I):
                    continue
                clean = urllib.parse.unquote(re.split(r"[#?]", target)[0])
                full = os.path.normpath(os.path.join(os.path.dirname(f.path), clean)).replace(os.sep, "/")
                # Links that leave the repository, or have no file ending, are often web pages. Skip them.
                if not os.path.splitext(clean)[1] or full.startswith("..") or set(full.split("/")) & SKIP_DIRS:
                    continue
                if full not in repo.sizes and not os.path.lexists(os.path.join(repo.root, full)):
                    yield Finding("dead-link", "Low", "Link to a file that is not there", f.path, number, target,
                                  "Readers reach a dead end. Sometimes it means a file was never added.",
                                  "Add the file or fix the link.", area="Project")


def recordings(repo):
    for f in repo.files:
        if f.kind == "cast" and (f.cast["seconds"] > 900 or f.cast["longest_pause"] > 60):
            c = f.cast
            yield Finding("cast-long", "Low", "Recording is hard to watch", f.path, 1,
                          f"{c['seconds'] / 60:.0f} min long, about {c['active'] / 60:.0f} min of activity, "
                          f"longest pause {c['longest_pause'] / 60:.0f} min",
                          "Viewers will not sit through long pauses.", "Record one short clip per topic.", area="Recordings")
    for path, reason in repo.skipped:
        if path.endswith(".cast"):
            yield Finding("cast-broken", "Medium", "Recording cannot be read", path, 1, reason,
                          "It is probably not a valid asciinema file.", "Play it to check, then record it again.", "CHECK", "Recordings")


def current_tokens(repo):
    # The last characters are enough to recognise a token, and long keys are cut off differently per file type.
    return {m.group(0)[-40:] for f in repo.files for _, p in TOKENS for m in p.finditer(f.text)}


def history(repo, known, max_commits=3000):
    """Look for service tokens in old commits. They stay readable after the line is deleted."""
    log = git(repo.root, "log", "--all", f"--max-count={max_commits}", "-p", "--unified=0", "--no-ext-diff",
              "--no-textconv", "--no-color", "--format=commit:%h")
    commit, path, seen, rows = "", "", set(known), log.splitlines()
    for index, line in enumerate(rows):
        if line.startswith("+") and line.rstrip().endswith("PRIVATE KEY-----") and index + 1 < len(rows):
            line += "\n" + rows[index + 1][1:]     # the key itself starts on the next line
        if line.startswith("commit:"):
            commit = line[7:]
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and len(line) < 20000:
            for name, pattern in TOKENS:
                for m in pattern.finditer(line):
                    if m.group(0)[-40:] in seen or re.search(r"EXAMPLE|x{6}", m.group(0)):
                        continue
                    seen.add(m.group(0)[-40:])
                    yield Finding("old-secret", "Medium" if is_test(path) else "High", f"{name} in an old commit", path, 0,
                                  f"commit {commit}: {mask(m.group(0))}",
                                  "It was deleted from the files, but anyone can still read it in the Git history.",
                                  "Change or revoke it, then clean the history.", "CHECK", "Security")


def packages(repo):
    """Exact library versions, with the place each one is written."""
    found = {}
    for f in repo.files:
        if re.fullmatch(r"requirements[\w.-]*\.txt", f.name):
            for number, line in f.lines:
                m = re.match(r"\s*([A-Za-z0-9._-]+)(?:\[[^\]]*\])?\s*==\s*([\w.!+-]+)", line)
                if m:
                    found.setdefault(("PyPI", m.group(1).lower(), m.group(2)), (f.path, number))
        elif f.name == "package-lock.json":
            try:
                entries = json.loads(f.text).get("packages", {})
            except (ValueError, AttributeError):
                continue
            for where, data in entries.items():
                if "node_modules/" in where and isinstance(data, dict) and data.get("version") and not data.get("link"):
                    found.setdefault(("npm", where.rsplit("node_modules/", 1)[1], data["version"]), (f.path, 1))
    return found


def known_holes(repo):
    """Ask the public OSV.dev database. Sends library names and versions only, never code."""
    found = list(packages(repo).items())
    for start in range(0, len(found), 500):
        part = found[start:start + 500]
        body = json.dumps({"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for (e, n, v), _ in part]})
        request = urllib.request.Request("https://api.osv.dev/v1/querybatch", body.encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            results = json.load(reply)["results"]
        for ((_, name, version), (path, line)), result in zip(part, results):
            ids = [v["id"] for v in (result or {}).get("vulns", [])]
            if ids:
                yield Finding("known-hole", "Medium", "Library with known security problems", path, line,
                              f"{name} {version}: {', '.join(ids[:5])}" + (f" and {len(ids) - 5} more" if len(ids) > 5 else ""),
                              "The weakness is public. Whether it affects this project depends on how it is used.",
                              "Look the ids up on osv.dev and update the library.", "CHECK", "Security")
