"""Investigation Copilot page component (Milestone 2B Stage 3/4/5).

Canonical evidence is always rendered directly from the investigation evidence
service; optional AI drafts are clearly labelled and never rendered as HTML.
No external provider call happens automatically on navigation.
"""

from __future__ import annotations

import hashlib
import html
from typing import Any

import pandas as pd
import streamlit as st

from components.theme import esc, format_kzt, render_disclaimer, risk_badge, section_title
from components.timeline import render_evidence_timeline
from core.constants import PATTERN_TYPE_LABELS
from services.investigation_assistant import (
    AI_LABEL,
    DETERMINISTIC_LABEL,
    answer_followup,
    generate_investigation_brief,
    provider_status,
    response_to_markdown,
)
from services.investigation_service import (
    EvidenceNotFoundError,
    dataset_fingerprint,
    get_entity_evidence,
    top_contributing_indicators,
)
from services.llm_client import LLMConfig, LLMClient
from services.report_service import (
    report_csv_bytes,
    report_filename,
    report_pdf_bytes,
)
from services.review_queue import (
    is_in_review_queue,
    mark_for_review_in_state,
)


def _case_tag(case_key: str) -> str:
    return hashlib.sha1(case_key.encode("utf-8")).hexdigest()[:12]


def _safe_text(text: Any, max_len: int = 5000) -> str:
    value = str(text if text is not None else "")[:max_len]
    return html.escape(value, quote=False)


def _get_secrets() -> dict[str, Any]:
    try:
        return dict(st.secrets)
    except Exception:
        return {}


def _navigate_to_ref(result, ref: str) -> None:
    text = str(ref or "").strip()
    parts = text.split(maxsplit=1)
    if len(parts) != 2:
        return
    etype = parts[0].lower()
    eid = parts[1].strip()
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


def _render_structured_response(response: dict[str, Any], prefix: str) -> None:
    mode = response.get("mode", "")
    label = response.get("label", "")
    if response.get("used_external_ai"):
        st.warning(_safe_text(label))
    elif mode.startswith("fallback_after"):
        st.warning(_safe_text(label))
    else:
        st.info(_safe_text(label))
    if response.get("fallback_reason"):
        st.caption(_safe_text(response["fallback_reason"]))
    if response.get("provider_status"):
        ps = response["provider_status"]
        st.caption(
            f"Provider: {esc(ps.get('provider', 'n/a'))} · state: {esc(ps.get('state', 'n/a'))} · "
            f"model: {esc(ps.get('model', 'n/a'))} · external call made: "
            f"{'yes' if response.get('used_external_ai') else 'no'}"
        )
    st.caption(
        f"Canonical authoritative score: {response.get('canonical_risk_score')} "
        f"({response.get('canonical_risk_level')}) — rendered directly from canonical evidence; "
        "the assistant cannot modify analytical scores."
    )
    s = response.get("structured", {}) or {}
    st.markdown("**Summary**")
    st.markdown(_safe_text(s.get("summary", "")))
    st.markdown("**Key findings (with evidence references)**")
    for idx, item in enumerate(s.get("key_findings", []) or [], start=1):
        if isinstance(item, dict):
            refs = ", ".join(str(x) for x in item.get("evidence_refs", []) or [])
            st.markdown(
                f"{idx}. {_safe_text(item.get('finding', ''))}  \n"
                f"   *Evidence refs:* {_safe_text(refs)}"
            )
    if s.get("chronological_findings"):
        st.markdown("**Chronological findings**")
        for item in s["chronological_findings"]:
            st.markdown(f"- {_safe_text(item)}")
    if s.get("alternative_explanations"):
        st.markdown("**Plausible alternative explanations**")
        for item in s["alternative_explanations"]:
            st.markdown(f"- {_safe_text(item)}")
    if s.get("recommended_review_actions"):
        st.markdown("**Recommended human review actions**")
        for item in s["recommended_review_actions"]:
            st.markdown(f"- {_safe_text(item)}")
    if s.get("limitations"):
        st.markdown("**Limitations & uncertainty**")
        for item in s["limitations"]:
            st.markdown(f"- {_safe_text(item)}")
    st.caption(_safe_text(s.get("disclaimer", label)))


