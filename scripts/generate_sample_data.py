"""Deterministically generate the bundled 1,000-row synthetic sample dataset.

IMPORTANT
---------
This script creates a clearly-labelled synthetic demo sample that follows the
documented organizer schema and embeds realistic suspicious typologies
(intermediary chains, fan-in/fan-out collection, account-takeover bursts,
large legitimate payments) so that the complete pipeline, UI and tests can be
exercised end to end offline. It is not organizer data; the organizer dataset,
when present at repository root transactions.csv, is the canonical competition
dataset.

The generated CSV contains ONLY the documented schema columns. Organizer
ground-truth fraud labels are withheld from participants; no label, scenario
or ground-truth fields are written to the sample dataset. The sample
must never be described as the organizer's dataset or used to claim detection
accuracy.

Usage:
    python scripts/generate_sample_data.py
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261228
N_ROWS = 1000
START = datetime(2026, 12, 1, 0, 0, 0)
END = datetime(2026, 12, 20, 23, 59, 59)
CITIES = ["Aktobe", "Aktobe", "Aktobe", "Aktobe", "Aktobe", "Aktobe", "Aktobe", "Almaty", "Astana", "Atyrau"]
CHANNELS = ["mobile", "mobile", "mobile", "card", "card", "web", "atm"]


def _round_amount(value: float) -> float:
    return float(max(500, int(round(value / 100.0) * 100)))


def _random_ts(rng: random.Random, night: bool = False, daytime: bool = False) -> datetime:
    day = rng.randint(0, 19)
    if night:
        hour = rng.choice([0, 1, 2, 3, 4, 5, 23])
    elif daytime:
        hour = rng.choice(list(range(9, 21)))
    else:
        # Diurnal ordinary activity with a small realistic nighttime tail.
        hour = rng.choices(
            population=list(range(24)),
            weights=[
                1.2, 0.8, 0.6, 0.5, 0.5, 0.8, 1.5, 2.5,
                4.0, 6.0, 6.5, 7.0, 7.0, 7.0, 6.5, 6.5,
                6.0, 6.0, 5.0, 3.5, 2.5, 1.8, 1.5, 1.4,
            ],
            k=1,
        )[0]
    minute = rng.randint(0, 59)
    second = rng.randint(0, 59)
    return START + timedelta(days=day, hours=hour, minutes=minute, seconds=second)


def _ts(day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return START + timedelta(days=day, hours=hour, minutes=minute, seconds=second)


def generate_sample(n_rows: int = N_ROWS, seed: int = SEED) -> pd.DataFrame:
    rng = random.Random(seed)
    np_rng = np.random.default_rng(seed)

    # ---- Account pools -------------------------------------------------
    # Uniform-looking account IDs so the detector cannot shortcut on names.
    account_numbers = list(range(100001, 101000))
    rng.shuffle(account_numbers)
    id_iter = iter(f"ACC-{num}" for num in account_numbers)

    ordinary_accounts = [next(id_iter) for _ in range(220)]
    new_ordinary_accounts = ordinary_accounts[-22:]
    merchant_accounts = [next(id_iter) for _ in range(25)]

    account_age: dict[str, float] = {}
    for acct in ordinary_accounts[:-22]:
        account_age[acct] = float(np.clip(np_rng.lognormal(math.log(420), 0.9), 60, 3600))
    for acct in new_ordinary_accounts:
        account_age[acct] = float(rng.randint(2, 28))
    for acct in merchant_accounts:
        account_age[acct] = float(np.clip(np_rng.lognormal(math.log(1200), 0.5), 400, 4000))

    rows: list[dict] = []

    def add_tx(
        sender: str,
        receiver: str,
        amount: float,
        ts: datetime,
        channel: str | None = None,
        city: str | None = None,
    ) -> None:
        if channel is None:
            channel = rng.choice(CHANNELS)
        if city is None:
            city = rng.choice(CITIES)
        rows.append(
            {
                "timestamp": ts,
                "sender_account": sender,
                "receiver_account": receiver,
                "amount": _round_amount(amount),
                "channel": channel,
                "city": city,
                "sender_account_age_days": account_age.get(sender, 100.0),
            }
        )

    # ---- Ordinary transaction activity ---------------------------------
    # A few power users; every ordinary account gets some baseline activity.
    sender_weights = []
    for i, acct in enumerate(ordinary_accounts):
        base = 1.7 if i < 12 else (1.25 if i % 7 == 0 else 0.75)
        sender_weights.append(base)
    # Guarantee each ordinary customer sends at least one ordinary transaction.
    for i, acct in enumerate(ordinary_accounts):
        receiver = rng.choice(merchant_accounts) if rng.random() < 0.45 else rng.choice(ordinary_accounts)
        while receiver == acct:
            receiver = rng.choice(ordinary_accounts)
        amount = np_rng.lognormal(math.log(18000), 0.72)
        add_tx(acct, receiver, float(np.clip(amount, 900, 240000)), _random_ts(rng))

    # ---- Intermediary chains ------------------------------------------
    active_sources = [a for a in ordinary_accounts[:80]]
    used_sources: set[str] = set()

    def pick_source() -> str:
        for _ in range(100):
            candidate = rng.choice(active_sources)
            if candidate not in used_sources:
                used_sources.add(candidate)
                return candidate
        candidate = rng.choice(active_sources)
        used_sources.add(candidate)
        return candidate

    chain_accounts: list[str] = []

    def new_mule(age_low: int = 4, age_high: int = 27) -> str:
        acct = next(id_iter)
        chain_accounts.append(acct)
        account_age[acct] = float(rng.randint(age_low, age_high))
        return acct

    # 6 standard chains: source -> mule1 -> mule2 -> destination
    for chain_idx in range(6):
        source = pick_source()
        mule1, mule2 = new_mule(), new_mule()
        destination = rng.choice(ordinary_accounts[22:120])
        while destination in {source, mule1, mule2}:
            destination = rng.choice(ordinary_accounts[22:120])
        account_age.setdefault(destination, 300.0)
        start_day = rng.randint(4, 17)
        start_hour = rng.choice([1, 2, 3, 4, 23]) if rng.random() < 0.78 else rng.choice([19, 20, 21])
        t0 = _ts(start_day, start_hour, rng.randint(0, 40), rng.randint(0, 59))
        amount = _round_amount(rng.uniform(240000, 820000))
        add_tx(source, mule1, amount, t0, channel=rng.choice(["mobile", "web"]))

        # Every other simple chain has an additional upstream sender feeding mule1.
        if chain_idx % 2 == 1:
            extra_source = pick_source()
            extra_ts = t0 - timedelta(minutes=rng.randint(15, 50))
            add_tx(
                extra_source,
                mule1,
                _round_amount(amount * rng.uniform(0.35, 0.55)),
                extra_ts,
                channel=rng.choice(["mobile", "web"]),
            )

        t1 = t0 + timedelta(minutes=rng.randint(8, 55), seconds=rng.randint(0, 50))
        amount2 = _round_amount(amount * rng.uniform(0.91, 0.955))
        add_tx(mule1, mule2, amount2, t1, channel=rng.choice(["mobile", "web"]))

        t2 = t1 + timedelta(minutes=rng.randint(10, 65), seconds=rng.randint(0, 50))
        amount3 = _round_amount(amount2 * rng.uniform(0.91, 0.955))
        add_tx(mule2, destination, amount3, t2, channel=rng.choice(["mobile", "web", "atm"]))

    # 3 longer chains: source -> m1 -> m2 -> m3 -> destination
    for _ in range(3):
        source = pick_source()
        mule1, mule2, mule3 = new_mule(), new_mule(), new_mule()
        destination = rng.choice(ordinary_accounts[22:120])
        while destination in {source, mule1, mule2, mule3}:
            destination = rng.choice(ordinary_accounts[22:120])
        start_day = rng.randint(5, 17)
        start_hour = rng.choice([0, 1, 2, 3, 4, 23])
        t = _ts(start_day, start_hour, rng.randint(0, 35), rng.randint(0, 59))
        amount = _round_amount(rng.uniform(300000, 780000))
        add_tx(source, mule1, amount, t, channel=rng.choice(["mobile", "web"]))
        current_amount = amount
        current_ts = t
        for nxt in (mule2, mule3, destination):
            current_ts = current_ts + timedelta(minutes=rng.randint(9, 50), seconds=rng.randint(0, 50))
            current_amount = _round_amount(current_amount * rng.uniform(0.915, 0.955))
            sender = mule1 if nxt == mule2 else (mule2 if nxt == mule3 else mule3)
            add_tx(sender, nxt, current_amount, current_ts, channel=rng.choice(["mobile", "web"]))

    # 2 fan-in / fan-out collection hubs: 4 sources -> hub -> 3 destinations
    for hub_idx in range(2):
        hub = new_mule(5, 20)
        sources = [pick_source() for _ in range(4)]
        destinations = []
        while len(destinations) < 3:
            cand = rng.choice(ordinary_accounts[30:150])
            if cand not in destinations and cand not in sources and cand != hub:
                destinations.append(cand)
        day = rng.randint(6, 17)
        hour = rng.choice([1, 2, 3, 4]) if hub_idx == 1 else rng.choice([11, 14, 15])
        base_ts = _ts(day, hour, rng.randint(0, 20))
        inflow_total = 0.0
        for j, src in enumerate(sources):
            amt = _round_amount(rng.uniform(44000, 58000))
            inflow_total += amt
            add_tx(
                src,
                hub,
                amt,
                base_ts + timedelta(minutes=j * rng.randint(6, 12)),
                channel=rng.choice(["mobile", "web"]),
            )
        last_in = base_ts + timedelta(minutes=45)
        out_each = _round_amount(inflow_total * rng.uniform(0.86, 0.92) / 3.0)
        cur = last_in + timedelta(minutes=rng.randint(10, 30))
        for dest in destinations:
            add_tx(hub, dest, _round_amount(out_each * rng.uniform(0.94, 1.06)), cur, channel="mobile")
            cur = cur + timedelta(minutes=rng.randint(6, 22))

    # ---- Account-takeover style burst activity -----------------------
    takeover_pool = [a for a in ordinary_accounts[22:200] if account_age[a] > 250]
    for _ in range(5):
        victim = rng.choice(takeover_pool)
        day = rng.randint(5, 18)
        hour = rng.choice([1, 2, 3, 4])
        t = _ts(day, hour, rng.randint(0, 30))
        n_burst = 4
        receivers = rng.sample(ordinary_accounts, n_burst)
        for j in range(n_burst):
            if receivers[j] == victim:
                continue
            amt = _round_amount(rng.uniform(65000, 170000))
            add_tx(
                victim,
                receivers[j],
                amt,
                t + timedelta(minutes=j * rng.randint(9, 22)),
                channel=rng.choice(["mobile", "web"]),
                city=rng.choice(["Aktobe", "Almaty", "Astana"]),
            )

    # ---- Large legitimate business payments ---------------------------
    business_senders = merchant_accounts[:4]
    for sender in business_senders:
        regular_receivers = rng.sample(merchant_accounts[4:], 3)
        for j in range(6):
            day = rng.randint(1, 18)
            t = _ts(day, rng.randint(10, 16), rng.randint(0, 59))
            receiver = regular_receivers[j % len(regular_receivers)]
            amount = _round_amount(rng.uniform(380000, 620000))
            add_tx(sender, receiver, amount, t, channel="web", city="Aktobe")

    # Ensure at least one known age for accounts used only as receivers.
    for row in rows:
        sender = row["sender_account"]
        if sender not in account_age:
            account_age[sender] = 300.0

    # ---- Fill to exactly n_rows with ordinary activity -----------------
    needed = n_rows - len(rows)
    if needed < 0:
        raise RuntimeError(f"Scenario generation exceeded n_rows: {len(rows)}")
    weighted_senders = ordinary_accounts + merchant_accounts[:8]
    weights = sender_weights + [0.6] * 8
    for _ in range(needed):
        sender = rng.choices(weighted_senders, weights=weights, k=1)[0]
        if sender in merchant_accounts:
            receiver = rng.choice(merchant_accounts[4:] + ordinary_accounts[:80])
        else:
            receiver = rng.choice(merchant_accounts) if rng.random() < 0.4 else rng.choice(ordinary_accounts)
        while receiver == sender:
            receiver = rng.choice(ordinary_accounts)
        amount = float(np.clip(np_rng.lognormal(math.log(17000), 0.74), 800, 260000))
        add_tx(sender, receiver, amount, _random_ts(rng))

    df = pd.DataFrame(rows)
    df = df.sort_values(["timestamp", "sender_account", "receiver_account"], kind="mergesort").reset_index(drop=True)
    df.insert(0, "transaction_id", [f"TXN{i + 1:06d}" for i in range(len(df))])
    df["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    df["amount"] = df["amount"].astype(float)
    df["sender_account_age_days"] = df["sender_account_age_days"].astype(float).round(0).astype(int)
    return df[
        [
            "transaction_id",
            "timestamp",
            "sender_account",
            "receiver_account",
            "amount",
            "channel",
            "city",
            "sender_account_age_days",
        ]
    ]


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out = root / "data" / "sample_transactions.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df = generate_sample()
    df.to_csv(out, index=False)
    print(f"Wrote {out} with {len(df)} rows and {len(df.columns)} columns.")
    print(f"Unique accounts: {len(set(df.sender_account) | set(df.receiver_account))}")
    print(f"Total volume: {df.amount.sum():,.2f} KZT")


if __name__ == "__main__":
    main()
