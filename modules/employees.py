"""Employee registration, skills, search/filter, and Excel import for SHIFTWISE."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

import openpyxl

from database.db import get_connection, get_setting_float
from scheduling_engine.constraints import parse_iso_date

VALID_EMPLOYMENT_TYPES = ("Full-time", "Part-time", "Temporary")


def _default_hours_for_type(employment_type: str, db_path: Path | str | None = None) -> tuple[float, float]:
    if employment_type == "Full-time":
        return (
            get_setting_float("ft_default_target_hours", 40.0, db_path=db_path),
            get_setting_float("ft_default_max_hours", 45.0, db_path=db_path),
        )
    if employment_type == "Part-time":
        return (
            get_setting_float("pt_default_target_hours", 20.0, db_path=db_path),
            get_setting_float("pt_default_max_hours", 30.0, db_path=db_path),
        )
    return (
        get_setting_float("temp_default_target_hours", 16.0, db_path=db_path),
        get_setting_float("temp_default_max_hours", 36.0, db_path=db_path),
    )


def generate_next_employee_code(db_path: Path | str | None = None) -> str:
    """Generate the next sequential employee ID (SW-0001, SW-0002, ...)."""
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT employee_code FROM employees").fetchall()
    max_num = 0
    for row in rows:
        code = str(row["employee_code"] or "").strip().upper()
        if code.startswith("SW-") and code[3:].isdigit():
            max_num = max(max_num, int(code[3:]))
    return f"SW-{max_num + 1:04d}"


def _validate_employee_fields(
    full_name: str,
    employment_type: str,
    primary_position_id: int,
    assigned_branch_id: int,
    start_date: str,
    target_weekly_hours: float,
    max_weekly_hours: float,
    conn: Any,
) -> None:
    if not full_name or not str(full_name).strip():
        raise ValueError("Full name is required.")
    if employment_type not in VALID_EMPLOYMENT_TYPES:
        raise ValueError(f"Invalid employment type '{employment_type}'. Must be one of {VALID_EMPLOYMENT_TYPES}.")
    pos = conn.execute("SELECT id FROM positions WHERE id = ?", (primary_position_id,)).fetchone()
    if pos is None:
        raise ValueError(f"Invalid primary_position_id: {primary_position_id}.")
    br = conn.execute("SELECT id FROM branches WHERE id = ?", (assigned_branch_id,)).fetchone()
    if br is None:
        raise ValueError(f"Invalid assigned_branch_id: {assigned_branch_id}.")
    parse_iso_date(start_date)
    if target_weekly_hours < 0:
        raise ValueError("Target weekly hours cannot be negative.")
    if max_weekly_hours < target_weekly_hours:
        raise ValueError("Maximum weekly hours cannot be less than target weekly hours.")


def create_employee(
    full_name: str,
    employment_type: str,
    primary_position_id: int,
    assigned_branch_id: int,
    contact_number: str = "",
    start_date: str | None = None,
    is_active: bool = True,
    target_weekly_hours: float | None = None,
    max_weekly_hours: float | None = None,
    preferred_days: str = "",
    general_availability: str = "",
    hourly_rate_rm: float = 10.0,
    skill_position_ids: list[int] | None = None,
    employee_code: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Register a new employee, preventing duplicates and ensuring primary skill is linked."""
    clean_name = str(full_name).strip()
    clean_contact = str(contact_number or "").strip()
    eff_start = start_date or date.today().isoformat()
    def_target, def_max = _default_hours_for_type(employment_type, db_path=db_path)
    t_hrs = float(def_target if target_weekly_hours is None else target_weekly_hours)
    m_hrs = float(def_max if max_weekly_hours is None else max_weekly_hours)

    with get_connection(db_path) as conn:
        _validate_employee_fields(
            clean_name, employment_type, primary_position_id, assigned_branch_id, eff_start, t_hrs, m_hrs, conn
        )

        code = str(employee_code).strip().upper() if employee_code else generate_next_employee_code(db_path)
        if conn.execute("SELECT id FROM employees WHERE UPPER(employee_code) = ?", (code,)).fetchone():
            raise ValueError(f"Duplicate employee ID '{code}'.")

        # Prevent duplicate employee records by (full_name + branch) or (full_name + non-empty contact)
        if clean_contact:
            dup_contact = conn.execute(
                "SELECT employee_code FROM employees WHERE LOWER(TRIM(full_name)) = LOWER(?) AND TRIM(contact_number) = ?",
                (clean_name, clean_contact),
            ).fetchone()
            if dup_contact:
                raise ValueError(
                    f"Duplicate employee record: '{clean_name}' with contact '{clean_contact}' already exists ({dup_contact['employee_code']})."
                )
        dup_branch = conn.execute(
            "SELECT employee_code FROM employees WHERE LOWER(TRIM(full_name)) = LOWER(?) AND assigned_branch_id = ?",
            (clean_name, assigned_branch_id),
        ).fetchone()
        if dup_branch:
            raise ValueError(
                f"Duplicate employee record: '{clean_name}' already exists in this branch ({dup_branch['employee_code']})."
            )

        cur = conn.execute(
            """
            INSERT INTO employees (
                employee_code, full_name, contact_number, employment_type,
                primary_position_id, assigned_branch_id, start_date, is_active,
                target_weekly_hours, max_weekly_hours, preferred_days,
                general_availability, hourly_rate_rm
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                clean_name,
                clean_contact,
                employment_type,
                primary_position_id,
                assigned_branch_id,
                eff_start,
                1 if is_active else 0,
                t_hrs,
                m_hrs,
                str(preferred_days or "").strip(),
                str(general_availability or "").strip(),
                float(hourly_rate_rm),
            ),
        )
        emp_id = cur.lastrowid

        skills = set(skill_position_ids or [])
        skills.add(primary_position_id)
        for pos_id in sorted(skills):
            conn.execute(
                """
                INSERT OR IGNORE INTO employee_skills (employee_id, position_id, proficiency_level, is_primary)
                VALUES (?, ?, ?, ?)
                """,
                (emp_id, pos_id, "Qualified", 1 if pos_id == primary_position_id else 0),
            )

    return get_employee(emp_id, db_path=db_path)  # type: ignore[return-value]


def update_employee(
    employee_id: int,
    full_name: str,
    employment_type: str,
    primary_position_id: int,
    assigned_branch_id: int,
    contact_number: str = "",
    start_date: str | None = None,
    is_active: bool = True,
    target_weekly_hours: float = 40.0,
    max_weekly_hours: float = 45.0,
    preferred_days: str = "",
    general_availability: str = "",
    hourly_rate_rm: float = 10.0,
    skill_position_ids: list[int] | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Update an existing employee's details and qualified skills."""
    clean_name = str(full_name).strip()
    with get_connection(db_path) as conn:
        existing = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if existing is None:
            raise ValueError(f"Employee ID {employee_id} not found.")
        eff_start = start_date or existing["start_date"]
        _validate_employee_fields(
            clean_name,
            employment_type,
            primary_position_id,
            assigned_branch_id,
            eff_start,
            float(target_weekly_hours),
            float(max_weekly_hours),
            conn,
        )

        dup = conn.execute(
            """
            SELECT employee_code FROM employees
            WHERE LOWER(TRIM(full_name)) = LOWER(?) AND assigned_branch_id = ? AND id != ?
            """,
            (clean_name, assigned_branch_id, employee_id),
        ).fetchone()
        if dup:
            raise ValueError(f"Another employee named '{clean_name}' already exists at this branch ({dup['employee_code']}).")

        conn.execute(
            """
            UPDATE employees SET
                full_name = ?,
                contact_number = ?,
                employment_type = ?,
                primary_position_id = ?,
                assigned_branch_id = ?,
                start_date = ?,
                is_active = ?,
                target_weekly_hours = ?,
                max_weekly_hours = ?,
                preferred_days = ?,
                general_availability = ?,
                hourly_rate_rm = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                clean_name,
                str(contact_number or "").strip(),
                employment_type,
                primary_position_id,
                assigned_branch_id,
                eff_start,
                1 if is_active else 0,
                float(target_weekly_hours),
                float(max_weekly_hours),
                str(preferred_days or "").strip(),
                str(general_availability or "").strip(),
                float(hourly_rate_rm),
                employee_id,
            ),
        )

        if skill_position_ids is not None:
            skills = set(skill_position_ids)
            skills.add(primary_position_id)
            conn.execute("DELETE FROM employee_skills WHERE employee_id = ?", (employee_id,))
            for pos_id in sorted(skills):
                conn.execute(
                    """
                    INSERT INTO employee_skills (employee_id, position_id, proficiency_level, is_primary)
                    VALUES (?, ?, 'Qualified', ?)
                    """,
                    (employee_id, pos_id, 1 if pos_id == primary_position_id else 0),
                )
        else:
            # Ensure primary skill exists
            conn.execute(
                """
                INSERT OR IGNORE INTO employee_skills (employee_id, position_id, proficiency_level, is_primary)
                VALUES (?, ?, 'Qualified', 1)
                """,
                (employee_id, primary_position_id),
            )

    return get_employee(employee_id, db_path=db_path)  # type: ignore[return-value]


def set_employee_active(employee_id: int, is_active: bool, db_path: Path | str | None = None) -> dict[str, Any]:
    """Activate or deactivate an employee while preserving all historical schedules and attendance."""
    with get_connection(db_path) as conn:
        res = conn.execute(
            "UPDATE employees SET is_active = ?, updated_at = datetime('now') WHERE id = ?",
            (1 if is_active else 0, employee_id),
        )
        if res.rowcount == 0:
            raise ValueError(f"Employee ID {employee_id} not found.")
    return get_employee(employee_id, db_path=db_path)  # type: ignore[return-value]


def get_employee(employee_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Fetch a single employee joined with branch, primary position, and skills."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT e.*, b.name AS branch_name, b.branch_code, p.name AS position_name
            FROM employees e
            JOIN branches b ON b.id = e.assigned_branch_id
            JOIN positions p ON p.id = e.primary_position_id
            WHERE e.id = ?
            """,
            (employee_id,),
        ).fetchone()
        if row is None:
            return None
        skills = conn.execute(
            """
            SELECT es.position_id, p.name AS position_name, es.proficiency_level, es.is_primary
            FROM employee_skills es
            JOIN positions p ON p.id = es.position_id
            WHERE es.employee_id = ?
            ORDER BY es.is_primary DESC, p.name
            """,
            (employee_id,),
        ).fetchall()
    data = dict(row)
    data["skills"] = [dict(s) for s in skills]
    data["skill_position_ids"] = [s["position_id"] for s in skills]
    data["skill_names"] = [s["position_name"] for s in skills]
    return data


def get_employee_by_code(employee_code: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM employees WHERE UPPER(employee_code) = ?",
            (employee_code.strip().upper(),),
        ).fetchone()
    if row is None:
        return None
    return get_employee(row["id"], db_path=db_path)


def list_employees(
    branch_id: int | None = None,
    employment_type: str | None = None,
    active_only: bool | None = None,
    search: str = "",
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """List employees with optional branch, employment type, status, and text search filters."""
    clauses = ["1=1"]
    params: list[Any] = []
    if branch_id is not None:
        clauses.append("e.assigned_branch_id = ?")
        params.append(branch_id)
    if employment_type:
        clauses.append("e.employment_type = ?")
        params.append(employment_type)
    if active_only is True:
        clauses.append("e.is_active = 1")
    elif active_only is False:
        clauses.append("e.is_active = 0")
    if search and search.strip():
        q = f"%{search.strip().lower()}%"
        clauses.append("(LOWER(e.full_name) LIKE ? OR LOWER(e.employee_code) LIKE ? OR LOWER(p.name) LIKE ?)")
        params.extend([q, q, q])

    sql = f"""
        SELECT e.*, b.name AS branch_name, b.branch_code, p.name AS position_name
        FROM employees e
        JOIN branches b ON b.id = e.assigned_branch_id
        JOIN positions p ON p.id = e.primary_position_id
        WHERE {' AND '.join(clauses)}
        ORDER BY e.is_active DESC, e.employee_code
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        skill_rows = conn.execute(
            """
            SELECT es.employee_id, es.position_id, p.name AS position_name
            FROM employee_skills es
            JOIN positions p ON p.id = es.position_id
            """
        ).fetchall()

    skills_map: dict[int, list[tuple[int, str]]] = {}
    for sr in skill_rows:
        skills_map.setdefault(sr["employee_id"], []).append((sr["position_id"], sr["position_name"]))

    results: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        emp_skills = skills_map.get(r["id"], [])
        item["skill_position_ids"] = [s[0] for s in emp_skills]
        item["skill_names"] = [s[1] for s in emp_skills]
        results.append(item)
    return results


def get_employee_upcoming_schedule(
    employee_id: int,
    from_date: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve upcoming (or from_date onward) scheduled shifts for an employee."""
    ref_date = from_date or date.today().isoformat()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT ss.id, ss.shift_date, ss.shift_name, ss.shift_category,
                   ss.start_time, ss.end_time, ss.scheduled_hours, ss.status,
                   ss.is_replacement, b.name AS branch_name, p.name AS position_name,
                   s.status AS schedule_status
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            JOIN positions p ON p.id = ss.position_id
            WHERE ss.employee_id = ?
              AND ss.shift_date >= ?
              AND s.status != 'Archived'
              AND ss.status != 'Cancelled'
            ORDER BY ss.shift_date, ss.start_time
            """,
            (employee_id, ref_date),
        ).fetchall()
    return [dict(r) for r in rows]


def import_employees_from_excel(
    file_or_path: Path | str | BinaryIO | BytesIO,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Validate and import employees from an Excel (.xlsx) template.
    Never silently skips invalid rows: validates all rows first, records all errors,
    and returns {imported_count, skipped_count, errors, imported_codes}.
    """
    wb = openpyxl.load_workbook(file_or_path, data_only=True)
    ws = wb["Employees"] if "Employees" in wb.sheetnames else wb.active

    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return {"imported_count": 0, "skipped_count": 0, "errors": [{"row": 1, "field": "File", "message": "Workbook is empty."}], "imported_codes": []}

    headers = [str(h or "").strip().lower() for h in rows[0]]
    required_cols = ["name", "employment type", "position", "branch", "weekly hour target", "maximum hours", "employment status"]
    col_idx: dict[str, int] = {}
    for idx, h in enumerate(headers):
        col_idx[h] = idx

    # Support either "employee id" or "employee code"
    id_col = col_idx.get("employee id", col_idx.get("employee code"))
    missing_headers = [c for c in required_cols if c not in col_idx]
    if missing_headers:
        return {
            "imported_count": 0,
            "skipped_count": max(0, len(rows) - 1),
            "errors": [{"row": 1, "field": "Headers", "message": f"Missing required columns: {', '.join(missing_headers)}"}],
            "imported_codes": [],
        }

    with get_connection(db_path) as conn:
        branches_by_name = {r["name"].strip().lower(): r["id"] for r in conn.execute("SELECT id, name FROM branches").fetchall()}
        branches_by_code = {r["branch_code"].strip().lower(): r["id"] for r in conn.execute("SELECT id, branch_code FROM branches").fetchall()}
        positions_by_name = {r["name"].strip().lower(): r["id"] for r in conn.execute("SELECT id, name FROM positions").fetchall()}
        existing_codes = {r["employee_code"].strip().upper() for r in conn.execute("SELECT employee_code FROM employees").fetchall()}

    seen_codes_in_file: set[str] = set()
    errors: list[dict[str, Any]] = []
    valid_records: list[dict[str, Any]] = []

    for row_num, raw_row in enumerate(rows[1:], start=2):
        if all(cell is None or str(cell).strip() == "" for cell in raw_row):
            continue

        def cell(col_name: str) -> Any:
            i = col_idx.get(col_name)
            return raw_row[i] if i is not None and i < len(raw_row) else None

        emp_code_raw = str(raw_row[id_col]).strip().upper() if (id_col is not None and id_col < len(raw_row) and raw_row[id_col] is not None) else ""
        name = str(cell("name") or "").strip()
        emp_type = str(cell("employment type") or "").strip()
        pos_name = str(cell("position") or "").strip()
        branch_name = str(cell("branch") or "").strip()
        target_raw = cell("weekly hour target")
        max_raw = cell("maximum hours")
        status_raw = str(cell("employment status") or "").strip()
        contact_raw = str(cell("contact number") or "").strip() if "contact number" in col_idx else ""
        start_raw = cell("start date") if "start date" in col_idx else None

        row_errors: list[dict[str, Any]] = []
        if not name:
            row_errors.append({"row": row_num, "field": "Name", "message": "Employee Name is required."})
        if emp_code_raw:
            if emp_code_raw in existing_codes or emp_code_raw in seen_codes_in_file:
                row_errors.append({"row": row_num, "field": "Employee ID", "message": f"Duplicate Employee ID '{emp_code_raw}'."})
            seen_codes_in_file.add(emp_code_raw)

        if emp_type not in VALID_EMPLOYMENT_TYPES:
            row_errors.append({"row": row_num, "field": "Employment Type", "message": f"Invalid employment type '{emp_type}'."})

        pos_id = positions_by_name.get(pos_name.lower())
        if pos_id is None:
            row_errors.append({"row": row_num, "field": "Position", "message": f"Unknown position '{pos_name}'."})

        br_id = branches_by_name.get(branch_name.lower()) or branches_by_code.get(branch_name.lower())
        if br_id is None:
            row_errors.append({"row": row_num, "field": "Branch", "message": f"Unknown branch reference '{branch_name}'."})

        try:
            target_hrs = float(target_raw)
            if target_hrs < 0:
                raise ValueError()
        except (TypeError, ValueError):
            target_hrs = 0.0
            row_errors.append({"row": row_num, "field": "Weekly Hour Target", "message": f"Invalid number '{target_raw}'."})

        try:
            max_hrs = float(max_raw)
            if max_hrs < target_hrs:
                row_errors.append({"row": row_num, "field": "Maximum Hours", "message": "Maximum hours must be >= target hours."})
        except (TypeError, ValueError):
            max_hrs = 0.0
            row_errors.append({"row": row_num, "field": "Maximum Hours", "message": f"Invalid number '{max_raw}'."})

        if status_raw.lower() not in ("active", "inactive", "1", "0", "yes", "no"):
            row_errors.append({"row": row_num, "field": "Employment Status", "message": f"Invalid status '{status_raw}' (expected Active/Inactive)."})
        is_active = status_raw.lower() in ("active", "1", "yes")

        start_date_str = date.today().isoformat()
        if start_raw is not None and str(start_raw).strip() != "":
            try:
                if hasattr(start_raw, "strftime"):
                    start_date_str = start_raw.strftime("%Y-%m-%d")
                else:
                    start_date_str = parse_iso_date(str(start_raw)).isoformat()
            except ValueError:
                row_errors.append({"row": row_num, "field": "Start Date", "message": f"Invalid date '{start_raw}' (expected YYYY-MM-DD)."})

        if row_errors:
            errors.extend(row_errors)
        else:
            valid_records.append(
                {
                    "employee_code": emp_code_raw or None,
                    "full_name": name,
                    "contact_number": contact_raw,
                    "employment_type": emp_type,
                    "primary_position_id": pos_id,
                    "assigned_branch_id": br_id,
                    "start_date": start_date_str,
                    "is_active": is_active,
                    "target_weekly_hours": target_hrs,
                    "max_weekly_hours": max_hrs,
                }
            )

    imported_codes: list[str] = []
    for rec in valid_records:
        try:
            created = create_employee(db_path=db_path, **rec)
            imported_codes.append(created["employee_code"])
        except ValueError as exc:
            errors.append({"row": "Import", "field": rec["full_name"], "message": str(exc)})

    return {
        "imported_count": len(imported_codes),
        "skipped_count": len(errors),
        "errors": errors,
        "imported_codes": imported_codes,
    }
