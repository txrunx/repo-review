"""Find and read the files of a repository. Nothing from the repository is ever run."""
import bisect
import json
import os
import re
import subprocess
import zipfile

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "venv", ".venv", "__pycache__", "dist", "build",
    "target", "vendor", ".next", ".nuxt", ".gradle", "coverage", ".tox", ".mypy_cache",
    ".pytest_cache", ".idea", ".terraform", "Pods",
}
# Often made by a tool, but also normal names for source code. Committed files decide.
MAYBE_SOURCE = {"build", "target", "coverage"}
BINARY = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".pdf", ".zip", ".gz", ".tgz",
    ".tar", ".7z", ".rar", ".jar", ".war", ".class", ".exe", ".dll", ".so", ".dylib", ".woff",
    ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".mov", ".avi", ".wav", ".xlsx", ".pptx",
    ".pyc", ".db", ".sqlite", ".sqlite3", ".bin", ".pt", ".onnx", ".wasm", ".keystore", ".jks",
}
MAX_BYTES = 2_000_000
MAX_CAST_BYTES = 20_000_000
TEST_PART = re.compile(r"(^|/)(tests?|__tests__|spec|specs|e2e|fixtures?|testdata|examples?|samples?|mocks?)(/|$)", re.I)
TEST_NAME = re.compile(r"(^test_.*|^tests?\.py|.*_test\.\w+|.*\.(test|spec)\.\w+|.*Tests?\.(java|kt|cs))$")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")


def git(root, *args, check=False):
    """Run a read-only git command with features that could start other programs turned off."""
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
           "-C", str(root), *args]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and out.returncode:
        raise RuntimeError(out.stderr.strip())
    return out.stdout if out.returncode == 0 else ""


def is_test(path):
    return bool(TEST_PART.search(os.path.dirname(path)) or TEST_NAME.match(os.path.basename(path)))


class SourceFile:
    """One readable file. `lines` are (line number in the real file, text)."""

    def __init__(self, path, text, kind="text", line_numbers=None):
        self.path = path
        self.text = text
        self.kind = kind
        self.ext = os.path.splitext(path)[1].lower()
        self.name = os.path.basename(path)
        self.test = is_test(path)
        rows = text.splitlines()
        numbers = line_numbers or range(1, len(rows) + 1)
        self.lines = list(zip(numbers, rows))


def read_cast(path, rel):
    """Turn an asciinema recording into the text the viewer saw."""
    with open(path, encoding="utf-8") as fh:
        raw = fh.read().splitlines()
    header = json.loads(raw[0])
    if not isinstance(header, dict) or header.get("version") not in (2, 3):
        raise ValueError("not an asciicast v2/v3 file")
    starts, at, chunks, times, size = [], [], [], [], 0
    for number, row in enumerate(raw[1:], 2):
        if not row.strip() or row.startswith("#"):
            continue
        event = json.loads(row)
        times.append(float(event[0]))
        if event[1] != "o":
            continue
        chunk = ANSI.sub("", event[2]).replace("\r\n", "\n").replace("\r", "\n")
        starts.append(size)
        at.append(number)
        chunks.append(chunk)
        size += len(chunk)
    if header["version"] == 3:      # v3 stores the gap since the last event
        total, absolute = 0.0, []
        for gap in times:
            total += gap
            absolute.append(total)
        times = absolute
    text = "".join(chunks)
    numbers, pos = [], 0
    for row in text.splitlines(keepends=True):
        numbers.append(at[max(0, bisect.bisect_right(starts, pos) - 1)] if at else 1)
        pos += len(row)
    source = SourceFile(rel, text, "cast", numbers)
    gaps = [b - a for a, b in zip([0.0] + times, times)]
    source.cast = {"seconds": times[-1] if times else 0, "active": sum(min(g, 2) for g in gaps),
                   "longest_pause": max(gaps, default=0), "title": header.get("title") or ""}
    return source


def read_docx(path, rel):
    with zipfile.ZipFile(path) as zf:
        info = zf.getinfo("word/document.xml")
        if info.file_size > MAX_CAST_BYTES:
            raise ValueError("document too large")
        xml = zf.read(info).decode("utf-8", "replace")
    text = "\n".join(re.sub(r"<[^>]+>", "", p) for p in re.split(r"</w:p>", xml))
    return SourceFile(rel, text, "docx")


class Repo:
    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.files, self.skipped, self.all_paths, self.sizes = [], [], [], {}
        self.is_git = bool(git(self.root, "rev-parse", "--git-dir"))
        self.commit = git(self.root, "rev-parse", "HEAD").strip()
        self.tracked = set(filter(None, git(self.root, "ls-files", "-z").split("\0")))
        self.tracked_dirs = {p[:i] for p in self.tracked for i, c in enumerate(p) if c == "/"}
        self._load()
        self.by_path = {f.path: f for f in self.files}

    def _load(self):
        for folder, dirs, names in os.walk(self.root):
            rel_dir = os.path.relpath(folder, self.root).replace(os.sep, "/")
            kept = []
            for d in sorted(dirs):
                rel = d if rel_dir == "." else f"{rel_dir}/{d}"
                if d in SKIP_DIRS and not (d in MAYBE_SOURCE and rel in self.tracked_dirs):
                    if d != ".git":
                        self.skipped.append((rel + "/", "dependency or build folder"))
                elif not os.path.islink(os.path.join(folder, d)):
                    kept.append(d)
            dirs[:] = kept
            for name in sorted(names):
                rel = name if rel_dir == "." else f"{rel_dir}/{name}"
                full = os.path.join(folder, name)
                # A link could point outside the repository, so it is never followed.
                if os.path.islink(full) or not os.path.realpath(full).startswith(self.root + os.sep):
                    self.skipped.append((rel, "link"))
                    continue
                # In a git repository review what is committed, not private local leftovers.
                if self.tracked and rel not in self.tracked:
                    continue
                self.all_paths.append(rel)
                self._read(full, rel)

    def _read(self, full, rel):
        ext = os.path.splitext(rel)[1].lower()
        try:
            size = self.sizes[rel] = os.path.getsize(full)
            if ext == ".cast" and size <= MAX_CAST_BYTES:
                self.files.append(read_cast(full, rel))
            elif ext == ".docx":
                self.files.append(read_docx(full, rel))
            elif ext in BINARY:
                self.skipped.append((rel, "binary file, not readable as text"))
            elif size > MAX_BYTES:
                self.skipped.append((rel, f"too large ({size / 1e6:.1f} MB)"))
            else:
                with open(full, "rb") as fh:
                    data = fh.read()
                if b"\0" in data[:8000]:
                    self.skipped.append((rel, "binary file, not readable as text"))
                else:
                    self.files.append(SourceFile(rel, data.decode("utf-8", "replace")))
        except (OSError, ValueError, KeyError, IndexError, TypeError, zipfile.BadZipFile) as err:
            self.skipped.append((rel, f"could not be read: {type(err).__name__}"))
