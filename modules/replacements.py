"""Emergency absence registration and ranked shift replacement recommendations."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from database.db import get_connection, get_setting_float
from modules.availability import get_availability_rules_map
from modules.leave_management import submit_leave_request
from scheduling_engine.constraints import (
    ExistingShiftSpan,
    LeaveSpan,
    ShiftSlot,
    evaluate_availability,
    has_approved_leave,
    intervals_conflict,
    parse_iso_date,
    shift_interval,
)


def list_shifts_needing_replacement(
    branch_id: int | None = None,
    include_unfilled: bool = True,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    statuses = "('Needs Replacement', 'Unfilled')" if include_unfilled else "('Needs Replacement')"
    clause = "AND ss.branch_id = ?" if branch_id is not None else ""
    params: list[Any] = [branch_id] if branch_id is not None else []
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT ss.*, b.name AS branch_name, p.name AS position_name,
                   s.week_start_date, s.status AS schedule_status,
                   oe.full_name AS original_employee_name, oe.employee_code AS original_employee_code
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            JOIN positions p ON p.id = ss.position_id
            LEFT JOIN employees oe ON oe.id = ss.original_employee_id
            WHERE ss.status IN {statuses}
              AND s.status != 'Archived'
              {clause}
            ORDER BY CASE ss.status WHEN 'Needs Replacement' THEN 0 ELSE 1 END, ss.shift_date, ss.start_time
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def record_emergency_absence(
    shift_id: int,
    reason: str = "Emergency absence reported",
    reported_by: str = "Manager",
    leave_type: str = "Emergency Leave",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Record an emergency absence for the employee currently assigned to `shift_id`,
    mark the shift as 'Needs Replacement', log the change, and return ranked candidates.
    """
    with get_connection(db_path) as conn:
        sh = conn.execute("SELECT * FROM scheduled_shifts WHERE id = ?", (shift_id,)).fetchone()
        if sh is None:
            raise ValueError(f"Shift ID {shift_id} not found.")
        emp_id = sh["employee_id"] or sh["original_employee_id"]
        if emp_id is None:
            raise ValueError("This shift currently has no assigned employee to mark absent.")

    # Auto-approving emergency leave flags this shift (and any same-day shifts for this employee)
    leave_res = submit_leave_request(
        employee_id=emp_id,
        leave_type=leave_type,
        start_date=sh["shift_date"],
        end_date=sh["shift_date"],
        reason=reason,
        submitted_by=reported_by,
        auto_approve=True,
        reviewed_by=reported_by,
        db_path=db_path,
    )
    candidates = find_replacement_candidates(shift_id, db_path=db_path)
    return {
        "leave": leave_res["leave"],
        "affected_shifts": leave_res["affected_shifts"],
        "candidates": candidates,
    }


