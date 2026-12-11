"""Database connection, initialization, and settings helpers for SHIFTWISE."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "shiftwise.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
SETTINGS_YAML_PATH = PROJECT_ROOT / "config" / "settings.yaml"

SETTING_DESCRIPTIONS: dict[str, str] = {
    "business_name": "Restaurant business name",
    "currency": "Currency code (RM)",
    "timezone": "Operational timezone",
    "min_rest_hours": "Minimum rest hours required between consecutive shifts",
    "max_consecutive_days": "Maximum consecutive working days per employee in a week",
    "allow_cross_branch_default": "Allow cross-branch scheduling by default (true/false)",
    "solver_time_limit_seconds": "CP-SAT optimization solver time limit in seconds",
    "ft_default_target_hours": "Full-time default target weekly hours",
    "ft_default_max_hours": "Full-time default maximum weekly hours",
    "pt_default_target_hours": "Part-time default target weekly hours",
    "pt_default_max_hours": "Part-time default maximum weekly hours",
    "temp_default_target_hours": "Temporary default target weekly hours",
    "temp_default_max_hours": "Temporary default maximum weekly hours",
    "daily_normal_hours": "Normal daily working hours threshold",
    "weekly_ot_threshold_ft": "Full-time weekly overtime threshold hours",
    "weekly_ot_threshold_pt": "Part-time weekly overtime threshold hours",
    "weekly_ot_threshold_temp": "Temporary weekly overtime threshold hours",
    "ot_rate_normal": "Normal overtime rate multiplier",
    "ot_rate_rest_day": "Rest day overtime rate multiplier",
    "ot_rate_public_holiday": "Public holiday overtime rate multiplier",
    "hour_limit_warning_pct": "Percentage of max weekly hours to trigger limit warning",
}


def load_yaml_settings(yaml_path: Path | None = None) -> dict[str, Any]:
    """Load flat key-value defaults from config/settings.yaml."""
    path = yaml_path or SETTINGS_YAML_PATH
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    biz = raw.get("business", {})
    sched = raw.get("scheduling", {})
    emp = raw.get("employment_defaults", {})
    ot = raw.get("overtime", {})

    return {
        "business_name": str(biz.get("name", "Rasa Nusantara Kitchen")),
        "currency": str(biz.get("currency", "RM")),
        "timezone": str(biz.get("timezone", "Asia/Kuala_Lumpur")),
        "min_rest_hours": str(sched.get("min_rest_hours", 11.0)),
        "max_consecutive_days": str(sched.get("max_consecutive_days", 6)),
        "allow_cross_branch_default": str(sched.get("allow_cross_branch_default", False)).lower(),
        "solver_time_limit_seconds": str(sched.get("solver_time_limit_seconds", 10)),
        "ft_default_target_hours": str(emp.get("Full-time", {}).get("target_weekly_hours", 40.0)),
        "ft_default_max_hours": str(emp.get("Full-time", {}).get("max_weekly_hours", 45.0)),
        "pt_default_target_hours": str(emp.get("Part-time", {}).get("target_weekly_hours", 20.0)),
        "pt_default_max_hours": str(emp.get("Part-time", {}).get("max_weekly_hours", 30.0)),
        "temp_default_target_hours": str(emp.get("Temporary", {}).get("target_weekly_hours", 16.0)),
        "temp_default_max_hours": str(emp.get("Temporary", {}).get("max_weekly_hours", 36.0)),
        "daily_normal_hours": str(ot.get("daily_normal_hours", 8.0)),
        "weekly_ot_threshold_ft": str(ot.get("weekly_ot_threshold_ft", 45.0)),
        "weekly_ot_threshold_pt": str(ot.get("weekly_ot_threshold_pt", 30.0)),
        "weekly_ot_threshold_temp": str(ot.get("weekly_ot_threshold_temp", 36.0)),
        "ot_rate_normal": str(ot.get("ot_rate_normal", 1.5)),
        "ot_rate_rest_day": str(ot.get("ot_rate_rest_day", 2.0)),
        "ot_rate_public_holiday": str(ot.get("ot_rate_public_holiday", 3.0)),
        "hour_limit_warning_pct": str(ot.get("hour_limit_warning_pct", 90.0)),
    }


@contextmanager
def get_connection(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign keys enabled and dict-like rows."""
    target = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str | None = None) -> Path:
    """Create schema tables, indexes, and default settings if missing."""
    target = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    defaults = load_yaml_settings()

    with get_connection(target) as conn:
        conn.executescript(schema_sql)
        conn.execute("PRAGMA foreign_keys = ON;")
        for key, val in defaults.items():
            desc = SETTING_DESCRIPTIONS.get(key, "")
            conn.execute(
                """
                INSERT OR IGNORE INTO settings (key, value, description)
                VALUES (?, ?, ?)
                """,
                (key, str(val), desc),
            )
    return target


def get_all_settings(db_path: Path | str | None = None) -> dict[str, str]:
    """Return all settings from DB merged over YAML defaults."""
    merged = load_yaml_settings()
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for row in rows:
            merged[row["key"]] = row["value"]
    return merged


def get_setting(key: str, default: Any = None, db_path: Path | str | None = None) -> Any:
    """Retrieve a single setting value."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return row["value"]
    yaml_defaults = load_yaml_settings()
    return yaml_defaults.get(key, default)


def update_setting(key: str, value: Any, db_path: Path | str | None = None) -> None:
    """Upsert a setting value in the database."""
    desc = SETTING_DESCRIPTIONS.get(key, "")
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value, description, updated_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = datetime('now')
            """,
            (key, str(value), desc),
        )


def get_setting_float(key: str, default: float = 0.0, db_path: Path | str | None = None) -> float:
    val = get_setting(key, default, db_path=db_path)
    try:
        return float(val)
    except (TypeError, ValueError):
        return float(default)


def get_setting_int(key: str, default: int = 0, db_path: Path | str | None = None) -> int:
    val = get_setting(key, default, db_path=db_path)
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return int(default)


def get_setting_bool(key: str, default: bool = False, db_path: Path | str | None = None) -> bool:
    val = get_setting(key, default, db_path=db_path)
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in {"1", "true", "yes", "on"}
