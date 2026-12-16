"""Checks that read the code line by line, or through Python's own parser."""
import ast
import re
import warnings

from .findings import PROSE, QUOTED, TOKENS, UNQUOTED, URL_PASSWORD, Finding, looks_real, mixed

CONFIG = {".env", ".yml", ".yaml", ".properties", ".ini", ".conf", ".cfg", ".toml", ".sh", ".bash"}
DOCS = {".md", ".html", ".htm", ".txt", ".rst", ".docx", ".py", ".cast"}
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
LOCAL_LOGIN = re.compile(r"://([^\s:/@\"']+):([^\s:/@\"']+)@(?:localhost|127\.0\.0\.1|\[::1\]|host\.docker\.internal|db|postgres|redis|mysql)(?![\w.-])", re.I)
SAMPLE_WORDS = {"pass", "password", "passwd", "pwd", "secret", "user", "username", "postgres", "root", "guest", "example"}
TEST_LINE = re.compile(r"\bTEST_|\btest_?(?:key|token|secret|password)", re.I)
SECRET_WHY = "Anyone who can read the repository can use it. Deleting the line is not enough, because Git keeps old versions."
SECRET_FIX = "Change or revoke it first. Then load it from an environment variable and clean the Git history."
LOWER = {"High": "Medium", "Medium": "Low", "Low": "Low"}


def secrets(f):
    seen = set()
    # Rust keeps its tests at the end of the same file.
    rust_tests = next((n for n, t in f.lines if f.ext == ".rs" and t.strip() == "#[cfg(test)]"), float("inf"))
    for index, (number, line) in enumerate(f.lines):
        if len(line) > 5000:
            continue
        if line.rstrip().endswith("PRIVATE KEY-----") and index + 1 < len(f.lines):
            line += "\n" + f.lines[index + 1][1]     # the key itself starts on the next line
        hits = [(name, m.group(0), "CONFIRMED") for name, p in TOKENS for m in p.finditer(line)
                if not re.search(r"EXAMPLE|x{6}", m.group(0))]
        hits += [("Password in a connection address", m.group(1), "CHECK")
                 for m in URL_PASSWORD.finditer(line) if not re.search(r"[$<{%*]", m.group(1))
                 and m.group(1).lower() not in SAMPLE_WORDS and not LOCAL_LOGIN.search(m.group(0))]
        if not hits:
            found = list(QUOTED.finditer(line))
            if f.ext in CONFIG or f.name.startswith(".env"):
                found += UNQUOTED.finditer(line)
            hits = [("Hard-coded password or key", m.group(2), "CHECK") for m in found
                    if looks_real(m.group(2)) and m.group(1).lower() != m.group(2).lower()]
        if not hits and f.ext in DOCS:
            plain = re.sub(r"<[^>]+>", " ", line)
            hits = [("Password written in a document", m.group(1), "CHECK")
                    for m in PROSE.finditer(plain) if mixed(m.group(1))]
            line = plain if hits else line
        for name, value, status in hits:
            if value in seen:
                continue
            seen.add(value)
            in_test = f.test or TEST_LINE.search(line) or number >= rust_tests
            level, status = ("Medium", "CHECK") if in_test else ("High", status)
            at = max(0, line.find(value) - 80)
            # The value itself is blanked here, whatever pattern found it.
            shown = line[at:at + 200].replace(value, value[:3] + f"***({len(value)} characters, hidden)")
            yield Finding("secret", level, name, f.path, number, shown, SECRET_WHY, SECRET_FIX, status, "Security")


