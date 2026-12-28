"""TRACE Lite — Streamlit analyst dashboard.

All pages and the export layer consume the exact same canonical AnalysisResult
produced by services.analysis_service.run_pipeline. The pipeline is cached by
uploaded file bytes + configuration so minor UI interactions do not recompute
it.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

import streamlit as st

from components import accounts as accounts_page
from components import exports as exports_page
from components import investigation as investigation_page
from components import network as network_page
from components import overview as overview_page
from components import review as review_page
from components import transactions as transactions_page
from components.theme import esc, format_int, inject_global_css
from core.config import DEFAULT_CONFIG, AnalysisConfig
from core.constants import APP_NAME, DISCLAIMER, REQUIRED_COLUMNS, TAGLINE
from core.exceptions import TraceLiteError
from services.analysis_service import AnalysisResult, run_pipeline
from services.export_service import (
    results_csv_bytes,
    validate_canonical_against_file,
)
from services.investigation_service import dataset_fingerprint
from services.publication_policy import (
    is_default_config as policy_is_default_config,
    is_verified_organizer_bytes,
)

ROOT = Path(__file__).resolve().parent
SAMPLE_PATH = ROOT / "data" / "sample_transactions.csv"
ORGANIZER_PATH = ROOT / "transactions.csv"
ROOT_RESULTS = ROOT / "results.csv"

st.set_page_config(
    page_title="TRACE Lite — Fraud Investigation Assistant",
    page_icon="🔎",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_global_css()


@st.cache_data(show_spinner=False, max_entries=8)
def _cached_analyze(
    source_bytes: bytes, source_label: str, config_dict: dict
) -> tuple[AnalysisResult, float]:
    config = AnalysisConfig(**config_dict)
    started = time.perf_counter()
    result = run_pipeline(source_bytes, config)
    elapsed = time.perf_counter() - started
    result.source_name = source_label
    return result, elapsed


def _render_brand() -> None:
    st.markdown(
        f"""
<div class="trace-brand">
  <div class="trace-brand-name">TRACE <span>Lite</span></div>
  <div class="trace-tagline">{esc(TAGLINE)}</div>
  <div class="trace-tagline" style="margin-top:0.25rem;">Explainable financial transaction investigation assistant</div>
