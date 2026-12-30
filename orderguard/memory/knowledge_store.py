"""Persistent SQLite database for synthetic orders, policies, tickets, and long-term memory.

Provides deterministic full-text + vector cosine similarity retrieval locally so
the agent runs cleanly without external dependencies, alongside a clean adapter
boundary for Google Cloud Vertex AI Search in production deployments.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orderguard.memory.seed_data import SCHEMA_DDL, SEED_ORDERS, SEED_POLICIES
from orderguard.observability.pii_redactor import PIIRedactor, get_pii_redactor
from orderguard.schemas.tools import OrderRecord, PolicySnippet

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> Counter[str]:
    return Counter(_TOKEN_RE.findall(text.lower()))


def _cosine_similarity(left: Counter[str], right: Counter[str]) -> float:
    if not left or not right:
        return 0.0
    common = set(left) & set(right)
    dot = sum(left[t] * right[t] for t in common)
    norm_l = math.sqrt(sum(v * v for v in left.values()))
    norm_r = math.sqrt(sum(v * v for v in right.values()))
    if norm_l == 0.0 or norm_r == 0.0:
        return 0.0
    return round(dot / (norm_l * norm_r), 4)


class PersistentKnowledgeStore:
    """SQLite-backed operational database, policy retriever, and long-term memory store."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._redactor = redactor or get_pii_redactor()
        self._init_schema()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_DDL)

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            if order_count == 0:
                for order in SEED_ORDERS:
                    conn.execute(
                        """
                        INSERT INTO orders (
                            order_id, customer_tier, item_summary, total_usd,
                            order_status, days_since_delivery, prior_tickets_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            order["order_id"],
                            order["customer_tier"],
                            order["item_summary"],
                            order["total_usd"],
                            order["order_status"],
                            order["days_since_delivery"],
                            json.dumps(order["prior_tickets"]),
                        ),
                    )
            policy_count = conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
            if policy_count == 0:
                for policy in SEED_POLICIES:
                    conn.execute(
                        "INSERT INTO policies (policy_id, title, content) VALUES (?, ?, ?)",
                        (policy["policy_id"], policy["title"], policy["content"]),
                    )

    def get_order(self, order_id: str, *, include_prior_tickets: bool = True) -> OrderRecord | None:
        """Retrieve a persisted order record by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            if row is None:
                return None
            prior_tickets: list[str] = (
                json.loads(row["prior_tickets_json"]) if include_prior_tickets else []
            )
            if include_prior_tickets:
                ticket_rows = conn.execute(
                    "SELECT ticket_id, severity, category FROM incident_tickets WHERE order_id = ?",
                    (order_id,),
                ).fetchall()
                for t in ticket_rows:
                    prior_tickets.append(f"{t['ticket_id']}: {t['severity']} ({t['category']})")
            return OrderRecord(
                order_id=row["order_id"],
                customer_tier=row["customer_tier"],
                item_summary=row["item_summary"],
                total_usd=float(row["total_usd"]),
                order_status=row["order_status"],
                days_since_delivery=row["days_since_delivery"],
                prior_tickets=prior_tickets,
            )

    def search_policies(self, query: str, *, top_k: int = 3) -> list[PolicySnippet]:
        """Rank persistent policy records via TF cosine similarity over tokenized text."""
        query_vec = _tokenize(query)
        with self._connect() as conn:
            rows = conn.execute("SELECT policy_id, title, content FROM policies").fetchall()

        scored: list[PolicySnippet] = []
        for row in rows:
            doc_vec = _tokenize(f"{row['title']} {row['content']}")
            score = _cosine_similarity(query_vec, doc_vec)
            if score > 0.0:
                scored.append(
                    PolicySnippet(
                        policy_id=row["policy_id"],
                        title=row["title"],
                        excerpt=row["content"],
                        relevance_score=min(1.0, score),
                    )
                )
        scored.sort(key=lambda item: item.relevance_score, reverse=True)
        return scored[:top_k]

    def create_incident_ticket(
        self, *, order_id: str, severity: str, category: str, summary: str
    ) -> str:
        """Persist a PII-scrubbed incident ticket and return its generated ID."""
        ticket_id = f"INC-{uuid.uuid4().hex[:8].upper()}"
        clean_summary = self._redactor.redact_text(summary)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO incident_tickets
                (ticket_id, order_id, severity, category, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket_id,
                    order_id,
                    severity,
                    category,
                    clean_summary,
                    datetime.now(UTC).isoformat(),
                ),
            )
        return ticket_id

    def record_refund(
        self,
        *,
        order_id: str,
        amount_usd: float,
        reason_code: str,
        policy_reference: str,
        human_approved: bool,
    ) -> str:
        """Persist a verified refund payout and return its generated refund ID."""
        refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO refunds
                (refund_id, order_id, amount_usd, reason_code, policy_reference,
                 human_approved, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    refund_id,
                    order_id,
                    amount_usd,
                    reason_code,
                    policy_reference,
                    1 if human_approved else 0,
                    datetime.now(UTC).isoformat(),
                ),
            )
        return refund_id

    def record_compliance_case(
        self, *, order_id: str, risk_category: str, evidence_summary: str
    ) -> str:
        """Persist a PII-scrubbed compliance escalation case and return its ID."""
        case_id = f"CMP-{uuid.uuid4().hex[:8].upper()}"
        clean_evidence = self._redactor.redact_text(evidence_summary)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO compliance_cases
                (case_id, order_id, risk_category, evidence_summary, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    order_id,
                    risk_category,
                    clean_evidence,
                    datetime.now(UTC).isoformat(),
                ),
            )
        return case_id

    def save_memory_fact(
        self, *, user_id: str, session_id: str, fact_text: str, tags: list[str]
    ) -> str:
        """Persist a PII-scrubbed long-term memory fact for cross-session recall."""
        memory_id = f"MEM-{uuid.uuid4().hex[:8].upper()}"
        clean_fact = self._redactor.redact_text(fact_text)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO long_term_memories
                (memory_id, user_id, session_id, fact_text, tags_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    user_id,
                    session_id,
                    clean_fact,
                    json.dumps(tags),
                    datetime.now(UTC).isoformat(),
                ),
            )
        return memory_id

    def search_memories(
        self, *, user_id: str, query: str, top_k: int = 5
    ) -> list[dict[str, Any]]:
        """Retrieve relevant persisted long-term memories for a user."""
        query_vec = _tokenize(query)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT memory_id, session_id, fact_text, tags_json, created_at
                FROM long_term_memories
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (user_id,),
            ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            score = _cosine_similarity(query_vec, _tokenize(row["fact_text"]))
            results.append(
                {
                    "memory_id": row["memory_id"],
                    "session_id": row["session_id"],
                    "fact_text": row["fact_text"],
                    "tags": json.loads(row["tags_json"]),
                    "score": score,
                }
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]


_STORE: PersistentKnowledgeStore | None = None


def set_knowledge_store(store: PersistentKnowledgeStore) -> None:
    """Register the active `PersistentKnowledgeStore` (used by runtime and tests)."""
    global _STORE
    _STORE = store


def get_knowledge_store() -> PersistentKnowledgeStore:
    """Return the active `PersistentKnowledgeStore`, initializing from settings if needed."""
    global _STORE
    if _STORE is None:
        from orderguard.config.settings import get_settings

        settings = get_settings()
        _STORE = PersistentKnowledgeStore(settings.knowledge_db_path)
    return _STORE
