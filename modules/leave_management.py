"""Leave and unavailability request management for SHIFTWISE."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from database.db import get_connection
from scheduling_engine.constraints import parse_iso_date

VALID_LEAVE_TYPES = (
    "Annual Leave",
    "Medical Leave",
    "Emergency Leave",
    "Unpaid Leave",
    "Other",
)


def submit_leave_request(
    employee_id: int,
    leave_type: str,
    start_date: str | date,
    end_date: str | date,
    reason: str = "",
    attachment_path: str = "",
    submitted_by: str = "Employee",
    auto_approve: bool = False,
    reviewed_by: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Submit a new leave request (Pending by default unless auto_approve=True)."""
    if leave_type not in VALID_LEAVE_TYPES:
        raise ValueError(f"Invalid leave type '{leave_type}'. Must be one of {VALID_LEAVE_TYPES}.")
    d_start = parse_iso_date(start_date)
    d_end = parse_iso_date(end_date)
    if d_end < d_start:
        raise ValueError("End date cannot be earlier than start date.")

    with get_connection(db_path) as conn:
        emp = conn.execute("SELECT id, full_name FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if emp is None:
            raise ValueError(f"Employee ID {employee_id} not found.")

        cur = conn.execute(
            """
            INSERT INTO leave_requests (
                employee_id, leave_type, start_date, end_date,
                reason, attachment_path, submitted_by, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending')
            """,
            (
                employee_id,
                leave_type,
                d_start.isoformat(),
                d_end.isoformat(),
                reason.strip(),
                attachment_path.strip(),
                submitted_by.strip(),
            ),
        )
        leave_id = cur.lastrowid

    if auto_approve:
        return review_leave_request(
            leave_id=leave_id,
            decision="Approved",
            reviewed_by=reviewed_by or submitted_by,
            review_notes="Auto-approved on submission",
            db_path=db_path,
        )

    return {"leave": get_leave_request(leave_id, db_path=db_path), "affected_shifts": []}


def get_leave_request(leave_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT lr.*, e.employee_code, e.full_name AS employee_name,
                   e.employment_type, b.name AS branch_name, e.assigned_branch_id AS branch_id
            FROM leave_requests lr
            JOIN employees e ON e.id = lr.employee_id
            JOIN branches b ON b.id = e.assigned_branch_id
            WHERE lr.id = ?
            """,
            (leave_id,),
        ).fetchone()
    return dict(row) if row else None


def list_leave_requests(
    branch_id: int | None = None,
    status: str | None = None,
    employee_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if branch_id is not None:
        clauses.append("e.assigned_branch_id = ?")
        params.append(branch_id)
    if status:
        clauses.append("lr.status = ?")
        params.append(status)
    if employee_id is not None:
        clauses.append("lr.employee_id = ?")
        params.append(employee_id)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT lr.*, e.employee_code, e.full_name AS employee_name,
                   e.employment_type, b.name AS branch_name, e.assigned_branch_id AS branch_id
            FROM leave_requests lr
            JOIN employees e ON e.id = lr.employee_id
            JOIN branches b ON b.id = e.assigned_branch_id
            WHERE {' AND '.join(clauses)}
            ORDER BY CASE lr.status WHEN 'Pending' THEN 0 WHEN 'Approved' THEN 1 ELSE 2 END,
                     lr.start_date DESC, lr.id DESC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def find_shifts_affected_by_leave(
    employee_id: int,
    start_date: str,
    end_date: str,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return active non-archived shifts for employee falling inclusively within [start_date, end_date]."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT ss.*, s.status AS schedule_status, s.week_start_date,
                   b.name AS branch_name, p.name AS position_name
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            JOIN positions p ON p.id = ss.position_id
            WHERE ss.employee_id = ?
              AND ss.shift_date BETWEEN ? AND ?
              AND ss.status IN ('Assigned', 'Replaced')
              AND s.status != 'Archived'
            ORDER BY ss.shift_date, ss.start_time
            """,
            (employee_id, start_date, end_date),
        ).fetchall()
    return [dict(r) for r in rows]


def review_leave_request(
    leave_id: int,
    decision: str,
    reviewed_by: str = "Manager",
    review_notes: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Approve or reject a leave request.
    If Approved:
      - Marks any scheduled shifts for the employee within [start_date, end_date] as 'Needs Replacement'
      - Preserves original_employee_id and logs 'Absence Flagged' in schedule_changes
      - Leaves pending requests harmless until explicitly approved.
    """
    if decision not in ("Approved", "Rejected", "Cancelled"):
        raise ValueError("Decision must be 'Approved', 'Rejected', or 'Cancelled'.")

    affected_shifts: list[dict[str, Any]] = []
    with get_connection(db_path) as conn:
        lv = conn.execute("SELECT * FROM leave_requests WHERE id = ?", (leave_id,)).fetchone()
        if lv is None:
            raise ValueError(f"Leave request {leave_id} not found.")

        conn.execute(
            """
            UPDATE leave_requests
            SET status = ?, reviewed_by = ?, reviewed_at = datetime('now'), review_notes = ?
            WHERE id = ?
            """,
            (decision, reviewed_by, review_notes.strip(), leave_id),
        )

        if decision == "Approved":
            rows = conn.execute(
                """
                SELECT ss.*, s.status AS schedule_status, b.name AS branch_name, p.name AS position_name
                FROM scheduled_shifts ss
                JOIN schedules s ON s.id = ss.schedule_id
                JOIN branches b ON b.id = ss.branch_id
                JOIN positions p ON p.id = ss.position_id
                WHERE ss.employee_id = ?
                  AND ss.shift_date BETWEEN ? AND ?
                  AND ss.status IN ('Assigned', 'Replaced')
                  AND s.status != 'Archived'
                ORDER BY ss.shift_date, ss.start_time
                """,
                (lv["employee_id"], lv["start_date"], lv["end_date"]),
            ).fetchall()

            for sr in rows:
                conn.execute(
                    """
                    UPDATE scheduled_shifts
                    SET original_employee_id = COALESCE(original_employee_id, employee_id),
                        employee_id = NULL,
                        status = 'Needs Replacement',
                        notes = ?
                    WHERE id = ?
                    """,
                    (f"Leave approved ({lv['leave_type']}): {lv['reason'] or 'Absence'}", sr["id"]),
                )
                conn.execute(
                    """
                    INSERT INTO schedule_changes (
                        schedule_id, scheduled_shift_id, change_type,
                        previous_employee_id, new_employee_id, reason, changed_by
                    ) VALUES (?, ?, 'Absence Flagged', ?, NULL, ?, ?)
                    """,
                    (
                        sr["schedule_id"],
                        sr["id"],
                        lv["employee_id"],
                        f"Approved {lv['leave_type']} ({lv['start_date']} to {lv['end_date']})",
                        reviewed_by,
                    ),
                )
                affected_shifts.append(dict(sr))

    return {
        "leave": get_leave_request(leave_id, db_path=db_path),
        "affected_shifts": affected_shifts,
    }


def get_pending_leave_risks(
    branch_id: int | None = None,
    week_start_date: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Identify published/approved/draft shifts that overlap with Pending leave requests (potential scheduling risks)."""
    clauses = ["lr.status = 'Pending'", "ss.status IN ('Assigned', 'Replaced')", "s.status != 'Archived'"]
    params: list[Any] = []
    if branch_id is not None:
        clauses.append("ss.branch_id = ?")
        params.append(branch_id)
    if week_start_date:
        clauses.append("s.week_start_date = ?")
        params.append(parse_iso_date(week_start_date).isoformat())

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT lr.id AS leave_id, lr.leave_type, lr.start_date, lr.end_date, lr.reason,
                   e.id AS employee_id, e.full_name AS employee_name, e.employee_code,
                   ss.id AS shift_id, ss.shift_date, ss.shift_name, ss.start_time, ss.end_time,
                   b.name AS branch_name, p.name AS position_name, s.status AS schedule_status
            FROM leave_requests lr
            JOIN employees e ON e.id = lr.employee_id
            JOIN scheduled_shifts ss ON ss.employee_id = lr.employee_id
                 AND ss.shift_date BETWEEN lr.start_date AND lr.end_date
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            JOIN positions p ON p.id = ss.position_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ss.shift_date, ss.start_time
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]
