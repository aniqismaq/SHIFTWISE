"""Attendance recording and Excel/CSV import with strict validation for SHIFTWISE."""

from __future__ import annotations

import csv
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any, BinaryIO

import openpyxl

from database.db import get_connection
from scheduling_engine.constraints import calc_net_hours, detect_crosses_midnight, parse_hhmm, parse_iso_date


def record_attendance(
    employee_id: int,
    branch_id: int,
    work_date: str | date,
    clock_in: str,
    clock_out: str,
    unpaid_break_minutes: int = 0,
    scheduled_shift_id: int | None = None,
    notes: str = "",
    source: str = "Manual",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Record actual clock-in/out attendance, handling break deduction and overnight shifts."""
    d_str = parse_iso_date(work_date).isoformat()
    ci = parse_hhmm(clock_in).strftime("%H:%M")
    co = parse_hhmm(clock_out).strftime("%H:%M")
    if int(unpaid_break_minutes) < 0:
        raise ValueError("Unpaid break duration cannot be negative.")
    crosses = 1 if detect_crosses_midnight(ci, co) else 0
    actual_hrs = calc_net_hours(ci, co, int(unpaid_break_minutes), bool(crosses))

    with get_connection(db_path) as conn:
        emp = conn.execute("SELECT id FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if emp is None:
            raise ValueError(f"Employee ID {employee_id} not found.")
        br = conn.execute("SELECT id FROM branches WHERE id = ?", (branch_id,)).fetchone()
        if br is None:
            raise ValueError(f"Branch ID {branch_id} not found.")

        cur = conn.execute(
            """
            INSERT INTO attendance_records (
                employee_id, branch_id, scheduled_shift_id, work_date,
                clock_in, clock_out, unpaid_break_minutes, crosses_midnight,
                actual_hours, source, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                employee_id,
                branch_id,
                scheduled_shift_id,
                d_str,
                ci,
                co,
                int(unpaid_break_minutes),
                crosses,
                actual_hrs,
                source,
                notes.strip(),
            ),
        )
        row = conn.execute(
            """
            SELECT ar.*, e.employee_code, e.full_name AS employee_name, b.name AS branch_name
            FROM attendance_records ar
            JOIN employees e ON e.id = ar.employee_id
            JOIN branches b ON b.id = ar.branch_id
            WHERE ar.id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()
    return dict(row)


def list_attendance_records(
    start_date: str | None = None,
    end_date: str | None = None,
    branch_id: int | None = None,
    employee_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if start_date:
        clauses.append("ar.work_date >= ?")
        params.append(parse_iso_date(start_date).isoformat())
    if end_date:
        clauses.append("ar.work_date <= ?")
        params.append(parse_iso_date(end_date).isoformat())
    if branch_id is not None:
        clauses.append("ar.branch_id = ?")
        params.append(branch_id)
    if employee_id is not None:
        clauses.append("ar.employee_id = ?")
        params.append(employee_id)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT ar.*, e.employee_code, e.full_name AS employee_name, e.employment_type,
                   b.name AS branch_name
            FROM attendance_records ar
            JOIN employees e ON e.id = ar.employee_id
            JOIN branches b ON b.id = ar.branch_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ar.work_date DESC, ar.clock_in DESC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def _normalize_time_cell(val: Any) -> str:
    if hasattr(val, "strftime"):
        return val.strftime("%H:%M")
    return parse_hhmm(str(val or "")).strftime("%H:%M")


def _normalize_date_cell(val: Any) -> str:
    if hasattr(val, "strftime"):
        return val.strftime("%Y-%m-%d")
    return parse_iso_date(str(val or "")).isoformat()


def import_attendance_from_file(
    file_or_path: Path | str | BinaryIO | BytesIO,
    filename: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Import attendance records from Excel (.xlsx) or CSV with strict row validation."""
    fname = filename.lower() if filename else (str(file_or_path).lower() if isinstance(file_or_path, (str, Path)) else "upload.xlsx")
    raw_rows: list[tuple[Any, ...]] = []

    if fname.endswith(".csv"):
        if isinstance(file_or_path, (str, Path)):
            text = Path(file_or_path).read_text(encoding="utf-8-sig")
        else:
            content = file_or_path.read()
            text = content.decode("utf-8-sig") if isinstance(content, bytes) else str(content)
        reader = csv.reader(StringIO(text))
        raw_rows = [tuple(r) for r in reader]
        source_label = "CSV Import"
    else:
        wb = openpyxl.load_workbook(file_or_path, data_only=True)
        ws = wb["Attendance"] if "Attendance" in wb.sheetnames else wb.active
        raw_rows = list(ws.iter_rows(values_only=True))
        source_label = "Excel Import"

    if not raw_rows:
        return {"imported_count": 0, "skipped_count": 0, "errors": [{"row": 1, "field": "File", "message": "Empty file."}]}

    headers = [str(h or "").strip().lower() for h in raw_rows[0]]
    col_idx = {h: i for i, h in enumerate(headers)}
    required = ["employee id", "date", "clock-in", "clock-out"]
    missing = [c for c in required if c not in col_idx]
    if missing:
        return {
            "imported_count": 0,
            "skipped_count": max(0, len(raw_rows) - 1),
            "errors": [{"row": 1, "field": "Headers", "message": f"Missing required columns: {', '.join(missing)}"}],
        }

    with get_connection(db_path) as conn:
        emp_map = {
            r["employee_code"].strip().upper(): (r["id"], r["assigned_branch_id"])
            for r in conn.execute("SELECT id, employee_code, assigned_branch_id FROM employees").fetchall()
        }
        branch_map = {
            r["name"].strip().lower(): r["id"]
            for r in conn.execute("SELECT id, name FROM branches").fetchall()
        }

    errors: list[dict[str, Any]] = []
    valid_records: list[dict[str, Any]] = []

    for row_num, raw_row in enumerate(raw_rows[1:], start=2):
        if all(c is None or str(c).strip() == "" for c in raw_row):
            continue

        def cell(name: str) -> Any:
            i = col_idx.get(name)
            return raw_row[i] if i is not None and i < len(raw_row) else None

        code = str(cell("employee id") or "").strip().upper()
        date_raw = cell("date")
        ci_raw = cell("clock-in")
        co_raw = cell("clock-out")
        brk_raw = cell("break duration") if "break duration" in col_idx else 0
        branch_raw = str(cell("branch") or "").strip() if "branch" in col_idx else ""

        row_errs: list[dict[str, Any]] = []
        emp_info = emp_map.get(code)
        if emp_info is None:
            row_errs.append({"row": row_num, "field": "Employee ID", "message": f"Unknown Employee ID '{code}'."})
            emp_id, default_branch_id = 0, 0
        else:
            emp_id, default_branch_id = emp_info

        branch_id = default_branch_id
        if branch_raw:
            b_lookup = branch_map.get(branch_raw.lower())
            if b_lookup is None:
                row_errs.append({"row": row_num, "field": "Branch", "message": f"Unknown branch '{branch_raw}'."})
            else:
                branch_id = b_lookup

        try:
            work_date_str = _normalize_date_cell(date_raw)
        except ValueError:
            work_date_str = ""
            row_errs.append({"row": row_num, "field": "Date", "message": f"Invalid date '{date_raw}'."})

        try:
            ci_str = _normalize_time_cell(ci_raw)
        except ValueError:
            ci_str = ""
            row_errs.append({"row": row_num, "field": "Clock-in", "message": f"Invalid time '{ci_raw}'."})

        try:
            co_str = _normalize_time_cell(co_raw)
        except ValueError:
            co_str = ""
            row_errs.append({"row": row_num, "field": "Clock-out", "message": f"Invalid time '{co_raw}'."})

        try:
            brk_mins = int(float(brk_raw or 0))
            if brk_mins < 0:
                raise ValueError()
        except (TypeError, ValueError):
            brk_mins = 0
            row_errs.append({"row": row_num, "field": "Break Duration", "message": f"Invalid break minutes '{brk_raw}'."})

        if row_errs:
            errors.extend(row_errs)
        else:
            valid_records.append(
                {
                    "employee_id": emp_id,
                    "branch_id": branch_id,
                    "work_date": work_date_str,
                    "clock_in": ci_str,
                    "clock_out": co_str,
                    "unpaid_break_minutes": brk_mins,
                    "source": source_label,
                }
            )

    imported = 0
    for rec in valid_records:
        record_attendance(db_path=db_path, **rec)
        imported += 1

    return {
        "imported_count": imported,
        "skipped_count": len(errors),
        "errors": errors,
    }
