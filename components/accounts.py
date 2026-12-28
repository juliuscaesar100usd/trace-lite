"""Account Investigation page component (Milestone 2A UI integration)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.theme import (
    esc,
    format_kzt,
    metric_card,
    metric_grid,
    render_disclaimer,
    risk_badge,
    risk_score_bar,
    section_title,
)
from services.analysis_service import AnalysisResult
from services.investigation_service import get_entity_evidence
from services.report_service import report_csv_bytes, report_filename, report_pdf_bytes
from services.review_queue import is_in_review_queue, mark_for_review_in_state


def _open_in_network(account: str) -> None:
    st.session_state["nav_page"] = "Network Analysis"
    st.session_state["network_account_select"] = account


def _open_pattern_in_network(pattern_id: str) -> None:
    st.session_state["nav_page"] = "Network Analysis"
    st.session_state["network_pattern_select"] = pattern_id


def _open_copilot(account: str) -> None:
    st.session_state["nav_page"] = "Investigation Copilot"
    st.session_state["copilot_request_type"] = "account"
    st.session_state["copilot_request_id"] = str(account)


def render_accounts(result: AnalysisResult) -> None:
    accounts = result.accounts
    tx = result.transactions
    pattern_by_id = {str(p["pattern_id"]): p for p in result.patterns}

    st.markdown(
        '<div class="trace-page-title">Account Investigation</div>'
        '<div class="trace-page-subtitle">Investigate account risk, roles, linked '
        'patterns, forwarding evidence, counterparties and every related transaction.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    sorted_accounts = accounts.sort_values(
        ["risk_score", "account"], ascending=[False, True], kind="mergesort"
    )
    all_ids = sorted_accounts["account"].astype(str).tolist()

    search_col, select_col = st.columns([1.0, 1.6])
    with search_col:
        search = st.text_input(
            "Search account ID", placeholder="e.g. ACC0005", key="account_search"
        )
    filtered_ids = [
        a for a in all_ids if not search.strip() or search.strip().lower() in a.lower()
    ]
    with select_col:
        if not filtered_ids:
            st.info("No account matches that search.")
            return
        selected = st.selectbox(
            "Select account (sorted by risk score)",
            options=filtered_ids,
            index=0,
            key="account_detail_select",
        )

    row = sorted_accounts[sorted_accounts["account"].astype(str) == str(selected)].iloc[0]
    reasons = list(row["reasons"])
    is_intermediary = bool(row.get("potential_intermediary", False))
    age = row.get("sender_age_days_min")
    age_text = f"{float(age):.0f} days" if pd.notna(age) else "unknown"
    avg_delay = row.get("avg_forward_delay_minutes")
    delay_text = f"{float(avg_delay):.1f} min" if pd.notna(avg_delay) else "n/a"
    roles = list(row.get("account_roles", []) or [])
    primary_role = str(row.get("primary_role", "") or "")
    acct_pattern_ids = list(row.get("pattern_ids", []) or [])
    acct_patterns = [
        pattern_by_id[str(pid)] for pid in acct_pattern_ids if str(pid) in pattern_by_id
    ]

    pill = (
        '<span class="trace-status-pill warn">Potential intermediary</span>'
        if is_intermediary
        else '<span class="trace-status-pill ok">Not flagged as intermediary</span>'
    )
    role_pills = "".join(
        f'<span class="trace-status-pill {"warn" if role != "exposure" else ""}">{esc(role)}</span>'
        for role in roles
    )
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;margin:0.2rem 0 0.6rem 0;">'
        f'<span style="font-size:1.25rem;font-weight:750;color:#0f172a;">{esc(row["account"])}</span>'
        f'{risk_badge(row["risk_level"], row["risk_score"])}{pill}'
        f'<span class="trace-muted">Primary role: <b>{esc(primary_role)}</b></span>{role_pills}</div>',
        unsafe_allow_html=True,
    )

    metric_grid(
        [
            metric_card("Risk score", f"{int(row['risk_score'])}/100", f"{row['risk_level']} risk"),
            metric_card("Incoming transactions", f"{int(row['incoming_count'])}", "received transfers"),
            metric_card("Outgoing transactions", f"{int(row['outgoing_count'])}", "sent transfers"),
            metric_card("Total received", format_kzt(row["total_received"]), f"median {format_kzt(row['median_incoming_amount']) if pd.notna(row['median_incoming_amount']) else 'n/a'}"),
            metric_card("Total sent", format_kzt(row["total_sent"]), f"median {format_kzt(row['median_outgoing_amount']) if pd.notna(row['median_outgoing_amount']) else 'n/a'}"),
            metric_card("Unique counterparties", f"{int(row['unique_counterparties'])}", f"{int(row['unique_incoming_counterparties'])} in · {int(row['unique_outgoing_counterparties'])} out"),
            metric_card("Forwarded volume", f"{float(row['forwarded_volume_ratio']) * 100:.0f}%", f"fastest delay {row['min_forward_delay_minutes']:.0f} min" if pd.notna(row['min_forward_delay_minutes']) else "no forwarding event"),
            metric_card("Linked patterns", f"{len(acct_patterns)}", f"primary role: {primary_role or 'n/a'}"),
        ]
    )

    left, right = st.columns([0.95, 1.45])
    with left:
        reasons_html = "".join(f"<li>{esc(r)}</li>" for r in reasons)
        extra_ind = list(row.get("additional_triggered_features", []) or [])
        extra_text = (
            f'<div class="trace-muted" style="margin-top:0.25rem;">'
            f'+{len(extra_ind)} more triggered indicator(s): '
            f'{esc(", ".join(extra_ind))} — see breakdown.</div>'
            if extra_ind
            else ""
        )
        st.markdown(
            f"""
