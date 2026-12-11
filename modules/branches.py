"""Branch configuration, positions, shift templates, and staffing requirements."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from database.db import get_connection
from scheduling_engine.constraints import calc_net_hours, detect_crosses_midnight, parse_hhmm, parse_iso_date

VALID_SHIFT_CATEGORIES = ("Morning", "Afternoon", "Evening", "Late Closing")
VALID_DAY_TYPES = ("Weekday", "Weekend")


def list_branches(active_only: bool = False, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    clause = "WHERE is_active = 1" if active_only else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM branches {clause} ORDER BY branch_code").fetchall()
    return [dict(r) for r in rows]


def get_branch(branch_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM branches WHERE id = ?", (branch_id,)).fetchone()
    return dict(row) if row else None


def create_branch(
    branch_code: str,
    name: str,
    address: str = "",
    operating_days: str = "Mon,Tue,Wed,Thu,Fri,Sat,Sun",
    opening_time: str = "08:00",
    closing_time: str = "22:00",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    parse_hhmm(opening_time)
    parse_hhmm(closing_time)
    code = branch_code.strip().upper()
    clean_name = name.strip()
    if not code or not clean_name:
        raise ValueError("Branch code and branch name are required.")
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO branches (branch_code, name, address, operating_days, opening_time, closing_time)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (code, clean_name, address.strip(), operating_days.strip(), opening_time.strip(), closing_time.strip()),
        )
        new_id = cur.lastrowid
    return get_branch(new_id, db_path=db_path)  # type: ignore[return-value]


def update_branch(
    branch_id: int,
    name: str,
    address: str,
    operating_days: str,
    opening_time: str,
    closing_time: str,
    is_active: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    parse_hhmm(opening_time)
    parse_hhmm(closing_time)
    with get_connection(db_path) as conn:
        res = conn.execute(
            """
            UPDATE branches SET
                name = ?, address = ?, operating_days = ?,
                opening_time = ?, closing_time = ?, is_active = ?
            WHERE id = ?
            """,
            (name.strip(), address.strip(), operating_days.strip(), opening_time.strip(), closing_time.strip(), 1 if is_active else 0, branch_id),
        )
        if res.rowcount == 0:
            raise ValueError(f"Branch ID {branch_id} not found.")
    return get_branch(branch_id, db_path=db_path)  # type: ignore[return-value]


def list_positions(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM positions ORDER BY department, name").fetchall()
    return [dict(r) for r in rows]


def create_position(
    code: str,
    name: str,
    department: str = "Operations",
    description: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO positions (code, name, department, description) VALUES (?, ?, ?, ?)",
            (code.strip().upper(), name.strip(), department.strip(), description.strip()),
        )
        row = conn.execute("SELECT * FROM positions WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_shift_templates(
    branch_id: int,
    active_only: bool = True,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clause = "AND is_active = 1" if active_only else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM shift_templates WHERE branch_id = ? {clause} ORDER BY start_time, name",
            (branch_id,),
        ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["net_hours"] = calc_net_hours(d["start_time"], d["end_time"], d["unpaid_break_minutes"], bool(d["crosses_midnight"]))
        items.append(d)
    return items


def create_shift_template(
    branch_id: int,
    name: str,
    shift_category: str,
    start_time: str,
    end_time: str,
    unpaid_break_minutes: int = 0,
    is_active: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    if shift_category not in VALID_SHIFT_CATEGORIES:
        raise ValueError(f"Invalid shift category '{shift_category}'.")
    st = parse_hhmm(start_time).strftime("%H:%M")
    en = parse_hhmm(end_time).strftime("%H:%M")
    crosses = 1 if detect_crosses_midnight(st, en) else 0
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO shift_templates (
                branch_id, name, shift_category, start_time, end_time,
                unpaid_break_minutes, crosses_midnight, is_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (branch_id, name.strip(), shift_category, st, en, int(unpaid_break_minutes), crosses, 1 if is_active else 0),
        )
        row = conn.execute("SELECT * FROM shift_templates WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["net_hours"] = calc_net_hours(d["start_time"], d["end_time"], d["unpaid_break_minutes"], bool(d["crosses_midnight"]))
    return d


def update_shift_template(
    template_id: int,
    name: str,
    shift_category: str,
    start_time: str,
    end_time: str,
    unpaid_break_minutes: int = 0,
    is_active: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    if shift_category not in VALID_SHIFT_CATEGORIES:
        raise ValueError(f"Invalid shift category '{shift_category}'.")
    st = parse_hhmm(start_time).strftime("%H:%M")
    en = parse_hhmm(end_time).strftime("%H:%M")
    crosses = 1 if detect_crosses_midnight(st, en) else 0
    with get_connection(db_path) as conn:
        res = conn.execute(
            """
            UPDATE shift_templates SET
                name = ?, shift_category = ?, start_time = ?, end_time = ?,
                unpaid_break_minutes = ?, crosses_midnight = ?, is_active = ?
            WHERE id = ?
            """,
            (name.strip(), shift_category, st, en, int(unpaid_break_minutes), crosses, 1 if is_active else 0, template_id),
        )
        if res.rowcount == 0:
            raise ValueError(f"Shift template {template_id} not found.")
        row = conn.execute("SELECT * FROM shift_templates WHERE id = ?", (template_id,)).fetchone()
    d = dict(row)
    d["net_hours"] = calc_net_hours(d["start_time"], d["end_time"], d["unpaid_break_minutes"], bool(d["crosses_midnight"]))
    return d


def delete_shift_template(template_id: int, db_path: Path | str | None = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM shift_templates WHERE id = ?", (template_id,))


def get_staffing_requirements(
    branch_id: int,
    week_start_date: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """
    Fetch staffing requirements for a branch.
    If week_start_date is given and week-specific requirements exist, return those;
    otherwise return the default ('') baseline template requirements.
    """
    wk = parse_iso_date(week_start_date).isoformat() if week_start_date else ""
    with get_connection(db_path) as conn:
        if wk:
            week_rows = conn.execute(
                """
                SELECT sr.*, st.name AS shift_name, st.shift_category, st.start_time, st.end_time,
                       st.unpaid_break_minutes, st.crosses_midnight, p.name AS position_name
                FROM staffing_requirements sr
                JOIN shift_templates st ON st.id = sr.shift_template_id
                JOIN positions p ON p.id = sr.position_id
                WHERE sr.branch_id = ? AND sr.week_start_date = ? AND st.is_active = 1
                ORDER BY sr.day_type, st.start_time, p.name
                """,
                (branch_id, wk),
            ).fetchall()
            if week_rows:
                return [dict(r) for r in week_rows]

        rows = conn.execute(
            """
            SELECT sr.*, st.name AS shift_name, st.shift_category, st.start_time, st.end_time,
                   st.unpaid_break_minutes, st.crosses_midnight, p.name AS position_name
            FROM staffing_requirements sr
            JOIN shift_templates st ON st.id = sr.shift_template_id
            JOIN positions p ON p.id = sr.position_id
            WHERE sr.branch_id = ? AND sr.week_start_date = '' AND st.is_active = 1
            ORDER BY sr.day_type, st.start_time, p.name
            """,
            (branch_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_staffing_requirement(
    branch_id: int,
    shift_template_id: int,
    position_id: int,
    day_type: str,
    min_staff: int,
    max_staff: int | None = None,
    week_start_date: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    if day_type not in VALID_DAY_TYPES:
        raise ValueError(f"day_type must be one of {VALID_DAY_TYPES}.")
    if min_staff < 0:
        raise ValueError("min_staff cannot be negative.")
    eff_max = min_staff if max_staff is None else max(int(max_staff), int(min_staff))
    wk = parse_iso_date(week_start_date).isoformat() if week_start_date else ""

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO staffing_requirements (
                branch_id, shift_template_id, position_id, day_type, week_start_date, min_staff, max_staff
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(branch_id, shift_template_id, position_id, day_type, week_start_date)
            DO UPDATE SET min_staff = excluded.min_staff, max_staff = excluded.max_staff
            """,
            (branch_id, shift_template_id, position_id, day_type, wk, int(min_staff), eff_max),
        )
        row = conn.execute(
            """
            SELECT * FROM staffing_requirements
            WHERE branch_id = ? AND shift_template_id = ? AND position_id = ? AND day_type = ? AND week_start_date = ?
            """,
            (branch_id, shift_template_id, position_id, day_type, wk),
        ).fetchone()
    return dict(row)


