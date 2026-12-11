"""Working hours, additional hours, potential overtime, and approval tracking."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from database.db import get_connection, get_setting_float
from scheduling_engine.constraints import parse_iso_date


def _ot_threshold_for_type(emp_type: str, db_path: Path | str | None = None) -> float:
    if emp_type == "Full-time":
        return get_setting_float("weekly_ot_threshold_ft", 45.0, db_path=db_path)
    if emp_type == "Part-time":
        return get_setting_float("weekly_ot_threshold_pt", 30.0, db_path=db_path)
    return get_setting_float("weekly_ot_threshold_temp", 36.0, db_path=db_path)


def calculate_working_hours(
    period_start: str | date,
    period_end: str | date,
    branch_id: int | None = None,
    employment_type: str | None = None,
    include_inactive_with_records: bool = True,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """
    Calculate per-employee scheduled vs actual hours, normal hours, additional hours,
    potential overtime, approved overtime, and part-time target tracking for [period_start, period_end].
    """
    d_start = parse_iso_date(period_start)
    d_end = parse_iso_date(period_end)
    if d_end < d_start:
        raise ValueError("period_end must be >= period_start.")
    p_start = d_start.isoformat()
    p_end = d_end.isoformat()
    num_weeks = max(1.0, ((d_end - d_start).days + 1) / 7.0)

    daily_normal_limit = get_setting_float("daily_normal_hours", 8.0, db_path=db_path)
    warn_pct = get_setting_float("hour_limit_warning_pct", 90.0, db_path=db_path)

    with get_connection(db_path) as conn:
        clauses = ["1=1"]
        params: list[Any] = []
        if branch_id is not None:
            clauses.append("e.assigned_branch_id = ?")
            params.append(branch_id)
        if employment_type:
            clauses.append("e.employment_type = ?")
            params.append(employment_type)

        emp_rows = conn.execute(
            f"""
            SELECT e.*, b.name AS branch_name, p.name AS position_name
            FROM employees e
            JOIN branches b ON b.id = e.assigned_branch_id
            JOIN positions p ON p.id = e.primary_position_id
            WHERE {' AND '.join(clauses)}
            ORDER BY e.employee_code
            """,
            params,
        ).fetchall()

        sched_rows = conn.execute(
            """
            SELECT ss.employee_id, ss.shift_date, ss.scheduled_hours
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            WHERE ss.employee_id IS NOT NULL
              AND ss.status IN ('Assigned', 'Replaced')
              AND s.status != 'Archived'
              AND ss.shift_date BETWEEN ? AND ?
            """,
            (p_start, p_end),
        ).fetchall()

        att_rows = conn.execute(
            """
            SELECT employee_id, work_date, actual_hours
            FROM attendance_records
            WHERE work_date BETWEEN ? AND ?
            """,
            (p_start, p_end),
        ).fetchall()

        ot_rows = conn.execute(
            """
            SELECT * FROM overtime_records
            WHERE period_start = ? AND period_end = ?
            """,
            (p_start, p_end),
        ).fetchall()

    sched_by_emp: dict[int, float] = defaultdict(float)
    for sr in sched_rows:
        sched_by_emp[sr["employee_id"]] += float(sr["scheduled_hours"])

    att_total_by_emp: dict[int, float] = defaultdict(float)
    att_daily_by_emp: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for ar in att_rows:
        att_total_by_emp[ar["employee_id"]] += float(ar["actual_hours"])
        att_daily_by_emp[ar["employee_id"]][ar["work_date"]] += float(ar["actual_hours"])

    ot_by_emp = {r["employee_id"]: dict(r) for r in ot_rows}

    results: list[dict[str, Any]] = []
    for e in emp_rows:
        emp_id = e["id"]
        sched_hrs = round(sched_by_emp.get(emp_id, 0.0), 2)
        actual_hrs = round(att_total_by_emp.get(emp_id, 0.0), 2)

        # Retain deactivated staff only if they have historical hours in this period
        if not e["is_active"] and (not include_inactive_with_records or (sched_hrs == 0 and actual_hrs == 0)):
            continue

        # Effective worked hours uses actual attendance if recorded, otherwise scheduled hours for planning review
        has_actual = emp_id in att_total_by_emp
        effective_hrs = actual_hrs if has_actual else sched_hrs

        period_target = round(float(e["target_weekly_hours"]) * num_weeks, 2)
        period_max = round(float(e["max_weekly_hours"]) * num_weeks, 2)
        ot_threshold = round(_ot_threshold_for_type(e["employment_type"], db_path=db_path) * num_weeks, 2)

        # Daily excess beyond daily_normal_hours (e.g., 8h/day)
        daily_excess = 0.0
        if has_actual:
            for _, day_hrs in att_daily_by_emp[emp_id].items():
                if day_hrs > daily_normal_limit:
                    daily_excess += day_hrs - daily_normal_limit
        daily_excess = round(daily_excess, 2)

        weekly_excess_over_ot = round(max(0.0, effective_hrs - ot_threshold), 2)
        potential_ot = round(max(weekly_excess_over_ot, daily_excess if effective_hrs > period_target else 0.0), 2)
        additional_hours = round(max(0.0, effective_hrs - period_target), 2)
        normal_hours = round(max(0.0, effective_hrs - potential_ot), 2)

        ot_rec = ot_by_emp.get(emp_id)
        approved_ot = round(float(ot_rec["approved_overtime_hours"]), 2) if ot_rec and ot_rec["status"] == "Approved" else 0.0
        ot_status = ot_rec["status"] if ot_rec else ("Pending Review" if potential_ot > 0 else "No Overtime")

        remaining_target = round(max(0.0, period_target - effective_hrs), 2)
        limit_warning = period_max > 0 and (effective_hrs / period_max) * 100.0 >= warn_pct
        review_required = additional_hours > 0 or potential_ot > 0 or limit_warning

        results.append(
            {
                "employee_id": emp_id,
                "employee_code": e["employee_code"],
                "full_name": e["full_name"],
                "employment_type": e["employment_type"],
                "is_active": bool(e["is_active"]),
                "branch_id": e["assigned_branch_id"],
                "branch_name": e["branch_name"],
                "position_name": e["position_name"],
                "hourly_rate_rm": float(e["hourly_rate_rm"]),
                "target_hours": period_target,
                "max_hours": period_max,
                "ot_threshold_hours": ot_threshold,
                "scheduled_hours": sched_hrs,
                "actual_hours": actual_hrs,
                "has_actual_attendance": has_actual,
                "effective_hours": effective_hrs,
                "normal_hours": normal_hours,
                "additional_hours": additional_hours,
                "potential_overtime_hours": potential_ot,
                "approved_overtime_hours": approved_ot,
                "overtime_status": ot_status,
                "remaining_target_hours": remaining_target,
                "limit_warning": limit_warning,
                "review_required": review_required,
            }
        )
    return results


def get_monthly_working_hours(
    year: int,
    month: int,
    branch_id: int | None = None,
    employment_type: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Calculate monthly cumulative working hours for a calendar month."""
    _, last_day = calendar.monthrange(year, month)
    m_start = date(year, month, 1)
    m_end = date(year, month, last_day)
    return calculate_working_hours(
        period_start=m_start,
        period_end=m_end,
        branch_id=branch_id,
        employment_type=employment_type,
        db_path=db_path,
    )