def call_name(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def built_text(node):
    """True when a string is put together from variables."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        sides = (node.left, node.right)
        return any(isinstance(s, ast.Constant) and isinstance(s.value, str) or built_text(s) for s in sides) \
            and not all(isinstance(s, ast.Constant) for s in sides)
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" \
        and isinstance(node.func.value, ast.Constant)


def sql_like(node):
    words = " ".join(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    return re.search(r"(?i)\b(select\b.+\bfrom|insert\s+into|update\b.+\bset|delete\s+from|drop\s+table)\b", words, re.S)


def sql_text(node):
    """The query with {} where each variable goes."""
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(sql_text(v) if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mod):
            return re.sub(r"%[sdr]", "{}", sql_text(node.left))
        return sql_text(node.left) + sql_text(node.right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return re.sub(r"\{[^}]*\}", "{}", sql_text(node.func.value))
    return "{}"


# A variable used as a value, as in: name = '{}' or VALUES ({}. Values can always be passed separately.
SQL_VALUE = re.compile(r"(?i)(?:[=<>]|\blike|\bvalues\s*\(|\bin\s*\(|\blimit|\boffset|\band|\bwhere)\s*['\"%]*\{\}")


def python(f, repo):
    """Uses the Python parser, so words inside comments and strings are never mistaken for code."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(f.text)
    except (SyntaxError, ValueError, RecursionError) as err:
        if "{{" not in f.text and "{%" not in f.text:
            line = getattr(err, "lineno", 1) or 1
            yield make(f, "py-syntax", "Medium", "Python file does not parse", line,
                       "Python cannot run this file, unless it was written for a different Python version.",
                       "Open the file at this line and fix the syntax.", "CHECK")
        return
    folder = f.path.split("/")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = call_name(node.func)
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            def flag(key):
                return isinstance(kw.get(key), ast.Constant) and kw[key].value is True
            if name in ("eval", "exec") and node.args and not isinstance(node.args[0], ast.Constant):
                yield make(f, "py-eval", "High", f"{name}() runs text as code", node.lineno,
                           "If any part of the text comes from a user, they can run anything on the server.",
                           "Use a parser such as ast.literal_eval, or a fixed list of allowed actions.", "CHECK")
            elif name.startswith("subprocess.") and flag("shell") and node.args and not isinstance(node.args[0], ast.Constant):
                yield make(f, "py-shell", "High", "Shell command built from a variable", node.lineno,
                           "Special characters in the value can start other commands.",
                           "Pass a list of arguments and remove shell=True.", "CHECK")
            elif name == "os.system" and node.args and not isinstance(node.args[0], ast.Constant):
                yield make(f, "py-shell", "High", "Shell command built from a variable", node.lineno,
                           "Special characters in the value can start other commands.",
                           "Use subprocess.run with a list of arguments.", "CHECK")
            elif name in ("pickle.load", "pickle.loads", "cPickle.loads"):
                yield make(f, "py-pickle", "Medium", "pickle loads data that can run code", node.lineno,
                           "A harmful pickle file runs code as soon as it is opened.",
                           "Use JSON, or only load files that your own program made.", "CHECK")
            elif name == "yaml.load" and not re.search("Safe|BaseLoader", ast.dump(node)):
                yield make(f, "py-yaml", "Medium", "yaml.load without the safe loader", node.lineno,
                           "Some loaders can create Python objects from the file.", "Use yaml.safe_load.", "CHECK")
            elif isinstance(kw.get("verify"), ast.Constant) and kw["verify"].value is False \
                    and name.split(".")[0] in ("requests", "httpx", "session", "client"):
                yield make(f, "py-tls", "High", "HTTPS certificate check is turned off", node.lineno,
                           "Someone on the network can read or change the traffic.", "Remove verify=False.")
            elif re.fullmatch(r"requests\.(get|post|put|patch|delete|head)", name) and "timeout" not in kw \
                    and not any(k.arg is None for k in node.keywords):
                yield make(f, "py-timeout", "Low", "Web request without a timeout", node.lineno,
                           "If the other server never answers, this program waits forever.", "Add timeout=10.")
            elif name.split(".")[-1] in ("execute", "executemany", "raw") and "." in name and node.args \
                    and built_text(node.args[0]) and sql_like(node.args[0]):
                if SQL_VALUE.search(sql_text(node.args[0])):
                    yield make(f, "py-sql", "High", "SQL query built from variables", node.lineno,
                               "If a value comes from a user, they can change the query (SQL injection).",
                               "Put placeholders in the query and pass the values separately.", "CHECK")
                else:
                    yield make(f, "py-sql-name", "Low", "Table or column name in SQL comes from a variable", node.lineno,
                               "It is only a problem if a user can choose the name.",
                               "Allow only names from a fixed list.", "CHECK")
            elif name.endswith(".run") and flag("debug"):
                yield make(f, "py-debug", "Medium", "Debug mode is switched on in code", node.lineno,
                           "Debug pages can show code and settings to visitors.", "Read it from an environment variable.")
        elif isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass) \
                and (node.type is None or call_name(node.type) in ("Exception", "BaseException")):
            yield make(f, "py-swallow", "Medium", "Errors are hidden", node.lineno,
                       "Every problem here is silently ignored, so failures are hard to notice.",
                       "Catch the exact error you expect, and log it.")
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is True \
                and any(isinstance(t, ast.Name) and t.id == "DEBUG" for t in node.targets) and "settings" in f.path:
            yield make(f, "py-debug", "Medium", "Debug mode is switched on in settings", node.lineno,
                       "Debug pages can show code and settings to visitors.", "Read it from an environment variable.", "CHECK")
        elif isinstance(node, ast.ImportFrom) and node.level and node.module:
            base = folder[:len(folder) - node.level + 1]
            target = "/".join(base + node.module.split("."))
            if node.level <= len(folder) + 1 and not module_exists(repo, target):
                yield make(f, "py-import", "High", f"Imports a file that is not in the repository: {node.module}",
                           node.lineno, "This code fails as soon as it is imported in a fresh copy.",
                           "Add the missing file, or remove the import.", "CHECK")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not f.test:
            size = (node.end_lineno or node.lineno) - node.lineno + 1
            if size > 150:
                yield Finding("py-long", "Low", "Very long function", f.path, node.lineno, f"{node.name}: {size} lines",
                              "Long functions are hard to test and easy to break.", "Split it into smaller functions.")


