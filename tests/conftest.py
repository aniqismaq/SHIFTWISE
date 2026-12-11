"""Shared pytest fixtures for SHIFTWISE isolated SQLite test suites."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database.db import init_db
from modules.branches import create_branch, create_position, create_shift_template


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_shiftwise.db"
    init_db(db_file)
    return db_file


@pytest.fixture()
def base_setup(temp_db: Path) -> dict:
    b1 = create_branch("BR-A", "Branch Alpha", "KL", db_path=temp_db)
    b2 = create_branch("BR-B", "Branch Beta", "PJ", db_path=temp_db)
    pos_kit = create_position("KIT", "Kitchen", db_path=temp_db)
    pos_svc = create_position("SVC", "Service", db_path=temp_db)
    pos_sup = create_position("SUP", "Supervisor", db_path=temp_db)

    t_morn = create_shift_template(b1["id"], "Morning", "Morning", "08:00", "14:00", 0, db_path=temp_db)
    t_eve = create_shift_template(b1["id"], "Evening", "Evening", "14:00", "22:00", 30, db_path=temp_db)
    t_late = create_shift_template(b1["id"], "Late Closing", "Late Closing", "18:00", "01:00", 30, db_path=temp_db)

    t_b2_morn = create_shift_template(b2["id"], "Morning", "Morning", "08:00", "14:00", 0, db_path=temp_db)

    return {
        "db": temp_db,
        "branch_a": b1,
        "branch_b": b2,
        "pos_kit": pos_kit,
        "pos_svc": pos_svc,
        "pos_sup": pos_sup,
        "tpl_morning": t_morn,
        "tpl_evening": t_eve,
        "tpl_late": t_late,
        "tpl_b2_morning": t_b2_morn,
    }
