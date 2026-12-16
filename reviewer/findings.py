"""The finding record and the masking that keeps secrets out of every report."""
import hashlib
import re
from dataclasses import asdict, dataclass

LEVELS = ["High", "Medium", "Low"]


@dataclass
class Finding:
    rule: str
    level: str
    title: str
    path: str
    line: int
    evidence: str
    why: str
    fix: str
    status: str = "CONFIRMED"   # CONFIRMED = the code itself proves it. CHECK = a person must judge.
    area: str = "Code"
    source: str = "offline"
    id: str = ""

    def finish(self):
        self.evidence = mask_text(self.evidence).strip()[:220]
        # No line number in the id, so a finding keeps its id when code above it moves.
        key = "|".join([self.rule, self.path, re.sub(r"\s+", " ", self.evidence)])
        self.id = hashlib.sha256(key.encode()).hexdigest()[:10]
        return self

    def as_dict(self):
        return asdict(self)


# Formats that belong to one service, so a match is almost never an accident.
TOKENS = [
    # The header alone is often an example, so real key text must follow it.
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----(?:\\n|[\s+\"'])*[A-Za-z0-9+/=]{40,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}(?![\w-])")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{30,}")),
    ("OpenAI key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_]{40,}")),
    ("Stripe live key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{20,}")),
    ("InvenTree token", re.compile(r"\binv-\d-[0-9a-f]{8,}\.[0-9a-f]{20,}")),
]
URL_PASSWORD = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@\"']+:([^\s:/@\"']{4,})@[\w.-]+", re.I)
KEYWORD = r"[\w.-]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)[\w-]*"
QUOTED = re.compile(rf"(?i)\b({KEYWORD})[\"']?\s*(?:=>|[:=])\s*[\"']([^\"'\s]{{6,}})[\"']")
UNQUOTED = re.compile(rf"(?i)^\s*(?:export\s+|-\s+)?({KEYWORD})\s*[:=]\s*([^\s\"'#]{{6,}})\s*(?:#.*)?$")
PROSE = re.compile(r"(?i)\bpassword\b[^\w\n]{1,30}(?:is\b\W{1,5})?([A-Za-z0-9][\w!@#$%&*-]{9,})")
PLACEHOLDER = re.compile(
    r"(?i)(example|change|your|placeholder|dummy|sample|xxx|\*\*\*|\.\.\.|todo|redacted|insert|replace|"
    r"none|null|undefined|process\.env|environ|getenv|config\.|settings\.|self\.|secrets\.)|^[$%<{\[(/]|^https?:|[({]|^[\^~=<>]*\d+\.\d+")


def mask(value):
    return f"{value[:3]}***({len(value)} characters, hidden)" if len(value) > 8 else "***(hidden)"


def looks_real(value):
    """Keep likely secrets, drop labels, variable names and placeholders."""
    if PLACEHOLDER.search(value) or len(set(value)) < 4:
        return False
    return bool(re.search(r"\d", value) or re.search(r"[!@#$%^&*+=]", value))


def mixed(value):
    return all(re.search(p, value) for p in ("[a-z]", "[A-Z]", r"\d")) and not PLACEHOLDER.search(value)


def mask_text(text):
    for _, pattern in TOKENS:
        text = pattern.sub(lambda m: mask(m.group(0)), text)
    for pattern, group in ((URL_PASSWORD, 1), (QUOTED, 2), (UNQUOTED, 2), (PROSE, 1)):
        def hide(m, g=group):
            start, end = m.start(g) - m.start(0), m.end(g) - m.start(0)
            value = m.group(g)
            if "***" in value or re.match(r"[$<{(]", value):
                return m.group(0)
            return m.group(0)[:start] + mask(value) + m.group(0)[end:]
        text = pattern.sub(hide, text)
    return text
