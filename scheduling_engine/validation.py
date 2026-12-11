"""Schedule validation and availability-vs-published conflict detection."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from database.db import get_connection, get_setting_bool, get_setting_float
from scheduling_engine.constraints import (
    AvailabilityRule,
    EmployeeSpec,
    ExistingShiftSpan,
    LeaveSpan,
    ShiftSlot,
    check_hard_eligibility,
    evaluate_availability,
    intervals_conflict,
    shift_interval,
)


@dataclass
class ValidationReport:
    is_valid: bool
    hard_violations: list[str]
    warnings: list[str]


def validate_single_assignment(
    emp: EmployeeSpec,
    slot: ShiftSlot,
    avail_rules: list[AvailabilityRule],
    leaves: list[LeaveSpan],
    other_shifts: list[ExistingShiftSpan],
    min_rest_hours: float = 11.0,
    allow_cross_branch: bool = False,
) -> tuple[bool, str]:
    """Validate assigning `emp` to `slot` against all hard constraints."""
    current_hours = sum(s.scheduled_hours for s in other_shifts)
    ok, _, reason = check_hard_eligibility(
        emp=emp,
        slot=slot,
        avail_rules=avail_rules,
        leaves=leaves,
        locked_shifts=other_shifts,
        min_rest_hours=min_rest_hours,
        allow_cross_branch=allow_cross_branch,
        current_locked_hours=current_hours,
    )
    return ok, reason


def validate_schedule_assignments(
    assignments: list[tuple[EmployeeSpec, ShiftSlot]],
    avail_by_emp: dict[int, list[AvailabilityRule]],
    leaves_by_emp: dict[int, list[LeaveSpan]],
    external_shifts_by_emp: dict[int, list[ExistingShiftSpan]],
    min_rest_hours: float = 11.0,
    allow_cross_branch: bool = False,
    hour_warning_pct: float = 90.0,
) -> ValidationReport:
    """Validate a complete list of (employee, slot) pairs."""
    violations: list[str] = []
    warnings: list[str] = []
    grouped: dict[int, list[ShiftSlot]] = defaultdict(list)

    for emp, slot in assignments:
        grouped[emp.id].append(slot)
        if not emp.is_active:
            violations.append(f"{emp.full_name} is inactive (assigned {slot.shift_date} {slot.shift_name}).")
        if slot.position_id not in emp.skill_position_ids:
            violations.append(f"{emp.full_name} lacks skill for {slot.position_name} on {slot.shift_date}.")
        if not allow_cross_branch and emp.assigned_branch_id != slot.branch_id:
            violations.append(f"{emp.full_name} belongs to another branch ({slot.shift_date}).")

        avail_ok, _, avail_reason = evaluate_availability(
            avail_by_emp.get(emp.id, []),
            slot.shift_date,
            slot.start_time,
            slot.end_time,
            slot.shift_category,
            slot.crosses_midnight,
        )
        if not avail_ok:
            violations.append(f"{emp.full_name} on {slot.shift_date} ({slot.shift_name}): {avail_reason}.")

        for lv in leaves_by_emp.get(emp.id, []):
            if lv.status == "Approved" and lv.start_date <= slot.shift_date <= lv.end_date:
                violations.append(f"{emp.full_name} has approved {lv.leave_type} on {slot.shift_date}.")
            elif lv.status == "Pending" and lv.start_date <= slot.shift_date <= lv.end_date:
                warnings.append(f"{emp.full_name} has pending {lv.leave_type} overlapping {slot.shift_date}.")

    # Check overlaps, rest periods, and weekly hour limits per employee
    emp_lookup = {emp.id: emp for emp, _ in assignments}
    for emp_id, emp_slots in grouped.items():
        emp = emp_lookup[emp_id]
        ext = external_shifts_by_emp.get(emp_id, [])
        all_spans: list[tuple[str, str, str, bool, float]] = [
            (s.shift_date, s.start_time, s.end_time, s.crosses_midnight, s.scheduled_hours)
            for s in emp_slots
        ] + [
            (ex.shift_date, ex.start_time, ex.end_time, ex.crosses_midnight, ex.scheduled_hours)
            for ex in ext
        ]

        total_hours = sum(x[4] for x in all_spans)
        if total_hours > emp.max_weekly_hours + 1e-6:
            violations.append(
                f"{emp.full_name} total hours {total_hours:.1f}h exceed max limit {emp.max_weekly_hours:.1f}h."
            )
        elif emp.max_weekly_hours > 0 and (total_hours / emp.max_weekly_hours) * 100.0 >= hour_warning_pct:
            warnings.append(
                f"{emp.full_name} is approaching weekly limit ({total_hours:.1f}h / {emp.max_weekly_hours:.1f}h)."
            )

        intervals = [shift_interval(d, st, en, cm) for d, st, en, cm, _ in all_spans]
        for i in range(len(intervals)):
            for j in range(i + 1, len(intervals)):
                conflict, reason = intervals_conflict(
                    intervals[i][0], intervals[i][1], intervals[j][0], intervals[j][1], min_rest_hours
                )
                if conflict:
                    violations.append(f"{emp.full_name}: {reason} ({all_spans[i][0]} vs {all_spans[j][0]}).")

    return ValidationReport(is_valid=(len(violations) == 0), hard_violations=violations, warnings=warnings)


def detect_availability_conflicts(
    employee_id: int,
    db_path: Path | str | None = None,
) -> list[dict]:
    """
    Compare an employee's current availability against Approved/Published shifts.
    Flags conflicts without altering the published schedule.
    """
    with get_connection(db_path) as conn:
        avail_rows = conn.execute(
            """
            SELECT employee_id, day_of_week, specific_date, shift_period, available_from, available_until, status
            FROM employee_availability
            WHERE employee_id = ?
            """,
            (employee_id,),
        ).fetchall()
        rules = [
            AvailabilityRule(
                employee_id=r["employee_id"],
                day_of_week=r["day_of_week"],
                specific_date=r["specific_date"],
                shift_period=r["shift_period"],
                available_from=r["available_from"],
                available_until=r["available_until"],
                status=r["status"],
            )
            for r in avail_rows
        ]

        shift_rows = conn.execute(
            """
            SELECT ss.id AS shift_id, ss.schedule_id, ss.shift_date, ss.shift_name, ss.shift_category,
                   ss.start_time, ss.end_time, ss.crosses_midnight, ss.branch_id,
                   b.name AS branch_name, s.status AS schedule_status
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            WHERE ss.employee_id = ?
              AND ss.status IN ('Assigned', 'Replaced')
              AND s.status IN ('Approved', 'Published')
            ORDER BY ss.shift_date, ss.start_time
            """,
            (employee_id,),
        ).fetchall()

        conflicts: list[dict] = []
        for sr in shift_rows:
            ok, _, reason = evaluate_availability(
                rules,
                sr["shift_date"],
                sr["start_time"],
                sr["end_time"],
                sr["shift_category"],
                bool(sr["crosses_midnight"]),
            )
            if not ok:
                conflicts.append(
                    {
                        "shift_id": sr["shift_id"],
                        "schedule_id": sr["schedule_id"],
                        "shift_date": sr["shift_date"],
                        "shift_name": sr["shift_name"],
                        "branch_name": sr["branch_name"],
                        "schedule_status": sr["schedule_status"],
                        "reason": reason,
                    }
                )
                # Avoid duplicate audit entries for the exact same shift & reason
                existing_log = conn.execute(
                    """
                    SELECT id FROM schedule_changes
                    WHERE scheduled_shift_id = ? AND change_type = 'Availability Conflict' AND reason = ?
                    """,
                    (sr["shift_id"], reason),
                ).fetchone()
                if existing_log is None:
                    conn.execute(
                        """
                        INSERT INTO schedule_changes
                            (schedule_id, scheduled_shift_id, change_type, previous_employee_id, new_employee_id, reason, changed_by)
                        VALUES (?, ?, 'Availability Conflict', ?, ?, ?, 'Availability Update')
                        """,
                        (sr["schedule_id"], sr["shift_id"], employee_id, employee_id, reason),
                    )
        return conflicts
