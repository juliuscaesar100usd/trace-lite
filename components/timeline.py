"""Chronological evidence timeline rendering (Stage 4)."""

from __future__ import annotations

import pandas as pd
import streamlit as st


def build_timeline_rows(packet: dict) -> pd.DataFrame:
    rows = []
    for ev in packet.get("chronological_events", []) or []:
        rows.append(
            {
                "Seq": ev.get("sequence"),
                "Timestamp": ev.get("timestamp"),
                "Transaction ID": ev.get("transaction_id"),
                "Sender": ev.get("sender_account"),
                "Receiver": ev.get("receiver_account"),
                "Amount (KZT)": ev.get("amount"),
                "Risk score": ev.get("risk_score"),
                "Risk level": ev.get("risk_level"),
                "Pattern role / direction": str(
                    ev.get("pattern_role") or ev.get("direction") or ""
                ),
                "Δ from previous (min)": ev.get("minutes_since_previous_event"),
            }
        )
    return pd.DataFrame(rows)


def render_evidence_timeline(packet: dict, *, title: str = "Chronological evidence timeline") -> None:
    st.markdown(f"**{title}**")
    df = build_timeline_rows(packet)
    if len(df) == 0:
        st.info("No chronological transaction events are attached to this evidence packet.")
        return
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        height=min(420, max(130, 38 + 32 * len(df))),
        column_config={
            "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
            "Risk score": st.column_config.ProgressColumn(
                "Risk score", min_value=0, max_value=100, format="%d"
            ),
            "Δ from previous (min)": st.column_config.NumberColumn(
                "Δ from previous (min)", format="%.1f"
            ),
        },
    )
    st.caption(
        "Chronological sequence shows recorded timing order and pattern roles only. "
        "It does not establish causality or definitive fund provenance."
    )