</div>
""",
        unsafe_allow_html=True,
    )


def _render_error(exc: Exception) -> None:
    st.markdown(
        '<div class="trace-page-title">Dataset could not be analysed</div>',
        unsafe_allow_html=True,
    )
    if isinstance(exc, TraceLiteError):
        st.error(str(exc))
        details = getattr(exc, "details", None) or {}
        quality = details.get("quality")
        if quality:
            st.write(
                f"Accepted rows: {quality.get('accepted_rows', 0)} · "
                f"Rejected rows: {quality.get('rejected_rows', 0)}"
            )
            reasons = quality.get("rejection_reason_counts", {})
            if reasons:
                st.write("Rejection reasons:")
                st.json(reasons)
    else:
        st.error(f"Unexpected analysis error ({type(exc).__name__}): {exc}")
    st.info(
        "Upload a valid CSV with the documented schema: "
        + ", ".join(REQUIRED_COLUMNS)
        + ". The original upload is never modified."
    )


# ----------------------------------------------------------------------
# Sidebar: branding, upload, settings
# ----------------------------------------------------------------------
with st.sidebar:
    _render_brand()
    uploaded = st.file_uploader(
        "Upload transaction CSV",
        type=["csv"],
        key="csv_uploader",
        help=(
            "Required columns: "
            + ", ".join(REQUIRED_COLUMNS)
            + ". Max 10 MB. Uploaded content is parsed as CSV and never executed."
        ),
    )
    with st.expander("Analysis settings", expanded=False):
        night_start = st.slider(
            "Nighttime start hour", 0, 23, DEFAULT_CONFIG.night_start_hour, key="cfg_night_start"
        )
        night_end = st.slider(
            "Nighttime end hour", 1, 23, DEFAULT_CONFIG.night_end_hour, key="cfg_night_end"
        )
        rapid_window = st.slider(
            "Rapid outgoing window (minutes)",
            15,
            240,
            DEFAULT_CONFIG.rapid_window_minutes,
            step=15,
            key="cfg_rapid_window",
        )
        fwd_window = st.slider(
            "Fast-forward window (hours)",
            1,
            48,
            int(DEFAULT_CONFIG.fast_forward_window_hours),
            key="cfg_fwd_window",
        )
        layering_diff = st.slider(
            "Layering max relative difference",
            0.05,
            0.25,
            float(DEFAULT_CONFIG.layering_max_relative_diff),
            step=0.01,
            format="%.2f",
            key="cfg_layering_diff",
        )
        amount_threshold = st.slider(
            "Amount deviation threshold (× median)",
            1.5,
            10.0,
            float(DEFAULT_CONFIG.amount_deviation_min_ratio),
            step=0.5,
            key="cfg_amount_threshold",
        )
        st.caption(
            "Changing settings deterministically re-runs the same canonical pipeline; "
            "re-export results.csv from the Export page to keep the root file current."
        )
    config = dataclasses.replace(
        DEFAULT_CONFIG,
        night_start_hour=int(night_start),
        night_end_hour=int(night_end),
        rapid_window_minutes=int(rapid_window),
        fast_forward_window_hours=float(fwd_window),
        layering_max_relative_diff=float(layering_diff),
        amount_deviation_min_ratio=float(amount_threshold),
    )

# ----------------------------------------------------------------------
# Resolve data source: uploaded file -> organizer transactions.csv default ->
# bundled synthetic demo sample. The organizer dataset is preferred whenever
# present so opening the app evaluates the canonical organiser data.
# ----------------------------------------------------------------------
source_bytes: bytes | None = None
source_label = ""
source_kind = ""
is_demo = False
if uploaded is not None:
    source_bytes = uploaded.getvalue()
    source_label = uploaded.name
    source_kind = "uploaded"
else:
    if ORGANIZER_PATH.exists():
        source_bytes = ORGANIZER_PATH.read_bytes()
        source_label = ORGANIZER_PATH.name
        source_kind = "organizer"
    elif SAMPLE_PATH.exists():
        source_bytes = SAMPLE_PATH.read_bytes()
        source_label = "sample_transactions.csv"
        source_kind = "sample"
        is_demo = True

is_default_config = policy_is_default_config(config)
is_organizer_default = bool(
    source_kind == "organizer"
    and ORGANIZER_PATH.exists()
    and is_verified_organizer_bytes(source_bytes or b"")
)
can_publish_root = bool(
    source_bytes is not None
    and is_verified_organizer_bytes(source_bytes)
    and is_default_config
)

if source_bytes is None:
    st.markdown(
        '<div class="trace-page-title">TRACE Lite — upload a transaction dataset</div>',
        unsafe_allow_html=True,
    )
    st.info(
        "Upload a CSV file in the sidebar to begin. Required columns: "
        + ", ".join(REQUIRED_COLUMNS)
        + "."
    )
    st.markdown(f'<div class="trace-disclaimer">{esc(DISCLAIMER)}</div>', unsafe_allow_html=True)
    st.stop()

# ----------------------------------------------------------------------
# Canonical analysis (cached by source bytes + config)
# ----------------------------------------------------------------------
try:
    result, elapsed = _cached_analyze(source_bytes, source_label, config.to_dict())
except TraceLiteError as exc:
    with st.sidebar:
        st.markdown(
            f'<div class="sidebar-status"><b>Status:</b> analysis failed — '
            f'see error message.</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div style="font-size:0.74rem;color:#64748b;line-height:1.4;">{esc(DISCLAIMER)}</div>',
            unsafe_allow_html=True,
        )
    _render_error(exc)
    st.stop()
except Exception as exc:
    with st.sidebar:
        st.markdown(
            '<div class="sidebar-status"><b>Status:</b> unexpected analysis error.</div>',
            unsafe_allow_html=True,
        )
    _render_error(exc)
    st.stop()

tx = result.transactions
accounts = result.accounts
quality = result.ingestion_quality or {}
high_tx = int((tx["risk_level"] == "High").sum())
high_accounts = int((accounts["risk_level"] == "High").sum())

# Dataset-switch isolation: clear selection/copilot session state when the
# canonical dataset fingerprint changes. Per-dataset review queues are stored
# under fingerprint-scoped keys and remain isolated (never shared/leaked).
active_fingerprint = dataset_fingerprint(result)
_previous_fingerprint = st.session_state.get("active_dataset_fingerprint")
if _previous_fingerprint != active_fingerprint:
    _reset_prefixes = (
        "copilot_", "tx_", "account_", "network_", "review_ui_",
        "review_queue_select", "export_message", "sidebar_export_message",
        "report_", "investigation_",
    )
    for _key in list(st.session_state.keys()):
        if str(_key).startswith(_reset_prefixes):
            try:
                del st.session_state[_key]
            except Exception:
                pass
    st.session_state["active_dataset_fingerprint"] = active_fingerprint

# ----------------------------------------------------------------------
# Sidebar: status, quality, navigation, export
# ----------------------------------------------------------------------
with st.sidebar:
    if source_kind == "sample":
        demo_pill = '<span class="trace-status-pill warn">Bundled synthetic demo</span>'
    elif source_kind == "organizer":
        demo_pill = '<span class="trace-status-pill ok">Organizer dataset (default)</span>'
    else:
        demo_pill = '<span class="trace-status-pill ok">Uploaded dataset</span>'
    st.markdown(
        f"""