def _entity_options(result, entity_type: str) -> list[tuple[str, str]]:
    if entity_type == "Transaction":
        df = result.transactions.sort_values(
            ["risk_score", "transaction_id"], ascending=[False, True], kind="mergesort"
        )
        return [
            (
                str(r["transaction_id"]),
                f"{r['transaction_id']} · {r['risk_level']} ({int(r['risk_score'])}) · {format_kzt(r['amount'])}",
            )
            for _, r in df.head(400).iterrows()
        ]
    if entity_type == "Account":
        df = result.accounts.sort_values(
            ["risk_score", "account"], ascending=[False, True], kind="mergesort"
        )
        return [
            (
                str(r["account"]),
                f"{r['account']} · {r['risk_level']} ({int(r['risk_score'])}) · {r.get('primary_role', '')}",
            )
            for _, r in df.iterrows()
        ]
    if entity_type == "Pattern":
        return [
            (
                str(p["pattern_id"]),
                f"#{p.get('rank', '?')} {p['pattern_id']} · {p.get('pattern_label', p['pattern_type'])} · "
                f"strength {float(p.get('strength', 0.0)):.2f} · risk {p.get('pattern_risk_score', 'n/a')}",
            )
            for p in result.patterns
        ]
    if entity_type == "Chain":
        return [
            (
                str(c["chain_id"]),
                f"{c['chain_id']} · {c.get('pattern_id', '')} · risk {c['chain_risk_score']} · "
                f"{' → '.join(c.get('account_sequence', [])[:4])}",
            )
            for c in result.chains
        ]
    if entity_type == "Community":
        return [
            (
                str(c["community_id"]),
                f"{c['community_id']} · {c.get('member_count', len(c.get('member_accounts', [])))} accounts · "
                f"{c.get('internal_transaction_count', 0)} internal tx",
            )
            for c in getattr(result, "communities", []) or []
        ]
    return []


