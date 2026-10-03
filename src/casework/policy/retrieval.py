"""Versioned policy retrieval: BM25 + local hashing embeddings, then an effective-date applicability mark.

Non-applicable passages stay in the result as marked context (expired/future) but can never support a decision.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime

from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.engine import Connection

from ..contracts.errors import ToolError
from ..store import schema as s
from ..store.db import iso
from .corpus import CATEGORIES

DIM = 256
_TOKEN = re.compile(r"[a-z0-9$]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _embed(text: str) -> list[float]:
    """Deterministic local embedding: hashed unigrams+bigrams, L2-normalised (no network, keyless demo)."""
    v = [0.0] * DIM
    toks = _tokens(text)
    for feat in toks + [a + "_" + b for a, b in zip(toks, toks[1:])]:
        h = int(hashlib.md5(feat.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0 if (h >> 8) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def applicability(effective_from: str, effective_until: str | None, event_at: str) -> str:
    if event_at < effective_from:
        return "future"
    if effective_until is not None and event_at >= effective_until:
        return "expired"
    return "applicable"


def search_policy(
    conn: Connection, query: str, category: str, event_at: datetime, limit: int = 5,
) -> list[dict]:
    if category not in CATEGORIES:
        raise ToolError("invalid_argument", f"unknown policy category: {category}")
    if not query or not query.strip():
        raise ToolError("invalid_argument", "query is required")
    limit = max(1, min(int(limit), 5))
    event_iso = iso(event_at)

    rows = conn.execute(
        select(s.policy_passages, s.policies)
        .select_from(s.policy_passages.join(s.policies, s.policies.c.policy_id == s.policy_passages.c.policy_id))
        .where(s.policies.c.category == category)
        .order_by(s.policies.c.version, s.policy_passages.c.section)
    ).all()
    if not rows:
        return []

    docs = [_tokens(r.text) for r in rows]
    bm = BM25Okapi(docs)
    q = _tokens(query)
    lex = [float(x) for x in bm.get_scores(q)]
    lex_max = max(lex) if lex and max(lex) > 0 else 1.0
    qe = _embed(query)

    out = []
    for r, lscore in zip(rows, lex):
        score = 0.5 * (max(lscore, 0.0) / lex_max) + 0.5 * max(_cos(qe, _embed(r.text)), 0.0)
        out.append({
            "passage_id": r.passage_id, "policy_id": r.policy_id, "version": r.version, "category": r.category,
            "section": r.section, "effective_from": r.effective_from, "effective_until": r.effective_until,
            "text": r.text, "text_hash": r.text_hash,
            "applicability": applicability(r.effective_from, r.effective_until, event_iso),
            "retrieval_score": round(float(score), 6),
            "rules": json.loads(r.rules_json),
        })
    rank = {"applicable": 0, "expired": 1, "future": 1}
    out.sort(key=lambda p: (rank[p["applicability"]], -p["retrieval_score"], p["passage_id"]))
    return out[:limit]


def best_applicable(conn: Connection, category: str, event_at: datetime, query: str) -> dict | None:
    """Top applicable passage for the category at the governing event date, or None."""
    for p in search_policy(conn, query, category, event_at, limit=5):
        if p["applicability"] == "applicable":
            return p
    return None
