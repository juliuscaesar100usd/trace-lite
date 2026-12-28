"""Session-scoped human review queue (Milestone 2B Stage 5).

A lightweight, dataset-isolated queue of analyst-marked items. Statuses are
workflow labels only ("To review", "Under review", "Review completed") and
never imply guilt or confirmed fraud. Review actions never modify canonical
risk scores, patterns or results.csv. No database or external persistence.
"""

from __future__ import annotations

import csv
import html
import io
import json
from datetime import datetime, timezone
from typing import Any

from services.investigation_service import (
    dataset_fingerprint,
    get_entity_evidence,
)

REVIEW_STATUSES = ["To review", "Under review", "Review completed"]
SESSION_QUEUE_PREFIX = "review_queue::"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def queue_session_key(dataset_fingerprint_value: str) -> str:
    return SESSION_QUEUE_PREFIX + str(dataset_fingerprint_value)


def _sanitize_note(note: Any) -> str:
    text = str(note or "")
    # Strip control characters and bound length; safe rendering is handled by
    # St.dataframe/escaped report output (never rendered as raw HTML).
    cleaned = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    return cleaned.strip()[:2000]


def _csv_safe(value: Any) -> str:
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


class ReviewQueue:
    """Deterministic in-memory review queue for one dataset fingerprint."""

    def __init__(self, dataset_fingerprint_value: str) -> None:
        self.dataset_fingerprint = str(dataset_fingerprint_value)
        self._items: dict[str, dict[str, Any]] = {}

    @staticmethod
    def item_key(entity_type: str, entity_id: str) -> str:
        return f"{str(entity_type).strip().lower()}:{str(entity_id).strip()}"

    def add(
        self,
        entity_type: str,
        entity_id: str,
        *,
        risk_score: int | None = None,
        risk_level: str | None = None,
        evidence_refs: list[str] | None = None,
        note: str = "",
        status: str = "To review",
        added_at: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        key = self.item_key(entity_type, entity_id)
        if key in self._items:
            return dict(self._items[key]), False
        if status not in REVIEW_STATUSES:
            raise ValueError(f"Invalid review status {status!r}.")
        item = {
            "key": key,
            "entity_type": str(entity_type).strip().lower(),
            "entity_id": str(entity_id).strip(),
            "risk_score": int(risk_score) if risk_score is not None else None,
            "risk_level": str(risk_level) if risk_level is not None else None,
            "status": status,
            "analyst_note": _sanitize_note(note),
            "evidence_refs": [str(r) for r in (evidence_refs or [])][:30],
            "added_at": added_at or _now_iso(),
            "dataset_fingerprint": self.dataset_fingerprint,
        }
        self._items[key] = item
        return dict(item), True

    def get(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        item = self._items.get(self.item_key(entity_type, entity_id))
        return dict(item) if item else None

    def contains(self, entity_type: str, entity_id: str) -> bool:
        return self.item_key(entity_type, entity_id) in self._items

    def update_status(self, entity_type: str, entity_id: str, status: str) -> dict[str, Any]:
        if status not in REVIEW_STATUSES:
            raise ValueError(
                f"Invalid review status {status!r}; expected one of {REVIEW_STATUSES}."
            )
        key = self.item_key(entity_type, entity_id)
        if key not in self._items:
            raise KeyError(f"Review item {key!r} not found.")
        self._items[key]["status"] = status
        return dict(self._items[key])

    def update_note(self, entity_type: str, entity_id: str, note: str) -> dict[str, Any]:
        key = self.item_key(entity_type, entity_id)
        if key not in self._items:
            raise KeyError(f"Review item {key!r} not found.")
        self._items[key]["analyst_note"] = _sanitize_note(note)
        return dict(self._items[key])

    def remove(self, entity_type: str, entity_id: str) -> bool:
        key = self.item_key(entity_type, entity_id)
        return self._items.pop(key, None) is not None

    def clear(self) -> None:
        self._items.clear()

    def list_items(self) -> list[dict[str, Any]]:
        # Deterministic: newest added first, then key.
        return sorted(
            (dict(v) for v in self._items.values()),
            key=lambda it: (str(it.get("added_at", "")), str(it.get("key", ""))),
            reverse=True,
        )

    def __len__(self) -> int:
        return len(self._items)

    def to_records(self) -> list[dict[str, Any]]:
        return self.list_items()

    def to_json(self) -> str:
        return json.dumps(self.to_records(), indent=2, ensure_ascii=False)

    def export_csv_bytes(self) -> bytes:
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(
            [
                "dataset_fingerprint",
                "entity_type",
                "entity_id",
                "risk_score",
                "risk_level",
                "status",
                "analyst_note",
                "evidence_refs",
                "added_at",
            ]
        )
        for item in self.list_items():
            writer.writerow(
                [
                    self.dataset_fingerprint,
                    _csv_safe(item["entity_type"]),
                    _csv_safe(item["entity_id"]),
                    item["risk_score"] if item["risk_score"] is not None else "",
                    _csv_safe(item["risk_level"] or ""),
                    item["status"],
                    _csv_safe(item["analyst_note"]),
                    _csv_safe("; ".join(item["evidence_refs"])),
                    item["added_at"],
                ]
            )
        return buffer.getvalue().encode("utf-8")


def get_queue(state: Any, dataset_fingerprint_value: str) -> ReviewQueue:
    """Load/create a queue from a session-state dict keyed by dataset fingerprint."""

    queue = ReviewQueue(dataset_fingerprint_value)
    key = queue_session_key(dataset_fingerprint_value)
    try:
        records = state.get(key, [])
    except Exception:
        records = []
    if isinstance(records, list):
        for item in records:
            if not isinstance(item, dict):
                continue
            try:
                queue.add(
                    item.get("entity_type", ""),
                    item.get("entity_id", ""),
                    risk_score=item.get("risk_score"),
                    risk_level=item.get("risk_level"),
                    evidence_refs=item.get("evidence_refs", []),
                    note=item.get("analyst_note", ""),
                    status=item.get("status", "To review"),
                    added_at=item.get("added_at"),
                )
            except Exception:
                continue
    return queue


def save_queue(state: Any, queue: ReviewQueue) -> None:
    key = queue_session_key(queue.dataset_fingerprint)
    try:
        state[key] = queue.to_records()
    except Exception:
        state[key] = queue.to_records()


def _entity_canonical_fields(result, entity_type: str, entity_id: str) -> tuple[int | None, str | None, list[str]]:
    etype = str(entity_type).lower()
    eid = str(entity_id)
    if etype == "transaction":
        row = result.transactions[result.transactions["transaction_id"].astype(str) == eid]
        if len(row):
            r = row.iloc[0]
            return int(r["risk_score"]), str(r["risk_level"]), [
                f"Transaction {eid}",
                f"Account {r['sender_account']}",
                f"Account {r['receiver_account']}",
            ]
    elif etype == "account":
        row = result.accounts[result.accounts["account"].astype(str) == eid]
        if len(row):
            r = row.iloc[0]
            return int(r["risk_score"]), str(r["risk_level"]), [f"Account {eid}"]
    elif etype == "pattern":
        for p in result.patterns:
            if str(p.get("pattern_id")) == eid:
                score = p.get("pattern_risk_score")
                level = None
                if score is not None:
                    from analytics.risk_scoring import classify_risk_level

                    level = classify_risk_level(int(score))
                return (int(score) if score is not None else None), level, [f"Pattern {eid}"]
    elif etype == "chain":
        for c in result.chains:
            if str(c.get("chain_id")) == eid:
                score = c.get("chain_risk_score")
                level = None
                if score is not None:
                    from analytics.risk_scoring import classify_risk_level

                    level = classify_risk_level(int(score))
                return (int(score) if score is not None else None), level, [f"Chain {eid}"]
    elif etype == "community":
        for c in getattr(result, "communities", []) or []:
            if str(c.get("community_id")) == eid:
                return None, None, [f"Community {eid}"]
    return None, None, []


def mark_for_review_in_state(
    state: Any,
    result,
    entity_type: str,
    entity_id: str,
    *,
    note: str = "",
) -> tuple[dict[str, Any], bool]:
    """Add entity to the current dataset's session queue (no canonical mutation)."""

    fingerprint = dataset_fingerprint(result)
    queue = get_queue(state, fingerprint)
    etype = str(entity_type).strip().lower()
    eid = str(entity_id).strip()
    score, level, refs = _entity_canonical_fields(result, etype, eid)
    if not refs:
        # Validate through evidence service for clear error and provenance refs.
        try:
            packet = get_entity_evidence(result, etype, eid)
        except Exception as exc:
            raise ValueError(f"Unknown review entity {etype}:{eid}") from exc
        refs = list(packet.get("provenance_references", []))[:8]
        score = packet.get("risk_score")
        level = packet.get("risk_level")
    item, created = queue.add(
        etype, eid, risk_score=score, risk_level=level, evidence_refs=refs[:10], note=note
    )
    save_queue(state, queue)
    return item, created


def queue_for_result(state: Any, result) -> ReviewQueue:
    return get_queue(state, dataset_fingerprint(result))


def is_in_review_queue(state: Any, result, entity_type: str, entity_id: str) -> bool:
    return queue_for_result(state, result).contains(entity_type, entity_id)