def delete_staffing_requirement(req_id: int, db_path: Path | str | None = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM staffing_requirements WHERE id = ?", (req_id,))


def copy_staffing_requirements(
    branch_id: int,
    source_week: str = "",
    target_week: str = "",
    db_path: Path | str | None = None,
) -> int:
    """Copy staffing requirements from source_week ('' for default baseline) into target_week."""
    src_wk = parse_iso_date(source_week).isoformat() if source_week else ""
    tgt_wk = parse_iso_date(target_week).isoformat() if target_week else ""
    if src_wk == tgt_wk:
        raise ValueError("Source week and target week must be different.")

    reqs = get_staffing_requirements(branch_id, week_start_date=src_wk or None, db_path=db_path)
    if not reqs:
        return 0

    with get_connection(db_path) as conn:
        conn.execute(
            "DELETE FROM staffing_requirements WHERE branch_id = ? AND week_start_date = ?",
            (branch_id, tgt_wk),
        )
        for r in reqs:
            conn.execute(
                """
                INSERT INTO staffing_requirements (
                    branch_id, shift_template_id, position_id, day_type, week_start_date, min_staff, max_staff
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (branch_id, r["shift_template_id"], r["position_id"], r["day_type"], tgt_wk, r["min_staff"], r["max_staff"]),
            )
    return len(reqs)
