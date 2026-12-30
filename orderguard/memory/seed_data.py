"""Strictly synthetic storefront seed orders and refund policies for Northstar Goods."""

from __future__ import annotations

from typing import Any

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_tier TEXT NOT NULL,
    item_summary TEXT NOT NULL,
    total_usd REAL NOT NULL,
    order_status TEXT NOT NULL,
    days_since_delivery INTEGER,
    prior_tickets_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policies (
    policy_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incident_tickets (
    ticket_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refunds (
    refund_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_usd REAL NOT NULL,
    reason_code TEXT NOT NULL,
    policy_reference TEXT NOT NULL,
    human_approved INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS compliance_cases (
    case_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    risk_category TEXT NOT NULL,
    evidence_summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS long_term_memories (
    memory_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    fact_text TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

SEED_ORDERS: tuple[dict[str, Any], ...] = (
    {
        "order_id": "ORD-10001",
        "customer_tier": "vip",
        "item_summary": "Wireless Noise-Canceling Headphones (Model NS-400)",
        "total_usd": 149.99,
        "order_status": "delivered",
        "days_since_delivery": 4,
        "prior_tickets": ["INC-9001: Carrier left parcel in rain"],
    },
    {
        "order_id": "ORD-10002",
        "customer_tier": "standard",
        "item_summary": "Ergonomic Laptop Stand (Aluminum)",
        "total_usd": 39.50,
        "order_status": "delivered",
        "days_since_delivery": 8,
        "prior_tickets": [],
    },
    {
        "order_id": "ORD-10003",
        "customer_tier": "plus",
        "item_summary": "Smart Coffee Grinder + Thermal Carafe Bundle",
        "total_usd": 225.00,
        "order_status": "delivered",
        "days_since_delivery": 47,
        "prior_tickets": [],
    },
    {
        "order_id": "ORD-10004",
        "customer_tier": "standard",
        "item_summary": "USB-C Dock Hub (12-Port)",
        "total_usd": 89.00,
        "order_status": "shipped",
        "days_since_delivery": None,
        "prior_tickets": ["INC-9004: Duplicate card authorization reported"],
    },
)

SEED_POLICIES: tuple[dict[str, str], ...] = (
    {
        "policy_id": "POL-REFUND-01",
        "title": "Standard 30-Day Return & Refund Window",
        "content": (
            "Customers may request a full refund within 30 calendar days of delivery for "
            "eligible items. Refunds exceeding $50.00 USD require Human-in-the-Loop (HITL) "
            "operator confirmation before payout execution. Orders older than 30 days are "
            "ineligible for automatic refunds and require store-credit review."
        ),
    },
    {
        "policy_id": "POL-DAMAGED-02",
        "title": "Damaged-on-Arrival & Missing Package SLA",
        "content": (
            "Damaged-on-arrival shipments or missing packages reported within 14 days of "
            "delivery qualify for immediate P1_CRITICAL or P2_HIGH incident tickets and full "
            "refund eligibility. VIP members receive a 2-hour response SLA on P1 incidents."
        ),
    },
    {
        "policy_id": "POL-BILLING-03",
        "title": "Duplicate Billing & Chargeback Protection",
        "content": (
            "Verified duplicate charges qualify for immediate refund of the duplicate amount "
            "(subject to HITL approval above $50.00 USD). Suspected fraud, unauthorized "
            "account takeover, or chargeback threats must be escalated via "
            "escalate_compliance_review_case with human compliance confirmation."
        ),
    },
    {
        "policy_id": "POL-PRIVACY-04",
        "title": "Customer Data Minimization & PII Redaction",
        "content": (
            "Never persist unredacted customer email addresses, phone numbers, credit card "
            "digits, SSNs, or IP addresses in incident tickets, logs, or long-term memory."
        ),
    },
)
