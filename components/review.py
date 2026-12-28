"""Human review queue page component (Milestone 2B Stage 5)."""

from __future__ import annotations

import hashlib

import pandas as pd
import streamlit as st

from components.theme import esc, metric_card, metric_grid, render_disclaimer, section_title
from services.investigation_service import (
    EvidenceNotFoundError,
    dataset_fingerprint,
    get_entity_evidence,
)
from services.report_service import (
    report_csv_bytes,
    report_filename,
    report_pdf_bytes,
)
from services.review_queue import (
    REVIEW_STATUSES,
    queue_for_result,
    save_queue,
)


def _tag(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _open_item(result, entity_type: str, entity_id: str) -> None:
    etype = str(entity_type).lower()
    eid = str(entity_id)
    if etype == "transaction":
        st.session_state["nav_page"] = "Transaction Analysis"
        st.session_state["tx_search"] = eid
        st.session_state["tx_min_score"] = 0
        st.session_state["tx_account"] = "All accounts"
        st.session_state["tx_levels"] = ["High", "Medium", "Low"]
        try:
            st.session_state["tx_channels"] = sorted(
                result.transactions["channel"].astype(str).unique().tolist()
            )
        except Exception:
            pass
        st.session_state["tx_detail_select"] = eid
    elif etype == "account":
        st.session_state["nav_page"] = "Account Investigation"
        st.session_state["account_search"] = ""
        st.session_state["account_detail_select"] = eid
    elif etype == "pattern":
        st.session_state["nav_page"] = "Network Analysis"
        st.session_state["network_pattern_select"] = eid
    elif etype == "chain":
        st.session_state["nav_page"] = "Network Analysis"
        st.session_state["network_chain_select"] = eid
    elif etype == "community":
        st.session_state["nav_page"] = "Network Analysis"
        st.session_state["network_community_select"] = eid


def render_review_queue(result) -> None:
    st.markdown(
        '<div class="trace-page-title">Review Queue</div>'
        '<div class="trace-page-subtitle">Session-scoped analyst review workflow. '
        'Statuses describe review progress only and never imply guilt, fraud confirmation '
        'or change canonical risk scores.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    fingerprint = dataset_fingerprint(result)
    queue = queue_for_result(st.session_state, result)
    items = queue.list_items()

    st.markdown(
        f'<div class="trace-note"><b>Dataset:</b> {esc(result.source_name)} · '
        f'<b>fingerprint:</b> <code>{esc(fingerprint[:16])}…</code> · '
        f'Queue items are isolated per dataset fingerprint and stored only in this browser session '
        f'(no server database). Switching datasets hides other queues without deleting them.</div>',
        unsafe_allow_html=True,
    )

    counts = {status: 0 for status in REVIEW_STATUSES}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    metric_grid(
        [
            metric_card("Queued items", str(len(items)), "unique entity/type entries"),
            metric_card("To review", str(counts.get("To review", 0)), "awaiting analyst"),
            metric_card("Under review", str(counts.get("Under review", 0)), "in progress"),
            metric_card("Review completed", str(counts.get("Review completed", 0)), "workflow status only"),
        ]
    )

    if not items:
        st.info(
            "No items in the review queue for this dataset. Use **Mark for review** on a "
            "transaction, account, pattern or in the Investigation Copilot to add one."
        )
        st.caption(
            "Review statuses never modify canonical risk scores, detected patterns or results.csv."
        )
        return

    table = pd.DataFrame(
        [
            {
                "Entity type": item["entity_type"],
                "Entity ID": item["entity_id"],
                "Risk score": item["risk_score"],
                "Risk level": item["risk_level"] or "",
                "Status": item["status"],
                "Added (UTC)": item["added_at"],
                "Analyst note": item["analyst_note"],
                "Evidence references": "; ".join(item["evidence_refs"]),
            }
            for item in items
        ]
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        height=min(360, max(130, 38 + 32 * len(table))),
    )

    keys = [item["key"] for item in items]
    label_by_key = {
        item["key"]: f"{item['entity_type'].title()} {item['entity_id']} · "
        f"{item['risk_level'] or 'n/a'} ({item['risk_score'] if item['risk_score'] is not None else 'n/a'}) · {item['status']}"
        for item in items
    }
    if st.session_state.get("review_queue_select") not in keys:
        st.session_state.pop("review_queue_select", None)
    selected_key = st.selectbox(
        "Select review item",
        options=keys,
        format_func=lambda k: label_by_key.get(k, k),
        key="review_queue_select",
    )
    item = next((i for i in items if i["key"] == selected_key), None)
    if item is None:
        return
    tag = _tag(f"{fingerprint}::{selected_key}")
    etype = item["entity_type"]
    eid = item["entity_id"]

    section_title("Manage review item")
    c1, c2, c3 = st.columns([1.0, 0.9, 1.4])
    with c1:
        status_index = (
            REVIEW_STATUSES.index(item["status"])
            if item["status"] in REVIEW_STATUSES
            else 0
        )
        new_status = st.selectbox(
            "Review status",
            options=REVIEW_STATUSES,
            index=status_index,
            key=f"review_ui_status::{tag}",
        )
        if st.button("Update status", key=f"review_ui_update_status::{tag}", width="stretch"):
            queue.update_status(etype, eid, new_status)
            save_queue(st.session_state, queue)
            st.session_state["review_ui_message"] = (
                f"Status updated to '{new_status}'. Canonical scores were not modified."
            )
            st.rerun()
    with c2:
        st.write(f"**Entity:** {etype} `{eid}`")
        st.write(f"**Canonical risk:** {item['risk_score']} / {item['risk_level'] or 'n/a'}")
        st.caption("Risk score/level are read-only canonical values.")
        if st.button("Remove from queue", key=f"review_ui_remove::{tag}", width="stretch"):
            queue.remove(etype, eid)
            save_queue(st.session_state, queue)
            st.session_state["review_ui_message"] = f"Removed {etype} {eid} from review queue."
            st.rerun()
    with c3:
        note_value = st.text_area(
            "Analyst note (session-only)",
            value=item["analyst_note"],
            key=f"review_ui_note::{tag}",
            max_chars=2000,
            height=90,
        )
        if st.button("Save note", key=f"review_ui_save_note::{tag}", width="stretch"):
            queue.update_note(etype, eid, note_value)
            save_queue(st.session_state, queue)
            st.session_state["review_ui_message"] = (
                "Analyst note saved in this session queue. Safe rendering/export applied."
            )
            st.rerun()

    if st.session_state.get("review_ui_message"):
        st.success(st.session_state["review_ui_message"])
        st.session_state.pop("review_ui_message", None)

    nav_cols = st.columns([1.0, 1.0, 1.0, 1.0])
    with nav_cols[0]:
        if st.button("Open source page →", key=f"review_ui_open::{tag}", width="stretch"):
            _open_item(result, etype, eid)
            st.rerun()
    with nav_cols[1]:
        if st.button("Open in Copilot →", key=f"review_ui_copilot::{tag}", width="stretch"):
            st.session_state["nav_page"] = "Investigation Copilot"
            st.session_state["copilot_request_type"] = etype
            st.session_state["copilot_request_id"] = eid
            st.rerun()
    try:
        packet = get_entity_evidence(result, etype, eid)
    except EvidenceNotFoundError as exc:
        st.error(str(exc))
        packet = None
    if packet is not None:
        with nav_cols[2]:
            st.download_button(
                "Report CSV",
                data=report_csv_bytes(packet, analyst_note=item["analyst_note"]),
                file_name=report_filename(etype, eid, "csv"),
                mime="text/csv",
                key=f"review_ui_report_csv::{tag}",
                width="stretch",
            )
        with nav_cols[3]:
            st.download_button(
                "Report PDF",
                data=report_pdf_bytes(packet, analyst_note=item["analyst_note"]),
                file_name=report_filename(etype, eid, "pdf"),
                mime="application/pdf",
                key=f"review_ui_report_pdf::{tag}",
                width="stretch",
            )

    section_title("Queue exports")
    exp_cols = st.columns([1.0, 1.0, 1.0])
    with exp_cols[0]:
        st.download_button(
            "Download review queue (CSV)",
            data=queue.export_csv_bytes(),
            file_name=f"TRACE_Lite_review_queue_{fingerprint[:8]}.csv",
            mime="text/csv",
            key=f"review_ui_export_csv::{tag}",
            width="stretch",
        )
    with exp_cols[1]:
        st.download_button(
            "Download review queue (JSON)",
            data=queue.to_json().encode("utf-8"),
            file_name=f"TRACE_Lite_review_queue_{fingerprint[:8]}.json",
            mime="application/json",
            key=f"review_ui_export_json::{tag}",
            width="stretch",
        )
    with exp_cols[2]:
        st.caption(
            "Review queue exports are optional analyst workflow artifacts; "
            "they are separate from the mandatory competition results.csv."
        )
    st.caption(
        "Review statuses ('To review', 'Under review', 'Review completed') describe human "
        "workflow progress only and do not indicate guilt or confirmed fraud."
    )