def render_investigation(result) -> None:
    st.markdown(
        '<div class="trace-page-title">Investigation Copilot</div>'
        '<div class="trace-page-subtitle">Evidence-grounded investigation briefs and '
        'follow-up questions using canonical analytical evidence. External AI is optional '
        'and opt-in; deterministic summaries always work without an API key.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    fingerprint = dataset_fingerprint(result)
    source_sha = getattr(result, "source_sha256", None)
    verified = bool(
        result.source_sha256
        and result.source_sha256
        == "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"
    )
    secrets = _get_secrets()
    config = LLMConfig.from_env(secrets=secrets)
    status = provider_status(config=config)

    # Extract any cross-page navigation request.
    req_type = st.session_state.pop("copilot_request_type", None)
    req_id = st.session_state.pop("copilot_request_id", None)
    type_options = ["Transaction", "Account", "Pattern", "Chain"]
    if getattr(result, "communities", None):
        type_options.append("Community")
    if req_type:
        mapped = {
            "transaction": "Transaction",
            "account": "Account",
            "pattern": "Pattern",
            "chain": "Chain",
            "community": "Community",
        }.get(str(req_type).lower(), req_type)
        if str(mapped) in type_options:
            st.session_state["copilot_entity_type_select"] = str(mapped)
        if req_id:
            st.session_state["copilot_entity_id_select"] = str(req_id)

    st.markdown(
        f'<div class="trace-note"><b>Dataset:</b> {esc(result.source_name)} · '
        f'<b>transactions:</b> {len(result.transactions):,} · '
        f'<b>accounts:</b> {len(result.accounts):,} · '
        f'<b>patterns:</b> {len(result.patterns)} · '
        f'<b>fingerprint:</b> <code>{esc(fingerprint[:16])}…</code> · '
        f'<b>provenance:</b> {"verified organizer synthetic dataset" if verified else "uploaded/provided dataset (external AI locked)"}'
        f'</div>',
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns([1.0, 2.0])
    with c1:
        entity_type = st.selectbox(
            "Entity type",
            options=type_options,
            key="copilot_entity_type_select",
        )
    options = _entity_options(result, entity_type)
    if not options:
        st.info(f"No {entity_type.lower()} entities are available in this dataset.")
        return
    option_ids = [oid for oid, _ in options]
    label_map = dict(options)
    if st.session_state.get("copilot_entity_id_select") not in option_ids:
        st.session_state.pop("copilot_entity_id_select", None)
    with c2:
        entity_id = st.selectbox(
            "Select transaction, account or pattern",
            options=option_ids,
            format_func=lambda x: label_map.get(x, x),
            key="copilot_entity_id_select",
        )
    etype = str(entity_type).lower()
    eid = str(entity_id)
    case_key = f"{fingerprint}::{etype}::{eid}"
    tag = _case_tag(case_key)
    history_key = f"copilot_history::{case_key}"
    brief_key = f"copilot_brief::{case_key}"
    allow_key = f"copilot_allow_external::{tag}"
    consent_key = f"copilot_consent_authorized::{tag}"

    try:
        packet = get_entity_evidence(result, etype, eid)
    except EvidenceNotFoundError as exc:
        st.error(str(exc))
        return

    # Provider + consent panel (opt-in; never auto calls).
    with st.expander("AI provider status, privacy & consent", expanded=not verified or status.get("state") != "configured"):
        st.markdown(
            f"**Provider status:** `{esc(status.get('state'))}` · "
            f"provider: {esc(status.get('provider'))} · model: {esc(status.get('model'))} · "
            f"endpoint: {esc(status.get('endpoint'))}"
        )
        st.caption(
            "API key configured: "
            + ("yes" if status.get("api_key_configured") else "no (deterministic fallback only)")
            + " — keys are never displayed, logged, or written to reports."
        )
        st.write(
            "External AI sends only a minimized evidence packet for the selected entity "
            "(canonical score/level, top indicators, bounded related transactions/accounts/patterns, "
            "limitations and provenance references). It never sends the whole dataset, raw uploads, "
            "credentials or unrelated records. External AI is disabled for unverified uploads."
        )
        if not verified:
            st.info(
                "This dataset is not the verified organizer dataset. External AI remains disabled; "
                "the deterministic evidence summary below is fully available."
            )
        elif not status.get("configured"):
            st.info(
                "No external LLM provider is configured (set LLM_API_KEY / LLM_BASE_URL / LLM_MODEL). "
                "Deterministic evidence summary works fully offline."
            )
        else:
            st.checkbox(
                "Allow external AI provider call for this case (opt-in; a call happens only when you click Generate/Ask)",
                key=allow_key,
                value=False,
            )
            st.checkbox(
                "I confirm this is authorized synthetic data and consent to sending the minimized evidence packet",
                key=consent_key,
                value=False,
            )
    allow_external = bool(
        verified
        and status.get("configured")
        and st.session_state.get(allow_key, False)
        and st.session_state.get(consent_key, False)
    )
    if allow_external:
        active_client = LLMClient(config)
    else:
        active_client = None

    # Queue action + report downloads + brief actions.
    action_cols = st.columns([0.9, 0.9, 0.9, 1.1, 1.2])
    already_queued = is_in_review_queue(st.session_state, result, etype, eid)
    with action_cols[0]:
        if st.button(
            "Marked for review" if already_queued else "Mark for review",
            key=f"copilot_mark_review::{tag}",
            disabled=already_queued,
            width="stretch",
        ):
            item, created = mark_for_review_in_state(st.session_state, result, etype, eid)
            st.session_state["copilot_review_message"] = (
                "Added to Review Queue (status: To review). Canonical scores unchanged."
                if created
                else "Already in Review Queue; no duplicate created."
            )
            st.rerun()
    with action_cols[1]:
        if st.button("Open in Network Analysis →", key=f"copilot_open_network::{tag}", width="stretch"):
            if etype == "pattern":
                st.session_state["nav_page"] = "Network Analysis"
                st.session_state["network_pattern_select"] = eid
                st.rerun()
            elif etype == "chain":
                st.session_state["nav_page"] = "Network Analysis"
                st.session_state["network_chain_select"] = eid
                st.rerun()
            elif etype == "account":
                st.session_state["nav_page"] = "Network Analysis"
                st.session_state["network_account_select"] = eid
                st.rerun()
            else:
                st.info("Choose a pattern/account/chain to open Network Analysis.")
    with action_cols[2]:
        if st.button("Open source page →", key=f"copilot_open_source::{tag}", width="stretch"):
            if etype == "transaction":
                _navigate_to_ref(result, f"Transaction {eid}")
                st.rerun()
            elif etype == "account":
                _navigate_to_ref(result, f"Account {eid}")
                st.rerun()
    with action_cols[3]:
        report_note = st.text_input(
            "Optional analyst note for report",
            key=f"copilot_report_note::{tag}",
            max_chars=500,
        )
    with action_cols[4]:
        brief = st.session_state.get(brief_key)
        if st.button(
            "Regenerate investigation brief" if brief else "Generate investigation brief",
            key=f"copilot_generate_brief::{tag}",
            type="primary",
            width="stretch",
        ):
            brief = generate_investigation_brief(
                packet,
                config=config,
                client=active_client,
                allow_external=allow_external,
                consent_confirmed=bool(st.session_state.get(consent_key, False)),
                secrets=secrets,
            )
            st.session_state[brief_key] = brief

    if st.session_state.get("copilot_review_message"):
        st.success(st.session_state["copilot_review_message"])
        st.session_state.pop("copilot_review_message", None)

    # Canonical evidence panel.
    section_title("Canonical analytical evidence (authoritative)")
    left, right = st.columns([1.0, 1.4])
    with left:
        score = packet.get("risk_score")
        level = packet.get("risk_level")
        badge_html = risk_badge(level, score) if level and score is not None else '<span class="trace-status-pill">no standalone score</span>'
        roles = packet.get("account_roles")
        if packet.get("entity_type") == "account":
            roles_text = ", ".join(packet.get("account_roles", []) or [])
            primary = packet.get("primary_role", "")
        elif packet.get("entity_type") == "pattern" or packet.get("entity_type") == "chain":
            roles_text = "; ".join(
                f"{a}: {'/'.join(r) if isinstance(r, list) else r}"
                for a, r in sorted((packet.get("roles", {}) or {}).items())
            )
            primary = packet.get("pattern_type", "")
        else:
            roles_text = "; ".join(
                f"{r.get('account')}: {'/'.join(r.get('account_roles', []))}"
                for r in (roles or [])[:4]
            )
            primary = ""
        st.markdown(
            f"""
<div class="trace-card">
  <h4>{esc(packet.get('entity_type', '').title())} {esc(packet.get('entity_id', ''))}</h4>
  <div style="margin-bottom:0.4rem;">{badge_html}</div>
  <div class="trace-kv">
    <div><div class="k">Canonical risk score</div><div class="v">{esc(score if score is not None else 'n/a')}</div></div>
    <div><div class="k">Risk level</div><div class="v">{esc(level or 'n/a')}</div></div>
    <div><div class="k">Primary role / type</div><div class="v">{esc(primary or 'n/a')}</div></div>
    <div><div class="k">Strength (pattern context)</div><div class="v">{esc(packet.get('strength') if packet.get('strength') is not None else 'n/a')}</div></div>
  </div>
  <div class="trace-muted"><b>Account roles:</b> {esc(roles_text or 'n/a')}</div>
  <div class="trace-muted" style="margin-top:0.25rem;"><b>Dataset:</b> {esc(packet.get('dataset', {}).get('source_name', ''))} · fingerprint <code>{esc(packet.get('dataset', {}).get('fingerprint', '')[:16])}…</code></div>
</div>
""",
            unsafe_allow_html=True,
        )
        st.markdown("**Deterministic reasons (canonical)**")
        reasons = packet.get("explanations", {}).get("reasons", []) or []
        if reasons:
            for reason in reasons:
                st.write("• " + str(reason))
        else:
            st.write("No reasons attached.")
        extra_feats = packet.get("explanations", {}).get("additional_triggered_features", []) or []
        if extra_feats:
            st.caption("Additional triggered indicators: " + "; ".join(map(str, extra_feats)))
    with right:
        inds = packet.get("all_indicator_contributions", []) or []
        st.markdown("**Indicator contribution breakdown**")
        if inds:
            df = pd.DataFrame(
                [
                    {
                        "Indicator": i.get("label", i.get("feature")),
                        "Feature": i.get("feature"),
                        "Family": i.get("evidence_family"),
                        "Triggered": "Yes" if i.get("triggered") else "No",
                        "Severity": i.get("severity"),
                        "Weight": i.get("weight"),
                        "Raw weighted": i.get("raw_weighted_contribution"),
                        "Effective": i.get("contribution"),
                        "Pattern IDs": ", ".join(i.get("pattern_ids", [])),
                        "Explanation": i.get("explanation", ""),
                    }
                    for i in inds[:20]
                ]
            )
            st.dataframe(
                df,
                hide_index=True,
                width="stretch",
                height=min(390, max(130, 38 + 32 * len(df))),
                column_config={
                    "Severity": st.column_config.NumberColumn("Severity", format="%.2f"),
                    "Raw weighted": st.column_config.NumberColumn("Raw weighted", format="%.2f"),
                    "Effective": st.column_config.NumberColumn("Effective", format="%.2f"),
                    "Explanation": st.column_config.TextColumn("Explanation", width="large"),
                },
            )
        else:
            st.info("No indicator contributions attached to this packet.")

    with st.expander("Chronological evidence timeline", expanded=True):
        render_evidence_timeline(packet)

    with st.expander(f"Related patterns ({len(packet.get('related_patterns', []))}) & overlap/limitations"):
        pats = packet.get("related_patterns", []) or []
        if not pats:
            st.write("No related patterns.")
        for p in pats[:8]:
            ov = ", ".join((p.get("overlap") or {}).get("pattern_ids", [])) or "none"
            st.markdown(
                f"**{esc(p.get('pattern_id'))} · {esc(p.get('pattern_label', p.get('pattern_type')))} · "
                f"strength {float(p.get('strength') or 0.0):.2f} · pattern risk {esc(p.get('pattern_risk_score'))}**"
            )
            st.write(str(p.get("explanation", "")))
            st.caption(
                f"Limitation: {p.get('limitations', '')} · Overlap: {ov}"
            )

    with st.expander("Alternative explanations, limitations & provenance references"):
        st.markdown("**Plausible alternative explanations**")
        for alt in packet.get("plausible_alternative_explanations", [])[:10]:
            st.write("• " + str(alt))
        st.markdown("**Evidence limitations & uncertainty**")
        for lim in packet.get("evidence_limitations", [])[:10]:
            st.write("• " + str(lim))
        st.caption(str(packet.get("uncertainty_note", "")))
        st.markdown("**Provenance references**")
        refs = packet.get("provenance_references", []) or []
        st.write(", ".join(refs[:40]))

    # Navigation to evidence references.
    all_refs = list(packet.get("provenance_references", []) or [])
    if brief and isinstance(brief, dict):
        for item in (brief.get("structured", {}) or {}).get("key_findings", []) or []:
            all_refs.extend(item.get("evidence_refs", []) if isinstance(item, dict) else [])
    all_refs = list(dict.fromkeys(str(r) for r in all_refs if str(r).strip()))
    if all_refs:
        nav_cols = st.columns([3.0, 1.0])
        with nav_cols[0]:
            chosen_ref = st.selectbox(
                "Navigate to evidence reference",
                options=all_refs,
                key=f"copilot_ref_select::{tag}",
            )
        with nav_cols[1]:
            if st.button("Open reference →", key=f"copilot_open_ref::{tag}", width="stretch"):
                _navigate_to_ref(result, chosen_ref)
                st.rerun()

    # Report exports (always available; independent of LLM).
    report_cols = st.columns([1.0, 1.0])
    ai_for_report = brief if isinstance(brief, dict) else None
    note_for_report = str(st.session_state.get(f"copilot_report_note::{tag}", "") or "")
    with report_cols[0]:
        st.download_button(
            "Download investigation report (CSV)",
            data=report_csv_bytes(packet, ai_response=ai_for_report, analyst_note=note_for_report),
            file_name=report_filename(etype, eid, "csv"),
            mime="text/csv",
            key=f"copilot_report_csv::{tag}",
            width="stretch",
        )
    with report_cols[1]:
        st.download_button(
            "Download investigation report (PDF)",
            data=report_pdf_bytes(packet, ai_response=ai_for_report, analyst_note=note_for_report),
            file_name=report_filename(etype, eid, "pdf"),
            mime="application/pdf",
            key=f"copilot_report_pdf::{tag}",
            width="stretch",
        )
    st.caption(
        "Analyst reports are optional session downloads and never modify the official results.csv. "
        "Only verified external-AI drafts (if any) are appended under a clearly labelled optional section."
    )

    # Generate / display brief.
    section_title("Investigation brief")
    brief = st.session_state.get(brief_key)
    if brief:
        _render_structured_response(brief, "brief")
        dl_cols = st.columns([1.0, 1.0, 1.0])
        with dl_cols[0]:
            st.download_button(
                "Download brief (.md)",
                data=response_to_markdown(brief).encode("utf-8"),
                file_name=f"TRACE_Lite_brief_{etype}_{eid}.md",
                mime="text/markdown",
                key=f"copilot_brief_download::{tag}",
                width="stretch",
            )
        with dl_cols[1]:
            if st.button("Clear conversation", key=f"copilot_clear::{tag}", width="stretch"):
                st.session_state.pop(brief_key, None)
                st.session_state.pop(history_key, None)
                st.rerun()
        with dl_cols[2]:
            st.caption("AI output is a draft; canonical evidence block above is authoritative.")
    else:
        st.info(
            "No brief generated for this case yet. Click **Generate investigation brief** to run "
            + (
                "the external AI provider (consent confirmed)."
                if allow_external
                else "the deterministic evidence summary (no external AI call)."
            )
        )
        if st.button("Clear conversation", key=f"copilot_clear_empty::{tag}", width="stretch"):
            st.session_state.pop(history_key, None)
            st.rerun()

    # Suggested questions and follow-up conversation.
    section_title("Grounded follow-up questions")
    history = list(st.session_state.get(history_key, []) or [])
    suggested = list(packet.get("suggested_questions", []) or [])
    if suggested:
        st.caption("Suggested questions (click to ask using canonical evidence):")
        for idx, q in enumerate(suggested[:7]):
            if st.button(q, key=f"copilot_suggested::{tag}::{idx}"):
                response = answer_followup(
                    packet,
                    q,
                    config=config,
                    client=active_client,
                    allow_external=allow_external,
                    consent_confirmed=bool(st.session_state.get(consent_key, False)),
                    history=history,
                    secrets=secrets,
                )
                history.append({"role": "user", "content": q})
                history.append({"role": "assistant", "response": response})
                st.session_state[history_key] = history
                st.rerun()
    with st.form(key=f"copilot_followup_form::{tag}", clear_on_submit=True):
        question = st.text_input(
            "Ask a grounded follow-up question",
            placeholder="e.g. Why was this flagged? What happened chronologically?",
            key=f"copilot_question_input::{tag}",
            max_chars=1000,
        )
        submitted = st.form_submit_button("Ask grounded follow-up")
    if submitted and question.strip():
        response = answer_followup(
            packet,
            question.strip(),
            config=config,
            client=active_client,
            allow_external=allow_external,
            consent_confirmed=bool(st.session_state.get(consent_key, False)),
            history=history,
            secrets=secrets,
        )
        history.append({"role": "user", "content": question.strip()})
        history.append({"role": "assistant", "response": response})
        st.session_state[history_key] = history
        st.rerun()

    if history:
        st.markdown("**Conversation (session-scoped to this dataset fingerprint & case)**")
        for turn_idx, turn in enumerate(history):
            if turn.get("role") == "user":
                st.markdown(f"**Analyst:** {_safe_text(turn.get('content', ''))}")
            else:
                resp = turn.get("response", {}) or {}
                st.markdown(
                    f"**Copilot · {_safe_text(resp.get('label', ''))}** "
                    f"*(mode: {esc(str(resp.get('mode', '')))})*"
                )
                s = resp.get("structured", {}) or {}
                st.markdown(_safe_text(s.get("summary", "")))
                for item in (s.get("key_findings", []) or [])[:4]:
                    if isinstance(item, dict):
                        refs = ", ".join(str(x) for x in item.get("evidence_refs", []) or [])
                        st.write(f"• {item.get('finding', '')} [evidence: {refs}]")
                if resp.get("fallback_reason"):
                    st.caption(str(resp["fallback_reason"]))
                st.caption(str(s.get("disclaimer", "")))
        if st.button("Show/hide suggested provider details", key=f"copilot_provider_toggle::{tag}"):
            st.json(
                {
                    k: v
                    for k, v in status.items()
                    if k not in {"api_key"}
                }
            )
