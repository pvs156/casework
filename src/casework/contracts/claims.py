"""Shared text check: which monetary actions does a draft claim were *completed*?

Used by both the verifier (rule 7) and the tool server (message precondition) so they cannot disagree.
"""
from __future__ import annotations

import re

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_DONE = re.compile(
    r"\b(?:has|have|was|were)\s+been\s+(?:issued|applied|processed|sent|credited|completed)\b"
    r"|\bwe\s+(?:have\s+|'ve\s+)?(?:issued|processed|applied|sent|credited)\b",
    re.I,
)
_PROPOSED = re.compile(r"\b(?:proposed|pending|will be|would be|once|if approved|subject to)\b", re.I)


def completed_claims(text: str) -> set[str]:
    """Return {'credit','refund'} for sentences that assert completion (not mere proposals)."""
    found: set[str] = set()
    for sent in _SENTENCE.split(text):
        low = sent.lower()
        if not _DONE.search(sent) or (_PROPOSED.search(sent) and not re.search(r"\bhas been (issued|applied|processed)\b", low)):
            continue
        if "credit" in low:
            found.add("credit")
        if "refund" in low:
            found.add("refund")
    return found