<div class="trace-card">
  <h4>Account risk assessment</h4>
  {risk_score_bar(int(row['risk_score']), str(row['risk_level']))}
  <div class="trace-kv" style="margin-top:0.7rem;">
    <div><div class="k">Primary role</div><div class="v">{esc(primary_role)}</div></div>
    <div><div class="k">All roles</div><div class="v">{esc(', '.join(roles))}</div></div>
    <div><div class="k">Pass-through ratio</div><div class="v">{float(row['pass_through_ratio']) * 100:.0f}%</div></div>
    <div><div class="k">Avg forward delay</div><div class="v">{esc(delay_text)}</div></div>
    <div><div class="k">Layering events</div><div class="v">{int(row['layering_event_count'])}</div></div>
    <div><div class="k">Fan-in max (24h)</div><div class="v">{int(row['fan_in_24h_max'])} senders</div></div>
    <div><div class="k">Max outgoing in window</div><div class="v">{int(row['max_outgoing_1h'])}</div></div>
    <div><div class="k">High-deviation outgoing</div><div class="v">{int(row['high_deviation_outgoing_count'])} / {int(row['outgoing_count'])}</div></div>
    <div><div class="k">Sender account age</div><div class="v">{esc(age_text)}</div></div>
    <div><div class="k">Betweenness / PageRank</div><div class="v">{float(row.get('betweenness_centrality', 0.0)):.4f} / {float(row.get('pagerank', 0.0)):.4f}</div></div>
  </div>
  <div class="trace-muted" style="margin-top:0.25rem;">{esc(row.get('role_evidence', ''))}</div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.4rem;">Why this score (1–3 concise evidence reasons)</div>
  <ul class="reason-list">{reasons_html}</ul>
  {extra_text}
