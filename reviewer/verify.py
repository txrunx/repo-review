"""Check what an AI reviewer claims against the real files. Claims without proof are rejected."""
import re

from .findings import LEVELS, Finding

NEED = ("title", "level", "why", "fix")


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


def locate(f, quote, line):
    """Line number where the quote really is, closest to the claimed line. None if it is nowhere."""
    rows = [(n, squash(t)) for n, t in f.lines if squash(t)]
    want = [squash(q) for q in quote.splitlines() if squash(q)]
    hits = [rows[i][0] for i in range(len(rows) - len(want) + 1)
            if all(w in rows[i + k][1] for k, w in enumerate(want))]
    return min(hits, key=lambda n: abs(n - line)) if hits else None


def find_word(repo, word):
    """First place where a word appears in a file name or a readable file."""
    word = word.lower()
    for path in repo.all_paths:
        if word in path.lower():
            return path
    for f in repo.files:
        for number, row in f.lines:
            if word in row.lower():
                return f"{f.path}:{number}"
    return None


def judge(repo, claim):
    """Return (finding, None) when the files support the claim, or (None, reason) when they do not."""
    if not isinstance(claim, dict) or any(not isinstance(claim.get(k), str) or not claim[k].strip() for k in NEED):
        return None, "title, level, why or fix is missing"
    if claim["level"] not in LEVELS:
        return None, "level must be High, Medium or Low"
    base = {"rule": "ai", "level": claim["level"], "title": claim["title"], "why": claim["why"], "fix": claim["fix"],
            "status": "CHECK", "area": str(claim.get("area", "Code"))}

    if "absent_text" in claim:
        words = claim["absent_text"] if isinstance(claim["absent_text"], list) else [claim["absent_text"]]
        if not words or any(not isinstance(w, str) or len(w.strip()) < 3 for w in words):
            return None, "absent_text needs words of at least 3 letters"
        for word in words:
            place = find_word(repo, word.strip())
            if place:
                return None, f"it says \"{word}\" is missing, but it appears in {place}"
        return Finding(path="(whole project)", line=0, evidence="Searched for: " + ", ".join(words),
                       source="AI, searched and not found", **base).finish(), None

    if "absent_file" in claim:
        name = claim["absent_file"]
        if not isinstance(name, str) or len(name.strip()) < 3:
            return None, "absent_file needs a file or folder name"
        place = next((p for p in repo.all_paths if name.strip().lower() in p.lower()), None)
        if place:
            return None, f"it says the file \"{name}\" is missing, but there is {place}"
        if "quote" not in claim:
            return Finding(path="(whole project)", line=0, evidence="No file name contains: " + name,
                           source="AI, searched and not found", **base).finish(), None

    f = repo.by_path.get(str(claim.get("file", "")).replace("\\", "/"))
    quote, line = claim.get("quote"), claim.get("line")
    if f is None:
        return None, "the file does not exist in the repository"
    if not isinstance(line, int) or isinstance(line, bool):
        return None, "the line number is missing"
    if not isinstance(quote, str) or len(squash(quote)) < 8:
        return None, "the quote is missing or too short to prove anything"
    real = locate(f, quote, line)
    if real is None:
        return None, f"the quoted code is not in {f.path}"
    source = "AI, quote found in the file" if real == line else f"AI, quote found (line corrected from {line})"
    return Finding(path=f.path, line=real, evidence=quote, source=source, **base).finish(), None


def check(repo, claims):
    if not isinstance(claims, list):
        raise ValueError("The AI file must contain a list of findings.")
    accepted, rejected = [], []
    for claim in claims:
        finding, reason = judge(repo, claim)
        if finding:
            accepted.append(finding)
        else:
            rejected.append({"title": str(claim.get("title", "?")) if isinstance(claim, dict) else "?", "reason": reason})
    return accepted, rejected
