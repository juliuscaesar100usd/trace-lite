"""Shared visual primitives for the TRACE Lite dashboard."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from core.constants import DISCLAIMER, RISK_BG_COLORS, RISK_COLORS


def esc(value: Any) -> str:
    return html.escape(str(value))


def inject_global_css() -> None:
    st.markdown(
        """
<style>
:root {
  --trace-ink: #0f172a;
  --trace-muted: #64748b;
  --trace-line: #e2e8f0;
  --trace-surface: #ffffff;
  --trace-bg: #f5f7fa;
  --trace-accent: #0f766e;
  --trace-accent-soft: #e6f4f1;
}
.stApp { background: var(--trace-bg); }
.block-container { padding-top: 1.4rem; padding-bottom: 2.5rem; max-width: 1500px; }
section[data-testid="stSidebar"] {
  background: #ffffff;
  border-right: 1px solid var(--trace-line);
}
section[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
.trace-brand { padding: 0.2rem 0 0.8rem 0; border-bottom: 1px solid var(--trace-line); margin-bottom: 0.8rem; }
.trace-brand-name { font-size: 1.55rem; font-weight: 800; letter-spacing: -0.02em; color: #0b3b38; line-height: 1.1; }
.trace-brand-name span { color: var(--trace-accent); }
.trace-tagline { font-size: 0.78rem; color: var(--trace-muted); margin-top: 0.35rem; line-height: 1.35; }
.trace-page-title { font-size: 1.75rem; font-weight: 750; color: var(--trace-ink); letter-spacing: -0.02em; margin: 0.1rem 0 0.15rem 0; }
.trace-page-subtitle { color: var(--trace-muted); font-size: 0.92rem; margin-bottom: 0.9rem; }
.trace-disclaimer {
  background: #fffbeb; border: 1px solid #fde68a; color: #78350f;
  border-radius: 10px; padding: 0.65rem 0.9rem; font-size: 0.84rem; line-height: 1.4; margin: 0.4rem 0 1rem 0;
}
.trace-disclaimer strong { color: #92400e; }
.trace-note {
  background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a;
  border-radius: 10px; padding: 0.6rem 0.85rem; font-size: 0.84rem; margin: 0.4rem 0 0.9rem 0;
}
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0.75rem; margin: 0.5rem 0 1.1rem 0; }
.metric-card {
  background: var(--trace-surface); border: 1px solid var(--trace-line); border-radius: 12px;
  padding: 0.8rem 0.9rem; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  border-top: 3px solid var(--trace-accent);
}
.metric-card.risk-high { border-top-color: #c62828; }
.metric-card.risk-medium { border-top-color: #d97706; }
.metric-card.risk-low { border-top-color: #1b8a5a; }
.metric-label { font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--trace-muted); font-weight: 650; }
.metric-value { font-size: 1.55rem; font-weight: 750; color: var(--trace-ink); margin-top: 0.25rem; line-height: 1.15; }
.metric-caption { font-size: 0.74rem; color: var(--trace-muted); margin-top: 0.25rem; }
.risk-badge {
  display: inline-block; padding: 0.2rem 0.55rem; border-radius: 999px; font-size: 0.76rem;
  font-weight: 700; letter-spacing: 0.01em; border: 1px solid transparent;
}
.risk-badge.risk-high { background: #fde8e8; color: #b91c1c; border-color: #fecaca; }
.risk-badge.risk-medium { background: #fef3c7; color: #b45309; border-color: #fde68a; }
.risk-badge.risk-low { background: #dcfce7; color: #15803d; border-color: #bbf7d0; }
.risk-bar-wrap { width: 100%; height: 10px; background: #e2e8f0; border-radius: 999px; overflow: hidden; margin: 0.35rem 0 0.1rem 0; }
.risk-bar-fill { height: 100%; border-radius: 999px; }
.risk-bar-caption { font-size: 0.76rem; color: var(--trace-muted); }
.trace-card {
  background: var(--trace-surface); border: 1px solid var(--trace-line); border-radius: 12px;
  padding: 0.9rem 1rem; margin-bottom: 0.8rem; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.trace-card h4 { margin: 0 0 0.4rem 0; font-size: 0.95rem; color: var(--trace-ink); }
.trace-muted { color: var(--trace-muted); font-size: 0.82rem; }
.trace-seq { font-size: 0.86rem; font-weight: 600; color: #0f172a; word-break: break-word; }
.trace-kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0.5rem 0.8rem; margin: 0.3rem 0; }
.trace-kv .k { font-size: 0.72rem; color: var(--trace-muted); text-transform: uppercase; letter-spacing: 0.03em; }
.trace-kv .v { font-size: 0.93rem; color: var(--trace-ink); font-weight: 600; }
.reason-list { margin: 0.2rem 0 0.2rem 1.1rem; padding: 0; }
.reason-list li { margin-bottom: 0.35rem; color: #1e293b; font-size: 0.9rem; line-height: 1.45; }
.section-title { font-size: 1.12rem; font-weight: 700; color: var(--trace-ink); margin: 1.15rem 0 0.45rem 0; }
.trace-status-pill { display: inline-block; border-radius: 999px; padding: 0.14rem 0.5rem; font-size: 0.72rem; font-weight: 650; }
.trace-status-pill.ok { background: #dcfce7; color: #166534; }
.trace-status-pill.warn { background: #fef3c7; color: #92400e; }
.trace-status-pill.bad { background: #fee2e2; color: #991b1b; }
.sidebar-status { background: #f8fafc; border: 1px solid var(--trace-line); border-radius: 10px; padding: 0.6rem 0.7rem; font-size: 0.8rem; color: #334155; margin: 0.35rem 0 0.6rem 0; }
.sidebar-status b { color: #0f172a; }
.stButton > button, .stDownloadButton > button { border-radius: 8px; font-weight: 600; }
.stTabs [data-baseweb="tab-list"] { gap: 0.25rem; }
div[data-testid="stMetric"] { background: #fff; border: 1px solid var(--trace-line); border-radius: 10px; padding: 0.5rem 0.7rem; }
</style>
""",
        unsafe_allow_html=True,
    )


def render_disclaimer() -> None:
    st.markdown(
        f'<div class="trace-disclaimer"><strong>Analyst review required.</strong> {esc(DISCLAIMER)}</div>',
        unsafe_allow_html=True,
    )


def risk_badge(level: str, score: Any | None = None) -> str:
    lvl = str(level or "Unknown")
    cls = lvl.lower() if lvl in RISK_COLORS else "low"
    text = f"{esc(lvl)}" if score is None else f"{esc(lvl)} · {int(round(float(score)))}/100"
    return f'<span class="risk-badge risk-{cls}">{text}</span>'


def risk_score_bar(score: int, level: str) -> str:
    color = RISK_COLORS.get(str(level), "#64748b")
    pct = max(0, min(100, int(score)))
    return (
        f'<div class="risk-bar-wrap"><div class="risk-bar-fill" '
        f'style="width:{pct}%; background:{color};"></div></div>'
        f'<div class="risk-bar-caption">Risk score {pct}/100 · {esc(level)} '
        f'(Low 0–39, Medium 40–69, High 70–100)</div>'
    )


def metric_card(label: str, value: str, caption: str = "", tone: str = "") -> str:
    tone_cls = f" risk-{tone}" if tone in {"high", "medium", "low"} else ""
    cap = f'<div class="metric-caption">{esc(caption)}</div>' if caption else ""
    return (
        f'<div class="metric-card{tone_cls}"><div class="metric-label">{esc(label)}</div>'
        f'<div class="metric-value">{esc(value)}</div>{cap}</div>'
    )


def metric_grid(cards: list[str]) -> None:
    st.markdown(
        '<div class="metric-grid">' + "".join(cards) + "</div>",
        unsafe_allow_html=True,
    )


def format_kzt(value: Any) -> str:
    try:
        return f"{float(value):,.0f} KZT"
    except (TypeError, ValueError):
        return "n/a KZT"


def format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def render_reasons(reasons: list[str]) -> None:
    items = "".join(f"<li>{esc(r)}</li>" for r in reasons)
    st.markdown(f'<ul class="reason-list">{items}</ul>', unsafe_allow_html=True)


def section_title(text: str) -> None:
    st.markdown(f'<div class="section-title">{esc(text)}</div>', unsafe_allow_html=True)
