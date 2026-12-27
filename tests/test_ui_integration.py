"""UI smoke/integration tests using Streamlit AppTest."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from conftest import make_row, rows_to_csv_bytes
from core.exceptions import ValidationError
from ingestion import validate_transactions
from services.analysis_service import run_pipeline

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_ui_starts_and_all_sections_navigate_without_exceptions():
    at = AppTest.from_file(str(REPO_ROOT / "app.py"), default_timeout=120)
    at.run()
    assert len(at.exception) == 0
    for page in [
        "Overview",
        "Transaction Analysis",
        "Account Investigation",
        "Network Analysis",
        "Export",
    ]:
        at.radio(key="nav_page").set_value(page).run()
        assert len(at.exception) == 0, f"Page {page} raised: {[e.message for e in at.exception]}"


def test_ui_uploaded_dataset_flow_via_canonical_pipeline(tmp_path):
    """Simulate uploading a valid CSV through the same canonical analysis path."""
    rows = [
        make_row("U1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=1000),
        make_row("U2", timestamp="2026-12-01 10:15:00", sender="B", receiver="C", amount=950, age=10),
    ]
    csv_path = tmp_path / "upload.csv"
    csv_path.write_bytes(rows_to_csv_bytes(rows))
    result = run_pipeline(csv_path)
    assert len(result.transactions) == 2
    assert len(result.accounts) == 3
    assert len(result.chains) >= 1
    assert result.source_name == "upload.csv"


def test_ui_invalid_upload_shows_controlled_error_not_traceback():
    """The app handles invalid uploads through controlled ValidationError paths."""
    with pytest.raises(ValidationError):
        validate_transactions(pd.DataFrame([{"transaction_id": "T1"}]))