def find_replacement_candidates(
    shift_id: int,
    include_cross_branch: bool = True,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """
    Evaluate all active employees for replacing `shift_id` across all 10 business rules.
    Returns candidates ranked with category: 'Recommended', 'Conditional', or 'Not Eligible'.
    """
    min_rest = get_setting_float("min_rest_hours", 11.0, db_path=db_path)

    with get_connection(db_path) as conn:
        sh = conn.execute(
            """
            SELECT ss.*, s.week_start_date, b.name AS branch_name, p.name AS position_name
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            JOIN positions p ON p.id = ss.position_id
            WHERE ss.id = ?
            """,
            (shift_id,),
        ).fetchone()
        if sh is None:
            raise ValueError(f"Shift ID {shift_id} not found.")

        emp_rows = conn.execute(
            """
            SELECT e.*, b.name AS branch_name, p.name AS position_name
            FROM employees e
            JOIN branches b ON b.id = e.assigned_branch_id
            JOIN positions p ON p.id = e.primary_position_id
            WHERE e.is_active = 1
            ORDER BY e.full_name
            """
        ).fetchall()

        skill_rows = conn.execute("SELECT employee_id, position_id FROM employee_skills").fetchall()
        skills_map: dict[int, set[int]] = {}
        for sr in skill_rows:
            skills_map.setdefault(sr["employee_id"], set()).add(sr["position_id"])

        wk_start = parse_iso_date(sh["week_start_date"])
        wk_end_str = (wk_start + timedelta(days=6)).isoformat()
        adj_prev = (wk_start - timedelta(days=1)).isoformat()
        adj_next = (wk_start + timedelta(days=7)).isoformat()

        leave_rows = conn.execute(
            """
            SELECT employee_id, start_date, end_date, status, leave_type
            FROM leave_requests
            WHERE status IN ('Approved', 'Pending') AND start_date <= ? AND end_date >= ?
            """,
            (sh["shift_date"], sh["shift_date"]),
        ).fetchall()
        leaves_map: dict[int, list[LeaveSpan]] = {}
        for lr in leave_rows:
            leaves_map.setdefault(lr["employee_id"], []).append(
                LeaveSpan(lr["employee_id"], lr["start_date"], lr["end_date"], lr["status"], lr["leave_type"])
            )

        shift_rows = conn.execute(
            """
            SELECT ss.id, ss.employee_id, ss.branch_id, ss.shift_date, ss.start_time,
                   ss.end_time, ss.crosses_midnight, ss.scheduled_hours, ss.schedule_id
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            WHERE ss.employee_id IS NOT NULL
              AND ss.id != ?
              AND ss.status IN ('Assigned', 'Replaced')
              AND s.status != 'Archived'
              AND ss.shift_date BETWEEN ? AND ?
            """,
            (shift_id, adj_prev, adj_next),
        ).fetchall()
        shifts_by_emp: dict[int, list[ExistingShiftSpan]] = {}
        for r in shift_rows:
            shifts_by_emp.setdefault(r["employee_id"], []).append(
                ExistingShiftSpan(
                    shift_id=r["id"],
                    employee_id=r["employee_id"],
                    branch_id=r["branch_id"],
                    shift_date=r["shift_date"],
                    start_time=r["start_time"],
                    end_time=r["end_time"],
                    crosses_midnight=bool(r["crosses_midnight"]),
                    scheduled_hours=float(r["scheduled_hours"]),
                    schedule_id=r["schedule_id"],
                )
            )

    avail_map = get_availability_rules_map(db_path=db_path)
    slot_start, slot_end = shift_interval(
        sh["shift_date"], sh["start_time"], sh["end_time"], bool(sh["crosses_midnight"])
    )
    shift_hrs = float(sh["scheduled_hours"])

    candidates: list[dict[str, Any]] = []
    for e in emp_rows:
        emp_id = e["id"]
        if sh["original_employee_id"] and emp_id == sh["original_employee_id"] and sh["status"] == "Needs Replacement":
            # Exclude the absent original employee if on leave
            pass

        emp_skills = skills_map.get(emp_id, set()) | {e["primary_position_id"]}
        emp_shifts = shifts_by_emp.get(emp_id, [])
        week_hours = round(
            sum(s.scheduled_hours for s in emp_shifts if wk_start.isoformat() <= s.shift_date <= wk_end_str),
            2,
        )
        projected_hours = round(week_hours + shift_hrs, 2)
        remaining_max = round(float(e["max_weekly_hours"]) - week_hours, 2)

        result_label = "Recommended"
        reason_parts: list[str] = []
        score = 100.0

        # 1. Approved leave check
        on_leave, leave_msg = has_approved_leave(leaves_map.get(emp_id, []), sh["shift_date"])
        if on_leave:
            result_label = "Not Eligible"
            reason_parts.append(leave_msg)

        # 2. Skill / position qualification
        if result_label != "Not Eligible" and sh["position_id"] not in emp_skills:
            result_label = "Not Eligible"
            reason_parts.append(f"Lacks required skill ({sh['position_name']})")

        # 3. Conflicting shift / overlap / rest period
        if result_label != "Not Eligible":
            for ex in emp_shifts:
                ex_start, ex_end = shift_interval(ex.shift_date, ex.start_time, ex.end_time, ex.crosses_midnight)
                conflict, conflict_msg = intervals_conflict(slot_start, slot_end, ex_start, ex_end, min_rest)
                if conflict:
                    result_label = "Not Eligible"
                    reason_parts.append("Already scheduled" if "Overlaps" in conflict_msg else conflict_msg)
                    break

        # 4. Maximum weekly hours limit
        if result_label != "Not Eligible" and projected_hours > float(e["max_weekly_hours"]) + 1e-6:
            result_label = "Not Eligible"
            reason_parts.append(
                f"Exceeds weekly limit ({projected_hours:.1f}h > {e['max_weekly_hours']:.1f}h max)"
            )

        # 5. Availability check
        is_pref = False
        if result_label != "Not Eligible":
            avail_ok, is_pref, avail_reason = evaluate_availability(
                avail_map.get(emp_id, []),
                sh["shift_date"],
                sh["start_time"],
                sh["end_time"],
                sh["shift_category"],
                bool(sh["crosses_midnight"]),
            )
            if not avail_ok:
                result_label = "Not Eligible"
                reason_parts.append(avail_reason)

        # 6. Branch check
        same_branch = e["assigned_branch_id"] == sh["branch_id"]
        if result_label != "Not Eligible" and not same_branch:
            if not include_cross_branch:
                result_label = "Not Eligible"
                reason_parts.append(f"Assigned to {e['branch_name']}")
            else:
                result_label = "Conditional"
                reason_parts.append(f"Cross-branch transfer from {e['branch_name']}")
                score -= 25.0

        # 7. Additional hours beyond target (Conditional review)
        if result_label != "Not Eligible" and projected_hours > float(e["target_weekly_hours"]) + 1e-6:
            result_label = "Conditional"
            extra = projected_hours - float(e["target_weekly_hours"])
            reason_parts.append(f"Available, but +{extra:.1f}h additional hours require review")
            score -= 15.0

        # 8. Pending leave warning
        if result_label != "Not Eligible":
            if any(lv.status == "Pending" for lv in leaves_map.get(emp_id, [])):
                result_label = "Conditional"
                reason_parts.append("Has pending leave request on this date")
                score -= 20.0

        # Ranking score adjustments for Recommended / Conditional
        if result_label != "Not Eligible":
            if is_pref:
                score += 20.0
            if e["employment_type"] == "Part-time" and week_hours < float(e["target_weekly_hours"]):
                score += 15.0  # Helps PT staff reach agreed hours
            elif e["employment_type"] == "Temporary":
                score += 8.0
            score += max(0.0, remaining_max) * 0.5
            if not reason_parts:
                reason_parts.append("Available and qualified" + (" (Preferred shift)" if is_pref else ""))
        else:
            score = -1.0

        candidates.append(
            {
                "employee_id": emp_id,
                "employee_code": e["employee_code"],
                "full_name": e["full_name"],
                "employment_type": e["employment_type"],
                "branch_name": e["branch_name"],
                "same_branch": same_branch,
                "primary_position": e["position_name"],
                "current_weekly_hours": week_hours,
                "projected_weekly_hours": projected_hours,
                "target_weekly_hours": float(e["target_weekly_hours"]),
                "max_weekly_hours": float(e["max_weekly_hours"]),
                "result": result_label,
                "reason": "; ".join(reason_parts),
                "score": round(score, 2),
            }
        )

    order_rank = {"Recommended": 0, "Conditional": 1, "Not Eligible": 2}
    candidates.sort(key=lambda c: (order_rank[c["result"]], -c["score"], c["current_weekly_hours"], c["full_name"]))
    return candidates


def confirm_replacement(
    shift_id: int,
    replacement_employee_id: int,
    reason: str = "Approved shift replacement",
    approved_by: str = "Manager",
    allow_cross_branch: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Confirm a replacement employee for a shift:
      - Re-verifies hard eligibility
      - Preserves original_employee_id
      - Updates status to 'Replaced' and is_replacement = 1
      - Logs 'Replacement' in schedule_changes
    """
    candidates = find_replacement_candidates(shift_id, include_cross_branch=allow_cross_branch, db_path=db_path)
    match = next((c for c in candidates if c["employee_id"] == replacement_employee_id), None)
    if match is None:
        raise ValueError(f"Employee ID {replacement_employee_id} not found or inactive.")
    if match["result"] == "Not Eligible":
        raise ValueError(f"Cannot assign {match['full_name']}: {match['reason']}")

    with get_connection(db_path) as conn:
        sh = conn.execute("SELECT * FROM scheduled_shifts WHERE id = ?", (shift_id,)).fetchone()
        if sh is None:
            raise ValueError(f"Shift ID {shift_id} not found.")
        prev_emp_id = sh["employee_id"] or sh["original_employee_id"]

        conn.execute(
            """
            UPDATE scheduled_shifts
            SET original_employee_id = COALESCE(original_employee_id, ?),
                employee_id = ?,
                status = 'Replaced',
                is_replacement = 1,
                notes = ?
            WHERE id = ?
            """,
            (prev_emp_id, replacement_employee_id, reason.strip(), shift_id),
        )
        conn.execute(
            """
            INSERT INTO schedule_changes (
                schedule_id, scheduled_shift_id, change_type,
                previous_employee_id, new_employee_id, reason, changed_by
            ) VALUES (?, ?, 'Replacement', ?, ?, ?, ?)
            """,
            (sh["schedule_id"], shift_id, prev_emp_id, replacement_employee_id, reason.strip(), approved_by),
        )
        updated = conn.execute(
            """
            SELECT ss.*, e.full_name AS employee_name, oe.full_name AS original_employee_name
            FROM scheduled_shifts ss
            LEFT JOIN employees e ON e.id = ss.employee_id
            LEFT JOIN employees oe ON oe.id = ss.original_employee_id
            WHERE ss.id = ?
            """,
            (shift_id,),
        ).fetchone()
    return dict(updated)


def mark_shift_unfilled(
    shift_id: int,
    reason: str = "No suitable replacement available / suggestions rejected",
    changed_by: str = "Manager",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Leave a shift unfilled after rejecting replacement suggestions."""
    with get_connection(db_path) as conn:
        sh = conn.execute("SELECT * FROM scheduled_shifts WHERE id = ?", (shift_id,)).fetchone()
        if sh is None:
            raise ValueError(f"Shift ID {shift_id} not found.")
        prev_emp_id = sh["employee_id"] or sh["original_employee_id"]

        conn.execute(
            """
            UPDATE scheduled_shifts
            SET employee_id = NULL,
                status = 'Unfilled',
                is_replacement = 0,
                notes = ?
            WHERE id = ?
            """,
            (reason.strip(), shift_id),
        )
        conn.execute(
            """
            INSERT INTO schedule_changes (
                schedule_id, scheduled_shift_id, change_type,
                previous_employee_id, new_employee_id, reason, changed_by
            ) VALUES (?, ?, 'Marked Unfilled', ?, NULL, ?, ?)
            """,
            (sh["schedule_id"], shift_id, prev_emp_id, reason.strip(), changed_by),
        )
        updated = conn.execute("SELECT * FROM scheduled_shifts WHERE id = ?", (shift_id,)).fetchone()
    return dict(updated)