<div class="sidebar-status">
  <div style="margin-bottom:0.3rem;">{demo_pill}</div>
  <b>{esc(result.source_name)}</b><br>
  Accepted: <b>{format_int(quality.get('accepted_rows', len(tx)))}</b> ·
  Rejected: <b>{format_int(quality.get('rejected_rows', 0))}</b><br>
  Accounts: <b>{format_int(len(accounts))}</b> ·
  High-risk tx: <b>{format_int(high_tx)}</b><br>
  High-risk accounts: <b>{format_int(high_accounts)}</b> ·
  Chains: <b>{format_int(len(result.chains))}</b><br>
  Patterns: <b>{format_int(len(result.patterns))}</b> ·
  Communities: <b>{format_int(len(result.communities))}</b><br>
  Fingerprint: <code>{esc(active_fingerprint[:12])}…</code> · Analysis time: <b>{elapsed:.2f}s</b>
</div>
""",
        unsafe_allow_html=True,
    )

    with st.expander("Data quality & validation", expanded=False):
        st.write(
            f"**Accepted:** {quality.get('accepted_rows', len(tx))} rows  \n"
            f"**Rejected:** {quality.get('rejected_rows', 0)} rows  \n"
            f"**Total uploaded:** {quality.get('total_rows', len(tx))} rows"
        )
        if quality.get("rejection_reason_counts"):
            st.write("**Rejection reasons:**")
            st.json(quality["rejection_reason_counts"])
        if quality.get("warning_counts"):
            st.write("**Warnings:**")
            st.json(quality["warning_counts"])
        if quality.get("unexpected_channels"):
            st.write("**Unexpected channels:**")
            st.json(quality["unexpected_channels"])
        st.caption(quality.get("timezone_handling", ""))
        if len(result.rejected):
            st.write("**Rejected rows (first 25):**")
            cols = [
                c
                for c in [
                    "transaction_id",
                    "sender_account",
                    "receiver_account",
                    "amount",
                    "timestamp",
                    "channel",
                    "rejection_reasons",
                ]
                if c in result.rejected.columns
            ]
            st.dataframe(result.rejected[cols].head(25), hide_index=True, width="stretch")

    st.markdown("**Navigation**")
    NAV_OPTIONS = [
        "Overview",
        "Transaction Analysis",
        "Account Investigation",
        "Network Analysis",
        "Investigation Copilot",
        "Review Queue",
        "Export",
    ]
    if st.session_state.get("nav_page") not in NAV_OPTIONS:
        st.session_state["nav_page"] = "Overview"
    page = st.radio(
        "Navigation",
        options=NAV_OPTIONS,
        key="nav_page",
        label_visibility="collapsed",
    )
    st.caption(
        "Workflow: Detect → Explain → Investigate → Trace → Review → Report. "
        "Human analysts make final decisions; low risk does not prove legitimacy "
        "and high risk does not prove criminal behavior."
    )

    st.markdown("**Export**")
    root_report = validate_canonical_against_file(tx, ROOT_RESULTS)
    if root_report.get("valid"):
        st.caption("Root results.csv matches the current canonical analysis.")
    elif can_publish_root:
        st.caption(
            "Root results.csv does not match the organizer default analysis. "
            "Open the Export page to confirm and republish it."
        )
    else:
        st.caption(
            "Root results.csv is protected for non-default datasets/settings. "
            "Use Download results.csv for this analysis."
        )
    st.download_button(
        "Download results.csv",
        data=results_csv_bytes(tx),
        file_name="results.csv",
        mime="text/csv",
        key="sidebar_download_results",
        width="stretch",
    )
    st.markdown(
        f'<div style="font-size:0.74rem;color:#64748b;line-height:1.45;margin-top:0.7rem;'
        f'border-top:1px solid #e2e8f0;padding-top:0.6rem;">{esc(DISCLAIMER)}</div>',
        unsafe_allow_html=True,
    )

# ----------------------------------------------------------------------
# Main page routing — every page uses the same canonical result
# ----------------------------------------------------------------------
if page == "Overview":
    overview_page.render_overview(result)
elif page == "Transaction Analysis":
    transactions_page.render_transactions(result)
elif page == "Account Investigation":
    accounts_page.render_accounts(result)
elif page == "Network Analysis":
    network_page.render_network(result)
elif page == "Investigation Copilot":
    investigation_page.render_investigation(result)
elif page == "Review Queue":
    review_page.render_review_queue(result)
elif page == "Export":
    exports_page.render_exports(
        result,
        can_publish_root=can_publish_root,
        source_bytes=source_bytes,
    )
