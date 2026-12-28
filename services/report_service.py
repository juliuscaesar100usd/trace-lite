"""Analyst investigation report generation (Stage 5).

Pure read-only report builders consuming canonical investigation evidence
packets. Returns CSV and minimal standards-compliant PDF bytes for download;
never writes to official results.csv or any repository file. Optional AI draft
is included only when it is a validated external-AI response.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
from datetime import datetime, timezone
from typing import Any

AI_DRAFT_LABEL = "AI-generated investigation draft — verify against the evidence."
HUMAN_REVIEW_DISCLAIMER = (
    "Risk scores and detected patterns are analytical indicators for human review only. "
    "They are not proof of fraud, guilt, fund provenance or account control. "
    "Organizer ground-truth fraud labels are withheld from participants; no accuracy metric is claimed. "
    "A human analyst must verify evidence against authorized records before any decision."
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_report_text(value: Any, max_length: int = 4000) -> str:
    """Remove control characters, neutralize HTML and bound length."""

    text = str(value if value is not None else "")
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    text = text.strip()[:max_length]
    return html.escape(text, quote=False)


def _csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def sanitize_filename_part(value: Any, max_length: int = 48) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "entity"))
    text = text.strip("._") or "entity"
    return text[:max_length]


def report_filename(entity_type: str, entity_id: str, extension: str) -> str:
    ext = str(extension).lower().lstrip(".")
    if ext not in {"csv", "pdf"}:
        ext = "txt"
    return (
        f"TRACE_Lite_report_{sanitize_filename_part(entity_type)}_{sanitize_filename_part(entity_id)}.{ext}"
    )


def _verified_ai_draft(ai_response: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(ai_response, dict):
        return None
    if ai_response.get("mode") != "llm" or not ai_response.get("used_external_ai"):
        return None
    grounding = ai_response.get("grounding", {})
    if not isinstance(grounding, dict) or not grounding.get("validated"):
        return None
    if ai_response.get("label") != AI_DRAFT_LABEL:
        return None
    structured = ai_response.get("structured")
    if not isinstance(structured, dict):
        return None
    return structured


def build_report_rows(
    packet: dict[str, Any],
    *,
    ai_response: dict[str, Any] | None = None,
    analyst_note: str = "",
) -> list[dict[str, str]]:
    """Flatten canonical evidence packet into report section rows."""

    rows: list[dict[str, str]] = []

    def add(section: str, field: str, value: Any, details: Any = "") -> None:
        rows.append(
            {
                "section": str(section),
                "field": str(field),
                "value": str(value if value is not None else ""),
                "details": (
                    json.dumps(details, ensure_ascii=False, sort_keys=True, default=str)
                    if details not in ("", None)
                    else ""
                ),
            }
        )

    dataset = packet.get("dataset", {})
    add("branding", "application", "TRACE Lite — Milestone 2B")
    add("branding", "report_type", "Investigation Report")
    add("branding", "generated_utc", _now_iso())

    add("subject", "entity_type", packet.get("entity_type", ""))
    add("subject", "entity_id", packet.get("entity_id", ""))

    add("dataset_provenance", "fingerprint", dataset.get("fingerprint", ""))
    add("dataset_provenance", "source_name", dataset.get("source_name", ""))
    add("dataset_provenance", "source_sha256", dataset.get("source_sha256") or "")
    add(
        "dataset_provenance",
        "is_verified_organizer_dataset",
        str(bool(dataset.get("is_verified_organizer_dataset"))),
    )
    add("dataset_provenance", "provenance_note", dataset.get("provenance_note", ""))
    add("dataset_provenance", "scoring_method", dataset.get("scoring_method", ""))
    add("dataset_provenance", "family_decay", dataset.get("family_decay", ""))

    add("canonical_risk", "risk_score", packet.get("risk_score") if packet.get("risk_score") is not None else "n/a")
    add("canonical_risk", "risk_level", packet.get("risk_level") or "n/a")
    add(
        "canonical_risk",
        "authoritative_note",
        "Canonical scores are preserved from the analytical pipeline and are not recalculated by this report.",
    )
    if packet.get("pattern_risk_score") is not None:
        add("canonical_risk", "pattern_risk_score", packet.get("pattern_risk_score"))
        add("canonical_risk", "pattern_strength", packet.get("strength"))
        add(
            "canonical_risk",
            "strength_vs_risk_note",
            "Pattern strength measures evidence match quality, not probability of fraud; pattern risk score is a prioritisation score.",
        )

    reasons = packet.get("explanations", {}).get("reasons", []) or []
    if reasons:
        for idx, reason in enumerate(reasons, start=1):
            add("human_readable_reasons", f"reason_{idx}", reason)
    else:
        add(
            "human_readable_reasons",
            "reason_1",
            packet.get("explanations", {}).get("explanation", "") or "No triggered reasons; see baseline explanation in canonical analysis.",
        )
    extra = packet.get("explanations", {}).get("additional_triggered_features", []) or []
    if extra:
        add("human_readable_reasons", "additional_triggered_features", "; ".join(map(str, extra)))

    indications = packet.get("all_indicator_contributions", []) or []
    if indications:
        for ind in indications:
            payload = {
                "feature": ind.get("feature"),
                "label": ind.get("label"),
                "triggered": ind.get("triggered"),
                "trigger": ind.get("trigger"),
                "severity": ind.get("severity"),
                "weight": ind.get("weight"),
                "weight_used": ind.get("weight_used"),
                "raw_weighted_contribution": ind.get("raw_weighted_contribution"),
                "effective_contribution": ind.get("effective_contribution"),
                "contribution": ind.get("contribution"),
                "evidence_family": ind.get("evidence_family"),
                "family_rank": ind.get("family_rank"),
                "pattern_ids": ind.get("pattern_ids", []),
                "related_ids": ind.get("related_ids", []),
                "explanation": ind.get("explanation", ""),
            }
            value = (
                f"triggered={ind.get('triggered')}; effective={ind.get('contribution')}; "
                f"raw={ind.get('raw_weighted_contribution')}; severity={ind.get('severity')}; "
                f"family={ind.get('evidence_family')}; weight={ind.get('weight')}; "
                f"trigger={ind.get('trigger', '')}; explanation={ind.get('explanation', '')}"
            )
            add(
                "risk_contribution_breakdown",
                f"indicator:{ind.get('feature')}",
                value,
                payload,
            )
    else:
        add("risk_contribution_breakdown", "indicators", "No indicator contributions attached to this packet.")

    for tx in packet.get("related_transactions", []) or []:
        payload = {
            "transaction_id": tx.get("transaction_id"),
            "timestamp": tx.get("timestamp"),
            "sender_account": tx.get("sender_account"),
            "receiver_account": tx.get("receiver_account"),
            "amount": tx.get("amount"),
            "risk_score": tx.get("risk_score"),
            "risk_level": tx.get("risk_level"),
            "direction": tx.get("direction"),
            "pattern_role": tx.get("pattern_role"),
            "triggered_features": tx.get("triggered_features", []),
            "pattern_ids": tx.get("pattern_ids", []),
        }
        value = (
            f"{tx.get('timestamp')} | {tx.get('sender_account')} -> {tx.get('receiver_account')} | "
            f"amount={tx.get('amount')} KZT | risk={tx.get('risk_score')}/100 ({tx.get('risk_level')}) | "
            f"direction={tx.get('direction')} | pattern_role={tx.get('pattern_role') or 'n/a'}"
        )
        add("relevant_transaction_evidence", str(tx.get("transaction_id")), value, payload)

    for acct in packet.get("related_accounts", []) or []:
        payload = {
            "account": acct.get("account"),
            "risk_score": acct.get("risk_score"),
            "risk_level": acct.get("risk_level"),
            "primary_role": acct.get("primary_role"),
            "account_roles": acct.get("account_roles", []),
            "incoming_count": acct.get("incoming_count"),
            "outgoing_count": acct.get("outgoing_count"),
            "total_received": acct.get("total_received"),
            "total_sent": acct.get("total_sent"),
        }
        value = (
            f"risk={acct.get('risk_score')}/100 ({acct.get('risk_level')}) | "
            f"primary_role={acct.get('primary_role') or 'n/a'} | "
            f"roles={', '.join(acct.get('account_roles', []) or []) or 'n/a'} | "
            f"incoming={acct.get('incoming_count')} outgoing={acct.get('outgoing_count')}"
        )
        add("related_accounts_and_roles", str(acct.get("account")), value, payload)

    for p in packet.get("related_patterns", []) or []:
        payload = {
            "pattern_id": p.get("pattern_id"),
            "pattern_type": p.get("pattern_type"),
            "pattern_label": p.get("pattern_label"),
            "strength": p.get("strength"),
            "pattern_risk_score": p.get("pattern_risk_score"),
            "accounts": p.get("accounts", []),
            "transaction_ids": p.get("transaction_ids", []),
            "roles": p.get("roles", {}),
            "duration_minutes": p.get("duration_minutes"),
            "consistency": p.get("consistency", {}),
            "overlap": p.get("overlap", {}),
            "explanation": p.get("explanation", ""),
            "limitations": p.get("limitations", ""),
        }
        value = (
            f"type={p.get('pattern_type')} | strength={p.get('strength')} | "
            f"pattern_risk={p.get('pattern_risk_score')} | overlap={','.join((p.get('overlap', {}) or {}).get('pattern_ids', [])) or 'none'} | "
            f"explanation={p.get('explanation', '')} | limitation={p.get('limitations', '')}"
        )
        add("network_patterns", str(p.get("pattern_id")), value, payload)

    for ev in packet.get("chronological_events", []) or []:
        field_name = f"#{ev.get('sequence')} {ev.get('transaction_id')}"
        value = (
            f"{ev.get('timestamp')} | {ev.get('sender_account')} -> {ev.get('receiver_account')} | "
            f"amount={ev.get('amount')} KZT | risk={ev.get('risk_score')}/100 ({ev.get('risk_level')}) | "
            f"role={ev.get('pattern_role') or ev.get('direction') or 'n/a'} | "
            f"minutes_since_previous={ev.get('minutes_since_previous_event') if ev.get('minutes_since_previous_event') is not None else 'n/a'}"
        )
        add("chronological_sequence", field_name, value)

    for idx, alt in enumerate(packet.get("plausible_alternative_explanations", []) or [], start=1):
        add("alternative_legitimate_explanations", f"alternative_{idx}", alt)

    for idx, lim in enumerate(packet.get("evidence_limitations", []) or [], start=1):
        add("analytical_limitations", f"limitation_{idx}", lim)

    add(
        "human_review_disclaimer",
        "uncertainty_note",
        packet.get("uncertainty_note", ""),
    )
    add("human_review_disclaimer", "disclaimer", HUMAN_REVIEW_DISCLAIMER)

    cleaned_note = sanitize_report_text(analyst_note, max_length=2000)
    if cleaned_note:
        add("analyst_note", "session_note", cleaned_note)

    ai = _verified_ai_draft(ai_response)
    if ai is not None:
        add("optional_verified_ai_draft", "label", AI_DRAFT_LABEL)
        add("optional_verified_ai_draft", "summary", ai.get("summary", ""))
        for idx, item in enumerate(ai.get("key_findings", []) or [], start=1):
            if isinstance(item, dict):
                add(
                    "optional_verified_ai_draft",
                    f"key_finding_{idx}",
                    f"{item.get('finding', '')} [evidence: {', '.join(item.get('evidence_refs', []))}]",
                )
        for idx, item in enumerate(ai.get("chronological_findings", []) or [], start=1):
            add("optional_verified_ai_draft", f"chronological_finding_{idx}", item)
        for idx, item in enumerate(ai.get("alternative_explanations", []) or [], start=1):
            add("optional_verified_ai_draft", f"alternative_{idx}", item)
        for idx, item in enumerate(ai.get("recommended_review_actions", []) or [], start=1):
            add("optional_verified_ai_draft", f"review_action_{idx}", item)
        for idx, item in enumerate(ai.get("limitations", []) or [], start=1):
            add("optional_verified_ai_draft", f"limitation_{idx}", item)
        add("optional_verified_ai_draft", "disclaimer", ai.get("disclaimer", AI_DRAFT_LABEL))
    return rows


def report_csv_bytes(
    packet: dict[str, Any],
    *,
    ai_response: dict[str, Any] | None = None,
    analyst_note: str = "",
) -> bytes:
    rows = build_report_rows(packet, ai_response=ai_response, analyst_note=analyst_note)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "field", "value", "details"])
    for row in rows:
        writer.writerow(
            [
                _csv_cell(row["section"]),
                _csv_cell(row["field"]),
                _csv_cell(row["value"]),
                _csv_cell(row["details"]),
            ]
        )
    return buffer.getvalue().encode("utf-8")


class _MinimalPDF:
    """Small dependency-free PDF writer (Helvetica, plain text lines)."""

    def __init__(self, title: str = "TRACE Lite Investigation Report") -> None:
        self.title = title
        self.lines: list[str] = []

    @staticmethod
    def _ascii(text: Any) -> str:
        text = str(text if text is not None else "")
        text = "".join(ch if 32 <= ord(ch) <= 126 else (" " if ch in "\n\t" else "?") for ch in text)
        return text

    def wrap(self, text: Any, width: int = 100) -> list[str]:
        raw = self._ascii(text)
        out: list[str] = []
        for paragraph in raw.split("\n"):
            words = paragraph.split(" ")
            current = ""
            for word in words:
                candidate = word if not current else current + " " + word
                if len(candidate) <= width:
                    current = candidate
                else:
                    if current:
                        out.append(current)
                    while len(word) > width:
                        out.append(word[:width])
                        word = word[width:]
                    current = word
            out.append(current)
        return out

    def line(self, text: Any = "", width: int = 100) -> None:
        self.lines.extend(self.wrap(text, width=width))

    def heading(self, text: Any) -> None:
        self.line("")
        self.line("=== " + self._ascii(text) + " ===")
        self.line("-" * min(100, max(10, len(self._ascii(text)) + 8)))

    def build(self) -> bytes:
        # A4 595x842, margins 40, ~61 lines/page at 12pt leading.
        lines_per_page = 58
        pages: list[list[str]] = []
        if not self.lines:
            self.lines = ["TRACE Lite Investigation Report"]
        for i in range(0, len(self.lines), lines_per_page):
            pages.append(self.lines[i : i + lines_per_page])

        objects: list[bytes] = []

        def add_obj(data: bytes) -> int:
            objects.append(data)
            return len(objects)

        # Reserve 1 catalog, 2 pages tree, 3 font.
        add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
        add_obj(b"")  # pages placeholder
        add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        page_ids: list[int] = []
        for page_lines in pages:
            stream_lines = ["BT", "/F1 9.5 Tf", "40 802 Td", "12.5 TL"]
            for ln in page_lines:
                esc = self._ascii(ln).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                stream_lines.append(f"({esc}) Tj T*")
            stream_lines.append("ET")
            stream = "\n".join(stream_lines).encode("ascii")
            content_id = add_obj(
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"\nendstream"
            )
            page_id = add_obj(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
                ).encode("ascii")
            )
            page_ids.append(page_id)
        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = [0]
        for idx, obj in enumerate(objects, start=1):
            offsets.append(len(out))
            out.extend(f"{idx} 0 obj\n".encode("ascii"))
            out.extend(obj)
            out.extend(b"\nendobj\n")
        xref_pos = len(out)
        out.extend(f"xref\n0 {len(objects)+1}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        out.extend(
            (
                f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
                f"startxref\n{xref_pos}\n%%EOF\n"
            ).encode("ascii")
        )
        return bytes(out)


def report_pdf_bytes(
    packet: dict[str, Any],
    *,
    ai_response: dict[str, Any] | None = None,
    analyst_note: str = "",
) -> bytes:
    rows = build_report_rows(packet, ai_response=ai_response, analyst_note=analyst_note)
    pdf = _MinimalPDF()
    pdf.line("TRACE Lite — Milestone 2B")
    pdf.line("Investigation Report (analyst decision support only)")
    pdf.line(f"Generated UTC: {_now_iso()}")
    current_section = None
    for row in rows:
        section = row["section"]
        if section != current_section:
            pdf.heading(section.replace("_", " ").title())
            current_section = section
        pdf.line(f"{row['field']}: {row['value']}")
    pdf.line("")
    pdf.line("End of report. Verify all evidence against authorized source records before action.")
    return pdf.build()


def report_markdown_text(
    packet: dict[str, Any],
    *,
    ai_response: dict[str, Any] | None = None,
    analyst_note: str = "",
) -> str:
    rows = build_report_rows(packet, ai_response=ai_response, analyst_note=analyst_note)
    lines: list[str] = []
    current_section = None
    for row in rows:
        if row["section"] != current_section:
            current_section = row["section"]
            lines.append("")
            lines.append(f"## {current_section.replace('_', ' ').title()}")
        lines.append(f"- **{row['field']}**: {row['value']}")
    return "# TRACE Lite Investigation Report\n" + "\n".join(lines) + "\n"
