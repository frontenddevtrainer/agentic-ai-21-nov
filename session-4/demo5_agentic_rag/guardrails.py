"""Data-leak guardrail: mask PII and secrets before any text is sent to the LLM.

Two layers use the same `redact()` function:
  1. graph nodes redact the question (guard node) and every retrieved chunk (retrieve node),
     so the trace shows exactly what was masked;
  2. GuardedLLM wraps the chat model and redacts every outgoing message - a backstop so no
     node (now or added later) can send raw sensitive data to the model.

Regexes are a teaching-sized guardrail, not a complete DLP product: they catch common formats
(emails, phones, SSNs, Luhn-valid card numbers, IBANs, API keys, passwords) and nothing else.
"""
import re
from collections import Counter


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


# (label, pattern, value_group) - value_group > 0 masks only that group (keeps e.g. "password: ").
# Order matters: most specific first, so an API key is not half-eaten by a looser pattern.
PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), 0),
    ("API_KEY", re.compile(r"\b(?:sk-(?:or-|proj-|ant-)?[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}"
                           r"|xox[abpr]-[A-Za-z0-9-]{10,})"), 0),
    ("API_KEY", re.compile(r"(\bBearer\s+)([A-Za-z0-9._~+/-]{16,}=*)"), 2),
    ("PASSWORD", re.compile(r"(?i)(\b(?:password|passwd|pwd|passphrase|secret|api[_ -]?key|access[_ -]?token)\b"
                            r"[\"']?\s*[:=]\s*[\"']?)((?!\[)[^\s\"',;]+)"), 2),
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), 0),  # Luhn-checked below
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), 0),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), 0),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?\b"), 0),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)\s?|\d{3}[ .-])\d{3}[ .-]\d{4}\b"), 0),
]


def redact(text: str) -> tuple[str, Counter]:
    """Return (text with sensitive values replaced by [LABEL], counts per label)."""
    counts: Counter = Counter()
    for label, pattern, group in PATTERNS:
        def sub(m: re.Match, label=label, group=group) -> str:
            if label == "CARD" and not _luhn_ok(re.sub(r"\D", "", m.group(0))):
                return m.group(0)
            counts[label] += 1
            if group:
                return m.group(0)[: m.start(group) - m.start(0)] + f"[{label}]" + m.group(0)[m.end(group) - m.start(0):]
            return f"[{label}]"
        text = pattern.sub(sub, text)
    return text, counts


def redact_doc(doc: dict) -> tuple[dict, Counter]:
    """Redact the text fields of a retrieved chunk (returns a new dict)."""
    counts: Counter = Counter()
    clean = dict(doc)
    for field in ("text", "heading"):
        if isinstance(clean.get(field), str):
            clean[field], c = redact(clean[field])
            counts += c
    return clean, counts


def describe(counts: Counter) -> str:
    return f"masked {dict(counts)}" if counts else "clean"


class GuardedLLM:
    """Wraps a chat model; every message is redacted before it leaves the process."""

    def __init__(self, llm):
        self.llm = llm
        self.masked: Counter = Counter()  # running total of what the backstop had to catch

    def _clean(self, message):
        content = message.content
        if isinstance(content, str):
            content, c = redact(content)
        else:
            c, blocks = Counter(), []
            for block in content:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    text, bc = redact(block["text"])
                    block, c = {**block, "text": text}, c + bc
                blocks.append(block)
            content = blocks
        self.masked += c
        return message.model_copy(update={"content": content})

    def invoke(self, messages, *args, **kwargs):
        return self.llm.invoke([self._clean(m) for m in messages], *args, **kwargs)

    def __getattr__(self, name):  # anything else (bind_tools, etc.) goes to the real model
        return getattr(self.llm, name)
