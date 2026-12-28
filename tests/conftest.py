from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ingestion import ingest_transactions  # noqa: E402
from services.analysis_service import run_pipeline  # noqa: E402


def make_row(
    tx_id: str,
    timestamp: str = "2026-12-01 10:00:00",
    sender: str = "A",
    receiver: str = "B",
    amount: float = 1000,
    channel: str = "web",
    city: str = "Aktobe",
    age: float = 100,
) -> dict:
    return {
        "transaction_id": tx_id,
        "timestamp": timestamp,
        "sender_account": sender,
        "receiver_account": receiver,
        "amount": amount,
        "channel": channel,
        "city": city,
        "sender_account_age_days": age,
    }


def rows_to_csv_bytes(rows: list[dict]) -> bytes:
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def normalized_df(rows: list[dict]) -> pd.DataFrame:
    return ingest_transactions(rows_to_csv_bytes(rows)).transactions


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def sample_path() -> Path:
    return ROOT / "data" / "sample_transactions.csv"


@pytest.fixture(scope="session")
def sample_result(sample_path: Path):
    return run_pipeline(sample_path)


@pytest.fixture(scope="session")
def organizer_path() -> Path:
    path = ROOT / "transactions.csv"
    if not path.exists():
        pytest.skip("Organizer transactions.csv dataset is unavailable in this checkout.")
    return path


@pytest.fixture(scope="session")
def organizer_result(organizer_path: Path):
    return run_pipeline(organizer_path)