def module_exists(repo, target):
    if any(target + end in repo.path_set for end in (".py", "/__init__.py", ".pyi", ".pyx", ".c", ".cpp", ".rs")):
        return True
    return any(p.startswith((target + "/", target + ".")) for p in repo.path_set)


def make(f, rule, level, title, number, why, fix, status="CONFIRMED", area="Code"):
    text = f.lines[number - 1][1] if 0 < number <= len(f.lines) else ""
    return Finding(rule, LOWER[level] if f.test else level, title, f.path, number, text, why, fix, status, area)


# (rule, level, title, pattern, file types, why, fix, status)
LINE_RULES = [
    ("js-eval", "High", "eval() runs text as code", r"(?<![\w.$])eval\(\s*[^\"'`)\s]", JS,
     "If any part of the text comes from a user, they can run code.", "Use JSON.parse or a fixed list of actions.", "CHECK"),
    ("js-html", "Medium", "HTML is inserted without escaping", r"\.innerHTML\s*\+?=\s*(?![\"'`][^$+]*[\"'`]\s*;?\s*$)\S|dangerouslySetInnerHTML|\bv-html=", JS,
     "User text can become a script in the page (XSS).", "Use textContent, or clean the HTML first.", "CHECK"),
    ("js-sql", "High", "SQL query built from variables", r"(?i)\b(?:query|execute|raw)\(\s*`[^`]*\b(?:select|insert|update|delete)\b[^`]*\$\{", JS,
     "If a value comes from a user, they can change the query (SQL injection).", "Use query parameters.", "CHECK"),
    ("js-shell", "High", "Shell command built from a variable", r"\bexec(?:Sync)?\(\s*(?:`[^`]*\$\{|[\"'][^\"']*[\"']\s*\+)", JS,
     "Special characters in the value can start other commands.", "Use execFile with a list of arguments.", "CHECK"),
    ("js-tls", "High", "HTTPS certificate check is turned off", r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\W+0", JS | CONFIG,
     "Someone on the network can read or change the traffic.", "Remove this setting.", "CONFIRMED"),
    ("java-sql", "High", "SQL query built from variables", r"\.(?:executeQuery|executeUpdate|prepareStatement|createQuery)\(\s*\"(?i:select|insert|update|delete)\b[^\"]*\"\s*\+", {".java", ".kt", ".cs"},
     "If a value comes from a user, they can change the query (SQL injection).", "Use ? placeholders.", "CHECK"),
    ("php-sql", "High", "User input goes straight into SQL", r"(?i)(?:query|exec)\(.*\b(?:select|insert|update|delete)\b.*\$_(?:GET|POST|REQUEST)", {".php"},
     "A visitor can change the query (SQL injection).", "Use prepared statements.", "CONFIRMED"),
    ("pipe-shell", "Medium", "Downloads a script and runs it at once", r"^(?!.*[0-9a-f]{40}).*\b(?:curl|wget)\b[^|#\n]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b", {".sh", ".bash", ".yml", ".yaml", ""},
     "Nobody checks the script before it runs, and it can change at any time.", "Download it, check its checksum, then run it.", "CONFIRMED"),
    ("privileged", "High", "Container has full control of the host", r"^\s*privileged\s*:\s*true|--privileged\b", {".yml", ".yaml", ".sh"},
     "A break-in to this container becomes a break-in to the whole server.", "Give only the exact permissions needed.", "CHECK"),
    ("conflict", "High", "Unfinished merge left in the file", r"^(?:<{7} |>{7} )\S", None,
     "The file contains two versions at once and is broken.", "Finish the merge and delete the markers.", "CONFIRMED"),
    ("my-path", "Low", "Path that only exists on one person's computer", r"(?:(?<![\w.~/])/(?:home|Users)/(?!runner\b|node\b|app\b|user(?:name)?\b|ubuntu\b|vscode\b|codespace\b|linuxbrew\b|\$|<|\{)[a-z][\w.-]+/|\bC:\\{1,2}Users\\{1,2}(?!Public|user(?:name)?\b|<|%|\$)\w+)",
     {".py", ".sh", ".bash", ".js", ".ts", ".yml", ".yaml", ".json", ".toml", ".ini", ".env", ".java"},
     "It will not work on anyone else's computer, unless it is a path inside a container.", "Use a relative path or a setting.", "CHECK"),
]
COMPILED = [(r[0], r[1], r[2], re.compile(r[3]), *r[4:]) for r in LINE_RULES]
COMMENT = re.compile(r"^\s*(//|#|\*|/\*|<!--)")