</div>
""",
            unsafe_allow_html=True,
        )
        st.button(
            "Open in Network Analysis →",
            on_click=_open_in_network,
            args=(str(row["account"]),),
            key=f"open_network_{row['account']}",
            type="primary",
        )
        if acct_patterns:
            st.button(
                "Open top linked pattern in Network Analysis →",
                on_click=_open_pattern_in_network,
                args=(str(acct_patterns[0]["pattern_id"]),),
                key=f"open_pattern_{row['account']}",
                type="secondary",
                width="stretch",
            )
        st.button(
            "Open in Investigation Copilot →",
            on_click=_open_copilot,
            args=(str(row["account"]),),
            key=f"account_open_copilot_{row['account']}",
            type="primary",
            width="stretch",
        )
        acct_id_str = str(row["account"])
        queued = is_in_review_queue(st.session_state, result, "account", acct_id_str)
        review_cols = st.columns([1.0, 1.0, 1.0])
        with review_cols[0]:
            if st.button(
                "Marked for review" if queued else "Mark for review",
                key=f"account_mark_review_{acct_id_str}",
                disabled=queued,
                width="stretch",
            ):
                _, created = mark_for_review_in_state(
                    st.session_state, result, "account", acct_id_str
                )
                st.session_state["account_review_message"] = (
                    "Added account to Review Queue (To review). Canonical score unchanged."
                    if created
                    else "Already in Review Queue; no duplicate created."
                )
                st.rerun()
        if st.session_state.get("account_review_message"):
            st.success(st.session_state["account_review_message"])
            st.session_state.pop("account_review_message", None)
        try:
            acct_packet = get_entity_evidence(result, "account", acct_id_str)
            with review_cols[1]:
                st.download_button(
                    "Report CSV",
                    data=report_csv_bytes(acct_packet),
                    file_name=report_filename("account", acct_id_str, "csv"),
                    mime="text/csv",
                    key=f"account_report_csv_{acct_id_str}",
                    width="stretch",
                )
            with review_cols[2]:
                st.download_button(
                    "Report PDF",
                    data=report_pdf_bytes(acct_packet),
                    file_name=report_filename("account", acct_id_str, "pdf"),
                    mime="application/pdf",
                    key=f"account_report_pdf_{acct_id_str}",
                    width="stretch",
                )
        except Exception:
            pass

    with right:
        section_title("Indicator breakdown (effective score contributions)")
        inds = list(row["indicators"])
        breakdown = pd.DataFrame(
            [
                {
                    "Indicator": ind.get("label", ind.get("feature")),
                    "Family": ind.get("evidence_family", ""),
                    "Triggered": "Yes" if ind.get("triggered") else "No",
                    "Severity": float(ind.get("severity", 0.0)),
                    "Weight": int(ind.get("weight", 0)),
                    "Raw weighted": float(
                        ind.get("raw_weighted_contribution", ind.get("contribution", 0.0))
                    ),
                    "Effective contribution": float(ind.get("contribution", 0.0)),
                    "Pattern IDs": ", ".join(ind.get("pattern_ids", [])),
                    "Related IDs": ", ".join(ind.get("related_ids", [])[:6]),
                    "Trigger": ind.get("trigger", ""),
                    "Explanation": ind.get("explanation", ""),
                }
                for ind in inds
            ]
        ).sort_values(
            ["Triggered", "Effective contribution"],
            ascending=[False, False],
            kind="mergesort",
        )
        st.dataframe(
            breakdown,
            hide_index=True,
            width="stretch",
            height=min(480, max(160, 38 + 32 * len(breakdown))),
            column_config={
                "Severity": st.column_config.NumberColumn("Severity", format="%.2f"),
                "Raw weighted": st.column_config.NumberColumn("Raw weighted", format="%.2f"),
                "Effective contribution": st.column_config.NumberColumn(
                    "Effective contribution", format="%.2f"
                ),
                "Trigger": st.column_config.TextColumn("Trigger", width="medium"),
                "Explanation": st.column_config.TextColumn("Explanation", width="large"),
            },
        )
        st.caption(
            "Effective contribution applies evidence-family diminishing returns "
            f"(decay = {float(result.config.family_decay):.2f}); the capped sum of "
            f"effective contributions equals the risk score ({int(row['risk_score'])})."
        )

    if acct_patterns:
        with st.expander(f"Linked patterns & limitations ({len(acct_patterns)})"):
            for p in acct_patterns:
                acct_roles = p.get("roles", {}).get(str(row["account"]), [])
                overlap = p.get("overlap", {}).get("pattern_ids", [])
                st.markdown(
                    f"**{p['pattern_id']} · {p['pattern_label']} · strength "
                    f"{float(p['strength']):.2f} · risk {p.get('pattern_risk_score', 'n/a')} · "
                    f"role(s): {', '.join(acct_roles)}**  \n"
                    f"{p.get('explanation', '')}  \n"
                    f"*Limitation:* {p.get('limitations', '')}"
                    + (
                        f"  \n*Overlaps with:* {', '.join(overlap[:8])}"
                        if overlap
                        else ""
                    )
                )
                rel_df = pd.DataFrame(p.get("directed_relations", []))
                if len(rel_df):
                    st.dataframe(rel_df, hide_index=True, width="stretch")

    related = tx[
        (tx["sender_account"].astype(str) == str(row["account"]))
        | (tx["receiver_account"].astype(str) == str(row["account"]))
    ].copy()
    section_title(f"Related transactions ({len(related)})")
    if len(related):
        ordered_tx_ids = (
            related.sort_values(
                ["risk_score", "timestamp"],
                ascending=[False, False],
                kind="mergesort",
            )["transaction_id"].astype(str).tolist()
        )
        rel_nav_cols = st.columns([2.4, 1.0])
        with rel_nav_cols[0]:
            selected_related_tx = st.selectbox(
                "Select related transaction to investigate",
                options=ordered_tx_ids,
                key=f"account_related_tx_select_{row['account']}",
            )
        with rel_nav_cols[1]:
            if st.button(
                "Investigate transaction →",
                key=f"account_open_related_tx_{row['account']}",
                width="stretch",
            ):
                st.session_state["nav_page"] = "Transaction Analysis"
                st.session_state["tx_search"] = str(selected_related_tx)
                st.session_state["tx_min_score"] = 0
                st.session_state["tx_account"] = "All accounts"
                st.session_state["tx_levels"] = ["High", "Medium", "Low"]
                try:
                    st.session_state["tx_channels"] = sorted(
                        result.transactions["channel"].astype(str).unique().tolist()
                    )
                except Exception:
                    pass
                st.session_state["tx_detail_select"] = str(selected_related_tx)
                st.rerun()
    if len(related):
        related["Direction"] = related.apply(
            lambda r: "Outgoing" if str(r["sender_account"]) == str(row["account"]) else "Incoming",
            axis=1,
        )
        related["Counterparty"] = related.apply(
            lambda r: r["receiver_account"]
            if str(r["sender_account"]) == str(row["account"])
            else r["sender_account"],
            axis=1,
        )
        related["Timestamp"] = related["timestamp"].dt.strftime("%Y-%m-%d %H:%M")
        related = related.sort_values(
            ["risk_score", "timestamp"], ascending=[False, False], kind="mergesort"
        )
        display = related[
            [
                "transaction_id",
                "Timestamp",
                "Direction",
                "Counterparty",
                "amount",
                "channel",
                "risk_score",
                "risk_level",
                "pattern_ids",
                "explanation",
            ]
        ].copy()
        display["pattern_ids"] = display["pattern_ids"].map(
            lambda x: ", ".join(list(x)) if isinstance(x, (list, tuple)) else str(x)
        )
        display = display.rename(
            columns={
                "transaction_id": "Transaction ID",
                "amount": "Amount (KZT)",
                "channel": "Channel",
                "risk_score": "Risk score",
                "risk_level": "Risk level",
                "pattern_ids": "Pattern IDs",
                "explanation": "Explanation",
            }
        )
        st.dataframe(
            display,
            hide_index=True,
            width="stretch",
            height=min(380, max(120, 40 + 35 * len(display))),
            column_config={
                "Risk score": st.column_config.ProgressColumn(
                    "Risk score", min_value=0, max_value=100, format="%d"
                ),
                "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
                "Explanation": st.column_config.TextColumn("Explanation", width="large"),
            },
        )
    else:
        st.info("No transactions involve this account.")

    triggered_evidence = {
        ind["feature"]: ind["evidence"] for ind in row["indicators"] if ind.get("triggered")
    }
    with st.expander("Raw account indicator evidence (computed values)"):
        if triggered_evidence:
            st.json(triggered_evidence)
        else:
            st.write("No account indicator was triggered.")
