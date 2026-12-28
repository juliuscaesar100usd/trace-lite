"""Chronological FIFO monetary matching between account inflows and outflows.

Policy
------
* Self-transfers (sender == receiver) are excluded from flow matching.
* Matching is strictly chronological: an inflow is available to an outflow
  only when ``inflow_time < outflow_time`` (identical timestamps are treated as
  simultaneous activity, not proven sequential forwarding).
* Only inflows within ``window_hours`` of the outflow are eligible.
* Lots are consumed FIFO (oldest available inflow first) and each inflow/outflow
  can be matched at most up to its actual amount. An inflow can be split across
  several outflows; an outflow can be funded by several inflows.
* Matches represent a bounded, auditable allocation hypothesis, not proof of
  fund provenance.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

import pandas as pd


@dataclass
class FlowMatch:
    account: str
    incoming_tx_id: str
    outgoing_tx_id: str
    matched_amount: float
    incoming_time: pd.Timestamp
    outgoing_time: pd.Timestamp
    delay_minutes: float
    incoming_sender: str
    outgoing_receiver: str
    incoming_amount: float
    outgoing_amount: float


@dataclass
class MonetaryMatchingResult:
    window_hours: float
    outgoing_matches: dict[str, list[FlowMatch]]
    incoming_matches: dict[str, list[FlowMatch]]
    account_stats: dict[str, dict[str, Any]]


def match_account_flows(
    transactions: pd.DataFrame,
    window_hours: float = 24.0,
) -> MonetaryMatchingResult:
    """Allocate recent inflows to outflows per account using bounded FIFO."""

    work = transactions.reset_index(drop=True)
    outgoing_matches: dict[str, list[FlowMatch]] = {}
    incoming_matches: dict[str, list[FlowMatch]] = {}
    account_stats: dict[str, dict[str, Any]] = {}

    if len(work) == 0:
        return MonetaryMatchingResult(float(window_hours), outgoing_matches, incoming_matches, account_stats)

    window_ns = int(float(window_hours) * 3_600_000_000_000)
    tx_ids = work["transaction_id"].astype(str).to_numpy()
    senders = work["sender_account"].astype(str).to_numpy()
    receivers = work["receiver_account"].astype(str).to_numpy()
    amounts = work["amount"].astype(float).to_numpy()
    ts_ns = pd.to_datetime(work["timestamp"]).astype("int64").to_numpy()

    accounts = sorted(set(senders.tolist()) | set(receivers.tolist()))
    inflows_by_acct: dict[str, list[dict[str, Any]]] = {a: [] for a in accounts}
    outflows_by_acct: dict[str, list[dict[str, Any]]] = {a: [] for a in accounts}

    for i in range(len(work)):
        s, r = senders[i], receivers[i]
        if s == r:
            continue  # self-transfers are not flow evidence
        record = {
            "pos": i,
            "tx_id": tx_ids[i],
            "sender": s,
            "receiver": r,
            "amount": float(amounts[i]),
            "time_ns": int(ts_ns[i]),
            "time": pd.Timestamp(int(ts_ns[i])),
        }
        inflows_by_acct[r].append(record)
        outflows_by_acct[s].append(record)

    for account in accounts:
        inflows = sorted(inflows_by_acct[account], key=lambda x: (x["time_ns"], x["tx_id"]))
        outflows = sorted(outflows_by_acct[account], key=lambda x: (x["time_ns"], x["tx_id"]))
        lots: deque[dict[str, Any]] = deque()
        in_ptr = 0
        matches: list[FlowMatch] = []
        matched_received = 0.0
        matched_sent = 0.0
        for out in outflows:
            # Add all inflows strictly earlier than this outflow.
            while in_ptr < len(inflows) and inflows[in_ptr]["time_ns"] < out["time_ns"]:
                lot = dict(inflows[in_ptr])
                lot["remaining"] = lot["amount"]
                lots.append(lot)
                in_ptr += 1
            # Discard expired lots outside the matching window (FIFO order).
            while lots and out["time_ns"] - lots[0]["time_ns"] > window_ns:
                lots.popleft()
            remaining = out["amount"]
            while remaining > 1e-9 and lots:
                lot = lots[0]
                if lot["remaining"] <= 1e-9:
                    lots.popleft()
                    continue
                take = min(remaining, lot["remaining"])
                if take <= 0:
                    break
                match = FlowMatch(
                    account=account,
                    incoming_tx_id=lot["tx_id"],
                    outgoing_tx_id=out["tx_id"],
                    matched_amount=float(take),
                    incoming_time=lot["time"],
                    outgoing_time=out["time"],
                    delay_minutes=float((out["time_ns"] - lot["time_ns"]) / 60_000_000_000),
                    incoming_sender=lot["sender"],
                    outgoing_receiver=out["receiver"],
                    incoming_amount=float(lot["amount"]),
                    outgoing_amount=float(out["amount"]),
                )
                matches.append(match)
                lot["remaining"] -= take
                remaining -= take
                if lot["remaining"] <= 1e-9:
                    lots.popleft()
        for match in matches:
            outgoing_matches.setdefault(match.outgoing_tx_id, []).append(match)
            incoming_matches.setdefault(match.incoming_tx_id, []).append(match)
            matched_sent += match.matched_amount
            matched_received += match.matched_amount
        in_amounts = [r["amount"] for r in inflows]
        out_amounts = [o["amount"] for o in outflows]
        account_stats[account] = {
            "total_received_flow": float(sum(in_amounts)),
            "total_sent_flow": float(sum(out_amounts)),
            "matched_received_amount": float(matched_received),
            "matched_sent_amount": float(matched_sent),
            "incoming_flow_count": len(inflows),
            "outgoing_flow_count": len(outflows),
        }

    return MonetaryMatchingResult(
        window_hours=float(window_hours),
        outgoing_matches=outgoing_matches,
        incoming_matches=incoming_matches,
        account_stats=account_stats,
    )