def line_checks(f):
    if f.kind != "text":
        return
    for rule, level, title, pattern, types, why, fix, status in COMPILED:
        if types is not None and f.ext not in types:
            continue
        for number, line in f.lines:
            if len(line) <= 2000 and pattern.search(line) and (rule == "conflict" or not COMMENT.match(line)):
                yield Finding(rule, LOWER[level] if f.test else level, title, f.path, number, line, why, fix, status,
                              "Security" if level == "High" and rule != "conflict" else "Code")


def containers(f):
    low = f.name.lower()
    if low == "dockerfile" or low.startswith("dockerfile.") or low.endswith(".dockerfile"):
        stages, last, user = set(), None, False
        for number, line in f.lines:
            m = re.match(r"(?i)\s*FROM\s+(?:--\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line)
            if m:
                image, last, user = m.group(1), number, False
                tail = image.rsplit("/", 1)[-1]
                if image.lower() not in stages and image != "scratch" and "$" not in image and "@" not in image \
                        and (":" not in tail or tail.endswith(":latest")):
                    yield make(f, "image-tag", "Medium", "Base image has no fixed version", number,
                               "The next build can silently use a different version.", "Name an exact version.", area="Deployment")
                if m.group(2):
                    stages.add(m.group(2).lower())
            elif re.match(r"(?i)\s*USER\s+(?!root\b|0\b)", line):
                user = True
        if last and not user:
            yield make(f, "docker-root", "Medium", "Container may run as the root user", last,
                       "If the app is broken into, the attacker gets more power.",
                       "Add a normal user and a USER line. Check whether the base image already sets one.", "CHECK", "Deployment")
    elif re.search(r"compose.*\.ya?ml$", low):
        for number, line in f.lines:
            m = re.match(r"\s*image\s*:\s*[\"']?([^\s\"'#]+)", line)
            # A plain name next to "build:" is made on this computer, so it has no version to fix.
            if m and ":" not in m.group(1) and re.search(r"^\s*build\s*:", f.text, re.M):
                continue
            if m and "@" not in m.group(1) and re.search(r"(:|:-)(latest|stable|main|master)\}?$|^[^:]+$", m.group(1)):
                yield make(f, "image-tag", "Medium", "Image has no fixed version", number,
                           "Two people can run different versions of the same project.", "Name an exact version.", area="Deployment")
    elif f.path.startswith(".github/workflows/") and "pull_request_target" in f.text:
        for number, line in f.lines:
            if re.search(r"ref\s*:.*github\.event\.pull_request\.head|ref\s*:.*github\.head_ref", line):
                runs = re.search(r"^\s*(?:- )?run\s*:", f.text, re.M)
                yield make(f, "ci-untrusted", "High" if runs else "Medium", "CI may run a stranger's code with your secrets", number,
                           "Anyone who opens a pull request could reach the repository's secrets.",
                           "Use the pull_request event, or do not check out the pull request's code.", "CHECK", "Security")


def run(repo):
    repo.path_set = set(repo.all_paths)
    for f in repo.files:
        yield from secrets(f)
        yield from line_checks(f)
        if f.kind == "text":
            yield from containers(f)
            if f.ext == ".py":
                yield from python(f, repo)
