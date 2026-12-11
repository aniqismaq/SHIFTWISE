"""Employee availability management, visual matrix, conflict detection, and Excel import."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

import openpyxl

from database.db import get_connection
from scheduling_engine.constraints import (
    AvailabilityRule,
    detect_crosses_midnight,
    evaluate_availability,
    parse_hhmm,
    parse_iso_date,
)
from scheduling_engine.validation import detect_availability_conflicts

WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAY_MAP = {name.lower(): idx for idx, name in enumerate(WEEKDAY_NAMES)}
WEEKDAY_MAP.update({name[:3].lower(): idx for idx, name in enumerate(WEEKDAY_NAMES)})

VALID_STATUSES = ("Available", "Preferred", "Unavailable", "Not Specified")
VALID_SHIFT_PERIODS = ("All Day", "Morning", "Afternoon", "Evening", "Late Closing", "Custom")


def _normalize_time_bounds(available_from: str | None, available_until: str | None) -> tuple[str | None, str | None]:
    f_str = str(available_from).strip() if available_from else None
    u_str = str(available_until).strip() if available_until else None
    if f_str and u_str:
        t1 = parse_hhmm(f_str)
        t2 = parse_hhmm(u_str)
        return t1.strftime("%H:%M"), t2.strftime("%H:%M")
    if f_str or u_str:
        raise ValueError("Both 'Available from' and 'Available until' must be provided together.")
    return None, None


def set_weekly_availability(
    employee_id: int,
    day_of_week: int,
    shift_period: str = "All Day",
    status: str = "Available",
    available_from: str | None = None,
    available_until: str | None = None,
    notes: str = "",
    replace_day: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Set recurring weekday availability (0=Monday..6=Sunday) and detect published schedule conflicts."""
    if day_of_week not in range(7):
        raise ValueError("day_of_week must be between 0 (Monday) and 6 (Sunday).")
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid availability status '{status}'.")
    if shift_period not in VALID_SHIFT_PERIODS:
        raise ValueError(f"Invalid shift_period '{shift_period}'.")
    f_clean, u_clean = _normalize_time_bounds(available_from, available_until)

    with get_connection(db_path) as conn:
        if replace_day:
            conn.execute(
                "DELETE FROM employee_availability WHERE employee_id = ? AND day_of_week = ? AND specific_date IS NULL",
                (employee_id, day_of_week),
            )
        conn.execute(
            """
            INSERT INTO employee_availability (
                employee_id, day_of_week, specific_date, shift_period,
                available_from, available_until, status, notes, updated_at
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (employee_id, day_of_week, shift_period, f_clean, u_clean, status, notes),
        )

    conflicts = detect_availability_conflicts(employee_id, db_path=db_path)
    return {"updated": True, "conflicts": conflicts}


def set_date_availability(
    employee_id: int,
    specific_date: str | date,
    shift_period: str = "All Day",
    status: str = "Unavailable",
    available_from: str | None = None,
    available_until: str | None = None,
    notes: str = "",
    replace_date: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Set date-specific availability override (e.g. a specific date employee cannot work)."""
    d_str = parse_iso_date(specific_date).isoformat()
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid availability status '{status}'.")
    if shift_period not in VALID_SHIFT_PERIODS:
        raise ValueError(f"Invalid shift_period '{shift_period}'.")
    f_clean, u_clean = _normalize_time_bounds(available_from, available_until)

    with get_connection(db_path) as conn:
        if replace_date:
            conn.execute(
                "DELETE FROM employee_availability WHERE employee_id = ? AND specific_date = ?",
                (employee_id, d_str),
            )
        conn.execute(
            """
            INSERT INTO employee_availability (
                employee_id, day_of_week, specific_date, shift_period,
                available_from, available_until, status, notes, updated_at
            ) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (employee_id, d_str, shift_period, f_clean, u_clean, status, notes),
        )

    conflicts = detect_availability_conflicts(employee_id, db_path=db_path)
    return {"updated": True, "conflicts": conflicts}


def get_employee_availability(employee_id: int, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM employee_availability
            WHERE employee_id = ?
            ORDER BY specific_date IS NOT NULL, specific_date, day_of_week, id
            """,
            (employee_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_availability_rules_map(
    employee_ids: list[int] | None = None,
    db_path: Path | str | None = None,
) -> dict[int, list[AvailabilityRule]]:
    with get_connection(db_path) as conn:
        if employee_ids:
            placeholders = ",".join("?" for _ in employee_ids)
            rows = conn.execute(
                f"SELECT * FROM employee_availability WHERE employee_id IN ({placeholders})",
                employee_ids,
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM employee_availability").fetchall()

    result: dict[int, list[AvailabilityRule]] = {}
    for r in rows:
        result.setdefault(r["employee_id"], []).append(
            AvailabilityRule(
                employee_id=r["employee_id"],
                day_of_week=r["day_of_week"],
                specific_date=r["specific_date"],
                shift_period=r["shift_period"],
                available_from=r["available_from"],
                available_until=r["available_until"],
                status=r["status"],
            )
        )
    return result


def get_availability_matrix(
    branch_id: int | None = None,
    week_start_date: str | date | None = None,
    employment_type: str | None = None,
    active_only: bool = True,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """
    Build weekly Employee x Mon..Sun visual availability matrix.
    Date-specific overrides are resolved for the selected week; missing entries show 'Not Specified'.
    """
    start_d = parse_iso_date(week_start_date) if week_start_date else date.today() - timedelta(days=date.today().weekday())
    week_dates = [start_d + timedelta(days=i) for i in range(7)]

    clauses = ["1=1"]
    params: list[Any] = []
    if branch_id is not None:
        clauses.append("e.assigned_branch_id = ?")
        params.append(branch_id)
    if employment_type:
        clauses.append("e.employment_type = ?")
        params.append(employment_type)
    if active_only:
        clauses.append("e.is_active = 1")

    with get_connection(db_path) as conn:
        emp_rows = conn.execute(
            f"""
            SELECT e.id, e.employee_code, e.full_name, e.employment_type,
                   e.target_weekly_hours, e.max_weekly_hours, b.name AS branch_name, p.name AS position_name
            FROM employees e
            JOIN branches b ON b.id = e.assigned_branch_id
            JOIN positions p ON p.id = e.primary_position_id
            WHERE {' AND '.join(clauses)}
            ORDER BY b.name, e.employee_code
            """,
            params,
        ).fetchall()
        avail_rows = conn.execute("SELECT * FROM employee_availability").fetchall()

    rules_by_emp: dict[int, list[dict[str, Any]]] = {}
    for r in avail_rows:
        rules_by_emp.setdefault(r["employee_id"], []).append(dict(r))

    matrix: list[dict[str, Any]] = []
    for emp in emp_rows:
        emp_rules = rules_by_emp.get(emp["id"], [])
        row: dict[str, Any] = {
            "employee_id": emp["id"],
            "employee_code": emp["employee_code"],
            "full_name": emp["full_name"],
            "employment_type": emp["employment_type"],
            "branch_name": emp["branch_name"],
            "position_name": emp["position_name"],
            "target_weekly_hours": emp["target_weekly_hours"],
            "max_weekly_hours": emp["max_weekly_hours"],
            "days": {},
        }
        for d in week_dates:
            dow = d.weekday()
            d_str = d.isoformat()
            date_specific = [x for x in emp_rules if x["specific_date"] == d_str]
            applicable = date_specific if date_specific else [
                x for x in emp_rules if x["specific_date"] is None and x["day_of_week"] == dow
            ]
            if not applicable:
                cell = {"status": "Not Specified", "label": "Not Specified", "is_override": False}
            else:
                first = applicable[0]
                if len(applicable) > 1:
                    periods = "/".join(a["shift_period"] for a in applicable)
                    label = f"{first['status']} ({periods})"
                elif first["status"] in ("Unavailable", "Not Specified"):
                    label = first["status"]
                elif first["available_from"] and first["available_until"]:
                    label = f"{first['status']} ({first['available_from']}-{first['available_until']})"
                elif first["shift_period"] == "All Day":
                    label = f"{first['status']} (All Day)"
                else:
                    label = f"{first['status']} ({first['shift_period']})"
                cell = {
                    "status": first["status"],
                    "label": label,
                    "shift_period": first["shift_period"],
                    "is_override": bool(date_specific),
                }
            row["days"][WEEKDAY_NAMES[dow]] = cell
        matrix.append(row)
    return matrix


def import_availability_from_excel(
    file_or_path: Path | str | BinaryIO | BytesIO,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Validate and import employee availability rows from Excel template."""
    wb = openpyxl.load_workbook(file_or_path, data_only=True)
    ws = wb["Availability"] if "Availability" in wb.sheetnames else wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return {"imported_count": 0, "skipped_count": 0, "errors": [{"row": 1, "field": "File", "message": "Empty file."}], "conflicts": []}

    headers = [str(h or "").strip().lower() for h in rows[0]]
    col_idx = {h: idx for idx, h in enumerate(headers)}
    required = ["employee id", "date or weekday", "availability status"]
    missing = [c for c in required if c not in col_idx]
    if missing:
        return {
            "imported_count": 0,
            "skipped_count": max(0, len(rows) - 1),
            "errors": [{"row": 1, "field": "Headers", "message": f"Missing required columns: {', '.join(missing)}"}],
            "conflicts": [],
        }

    with get_connection(db_path) as conn:
        emp_by_code = {
            r["employee_code"].strip().upper(): r["id"]
            for r in conn.execute("SELECT id, employee_code FROM employees").fetchall()
        }

    errors: list[dict[str, Any]] = []
    valid_ops: list[dict[str, Any]] = []

    for row_num, raw_row in enumerate(rows[1:], start=2):
        if all(c is None or str(c).strip() == "" for c in raw_row):
            continue

        def cell(name: str) -> Any:
            i = col_idx.get(name)
            return raw_row[i] if i is not None and i < len(raw_row) else None

        code = str(cell("employee id") or "").strip().upper()
        day_or_date = cell("date or weekday")
        avail_from = cell("available from")
        avail_until = cell("available until")
        status = str(cell("availability status") or "").strip()
        pref_shift = str(cell("preferred shift") or "All Day").strip() or "All Day"

        row_errs: list[dict[str, Any]] = []
        emp_id = emp_by_code.get(code)
        if emp_id is None:
            row_errs.append({"row": row_num, "field": "Employee ID", "message": f"Unknown Employee ID '{code}'."})

        if status not in VALID_STATUSES:
            row_errs.append({"row": row_num, "field": "Availability Status", "message": f"Invalid status '{status}'."})

        if pref_shift not in VALID_SHIFT_PERIODS:
            row_errs.append({"row": row_num, "field": "Preferred Shift", "message": f"Invalid shift period '{pref_shift}'."})

        dow: int | None = None
        spec_date: str | None = None
        if day_or_date is None or str(day_or_date).strip() == "":
            row_errs.append({"row": row_num, "field": "Date or Weekday", "message": "Required field missing."})
        elif hasattr(day_or_date, "strftime"):
            spec_date = day_or_date.strftime("%Y-%m-%d")
        else:
            val_str = str(day_or_date).strip()
            if val_str.lower() in WEEKDAY_MAP:
                dow = WEEKDAY_MAP[val_str.lower()]
            else:
                try:
                    spec_date = parse_iso_date(val_str).isoformat()
                except ValueError:
                    row_errs.append({"row": row_num, "field": "Date or Weekday", "message": f"Invalid weekday or date '{val_str}'."})

        f_str = str(avail_from).strip() if avail_from is not None and str(avail_from).strip() != "" else None
        u_str = str(avail_until).strip() if avail_until is not None and str(avail_until).strip() != "" else None
        if f_str or u_str:
            try:
                f_str, u_str = _normalize_time_bounds(f_str, u_str)
            except ValueError as exc:
                row_errs.append({"row": row_num, "field": "Time Window", "message": str(exc)})

        if row_errs:
            errors.extend(row_errs)
        else:
            valid_ops.append(
                {
                    "employee_id": emp_id,
                    "dow": dow,
                    "spec_date": spec_date,
                    "shift_period": pref_shift,
                    "status": status,
                    "f_str": f_str,
                    "u_str": u_str,
                }
            )

    all_conflicts: list[dict[str, Any]] = []
    for op in valid_ops:
        if op["spec_date"] is not None:
            res = set_date_availability(
                employee_id=op["employee_id"],
                specific_date=op["spec_date"],
                shift_period=op["shift_period"],
                status=op["status"],
                available_from=op["f_str"],
                available_until=op["u_str"],
                db_path=db_path,
            )
        else:
            res = set_weekly_availability(
                employee_id=op["employee_id"],
                day_of_week=op["dow"],
                shift_period=op["shift_period"],
                status=op["status"],
                available_from=op["f_str"],
                available_until=op["u_str"],
                db_path=db_path,
            )
        all_conflicts.extend(res["conflicts"])

    return {
        "imported_count": len(valid_ops),
        "skipped_count": len(errors),
        "errors": errors,
        "conflicts": all_conflicts,
    }