def review_overtime(
    employee_id: int,
    period_start: str | date,
    period_end: str | date,
    approved_overtime_hours: float,
    status: str,
    reviewed_by: str = "Manager",
    overtime_rate_multiplier: float | None = None,
    notes: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Approve or reject potential overtime hours for review (does not process payroll)."""
    if status not in ("Approved", "Rejected", "Pending Review"):
        raise ValueError("Overtime review status must be 'Approved', 'Rejected', or 'Pending Review'.")
    p_start = parse_iso_date(period_start).isoformat()
    p_end = parse_iso_date(period_end).isoformat()

    summaries = calculate_working_hours(p_start, p_end, db_path=db_path)
    emp_sum = next((s for s in summaries if s["employee_id"] == employee_id), None)
    if emp_sum is None:
        raise ValueError(f"Employee ID {employee_id} not found.")

    rate_mult = (
        get_setting_float("ot_rate_normal", 1.5, db_path=db_path)
        if overtime_rate_multiplier is None
        else float(overtime_rate_multiplier)
    )
    app_hrs = round(max(0.0, float(approved_overtime_hours)), 2) if status == "Approved" else 0.0

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO overtime_records (
                employee_id, branch_id, period_start, period_end,
                scheduled_hours, actual_hours, normal_hours, additional_hours,
                potential_overtime_hours, approved_overtime_hours,
                overtime_rate_multiplier, status, reviewed_by, reviewed_at, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), ?)
            ON CONFLICT(employee_id, period_start, period_end) DO UPDATE SET
                scheduled_hours = excluded.scheduled_hours,
                actual_hours = excluded.actual_hours,
                normal_hours = excluded.normal_hours,
                additional_hours = excluded.additional_hours,
                potential_overtime_hours = excluded.potential_overtime_hours,
                approved_overtime_hours = excluded.approved_overtime_hours,
                overtime_rate_multiplier = excluded.overtime_rate_multiplier,
                status = excluded.status,
                reviewed_by = excluded.reviewed_by,
                reviewed_at = datetime('now'),
                notes = excluded.notes
            """,
            (
                employee_id,
                emp_sum["branch_id"],
                p_start,
                p_end,
                emp_sum["scheduled_hours"],
                emp_sum["actual_hours"],
                emp_sum["normal_hours"],
                emp_sum["additional_hours"],
                emp_sum["potential_overtime_hours"],
                app_hrs,
                rate_mult,
                status,
                reviewed_by,
                notes.strip(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM overtime_records WHERE employee_id = ? AND period_start = ? AND period_end = ?",
            (employee_id, p_start, p_end),
        ).fetchone()
    return dict(row)
