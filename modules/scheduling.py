"""Schedule generation orchestration, approval, publication, manual edits, and roster queries."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from database.db import (
    get_connection,
    get_setting_bool,
    get_setting_float,
    get_setting_int,
)
from modules.availability import get_availability_rules_map
from modules.branches import get_branch, get_staffing_requirements
from scheduling_engine.constraints import (
    EmployeeSpec,
    ExistingShiftSpan,
    LeaveSpan,
    ShiftSlot,
    calc_net_hours,
    parse_iso_date,
)
from scheduling_engine.optimizer import OptimizationResult, optimize_weekly_schedule
from scheduling_engine.validation import validate_single_assignment


class ScheduleOverwriteRequiredError(RuntimeError):
    """Raised when attempting to regenerate over an Approved or Published schedule without confirmation."""


DAY_SHORT_MAP = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _parse_operating_days(op_days: str) -> set[int]:
    result: set[int] = set()
    for part in str(op_days or "").split(","):
        key = part.strip().lower()[:3]
        if key in DAY_SHORT_MAP:
            result.add(DAY_SHORT_MAP[key])
    return result if result else set(range(7))


def _parse_preferred_days(pref: str) -> tuple[int, ...]:
    days: list[int] = []
    for part in str(pref or "").split(","):
        key = part.strip().lower()[:3]
        if key in DAY_SHORT_MAP:
            days.append(DAY_SHORT_MAP[key])
    return tuple(days)


def _load_employee_specs(conn: Any) -> list[EmployeeSpec]:
    emp_rows = conn.execute("SELECT * FROM employees").fetchall()
    skill_rows = conn.execute("SELECT employee_id, position_id FROM employee_skills").fetchall()
    skills_map: dict[int, set[int]] = defaultdict(set)
    for sr in skill_rows:
        skills_map[sr["employee_id"]].add(sr["position_id"])

    specs: list[EmployeeSpec] = []
    for e in emp_rows:
        s_ids = skills_map.get(e["id"], set())
        s_ids.add(e["primary_position_id"])
        specs.append(
            EmployeeSpec(
                id=e["id"],
                employee_code=e["employee_code"],
                full_name=e["full_name"],
                employment_type=e["employment_type"],
                primary_position_id=e["primary_position_id"],
                assigned_branch_id=e["assigned_branch_id"],
                is_active=bool(e["is_active"]),
                target_weekly_hours=float(e["target_weekly_hours"]),
                max_weekly_hours=float(e["max_weekly_hours"]),
                preferred_days=_parse_preferred_days(e["preferred_days"]),
                skill_position_ids=frozenset(s_ids),
            )
        )
    return specs


def _load_leaves_map(conn: Any, week_start: date) -> dict[int, list[LeaveSpan]]:
    week_end = (week_start + timedelta(days=6)).isoformat()
    rows = conn.execute(
        """
        SELECT employee_id, start_date, end_date, status, leave_type
        FROM leave_requests
        WHERE status IN ('Approved', 'Pending')
          AND end_date >= ? AND start_date <= ?
        """,
        (week_start.isoformat(), week_end),
    ).fetchall()
    result: dict[int, list[LeaveSpan]] = defaultdict(list)
    for r in rows:
        result[r["employee_id"]].append(
            LeaveSpan(
                employee_id=r["employee_id"],
                start_date=r["start_date"],
                end_date=r["end_date"],
                status=r["status"],
                leave_type=r["leave_type"],
            )
        )
    return result


def _load_locked_shifts_map(
    conn: Any,
    target_branch_id: int,
    week_start: date,
) -> dict[int, list[ExistingShiftSpan]]:
    """
    Load active shifts from:
    1. Other branches in the target week (prevents cross-branch double booking and enforces weekly max hours).
    2. Previous day (Sunday before week_start) across all branches (enforces min rest period for Monday morning).
    3. Next week Monday (enforces min rest period after Sunday late closing).
    """
    prev_day = (week_start - timedelta(days=1)).isoformat()
    week_end = (week_start + timedelta(days=6)).isoformat()
    next_day = (week_start + timedelta(days=7)).isoformat()

    rows = conn.execute(
        """
        SELECT ss.id, ss.employee_id, ss.branch_id, ss.shift_date,
               ss.start_time, ss.end_time, ss.crosses_midnight, ss.scheduled_hours, ss.schedule_id
        FROM scheduled_shifts ss
        JOIN schedules s ON s.id = ss.schedule_id
        WHERE ss.employee_id IS NOT NULL
          AND ss.status IN ('Assigned', 'Replaced')
          AND s.status IN ('Draft', 'Approved', 'Published')
          AND (
                (ss.branch_id != ? AND ss.shift_date BETWEEN ? AND ?)
                OR ss.shift_date = ?
                OR ss.shift_date = ?
          )
        """,
        (target_branch_id, week_start.isoformat(), week_end, prev_day, next_day),
    ).fetchall()

    result: dict[int, list[ExistingShiftSpan]] = defaultdict(list)
    for r in rows:
        result[r["employee_id"]].append(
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
    return result


def _build_shift_slots(
    branch_id: int,
    week_start: date,
    db_path: Path | str | None = None,
) -> list[ShiftSlot]:
    branch = get_branch(branch_id, db_path=db_path)
    if branch is None:
        raise ValueError(f"Branch ID {branch_id} not found.")
    operating_dows = _parse_operating_days(branch["operating_days"])
    reqs = get_staffing_requirements(branch_id, week_start_date=week_start.isoformat(), db_path=db_path)

    slots: list[ShiftSlot] = []
    slot_idx = 0
    for day_offset in range(7):
        d = week_start + timedelta(days=day_offset)
        dow = d.weekday()
        if dow not in operating_dows:
            continue
        day_type = "Weekend" if dow >= 5 else "Weekday"
        for r in reqs:
            if r["day_type"] != day_type:
                continue
            count = int(r["min_staff"])
            net_hours = calc_net_hours(
                r["start_time"], r["end_time"], int(r["unpaid_break_minutes"]), bool(r["crosses_midnight"])
            )
            dur_mins = int(round(net_hours * 60))
            for _ in range(count):
                slots.append(
                    ShiftSlot(
                        slot_idx=slot_idx,
                        branch_id=branch_id,
                        shift_date=d.isoformat(),
                        day_of_week=dow,
                        shift_template_id=r["shift_template_id"],
                        shift_name=r["shift_name"],
                        shift_category=r["shift_category"],
                        position_id=r["position_id"],
                        position_name=r["position_name"],
                        start_time=r["start_time"],
                        end_time=r["end_time"],
                        unpaid_break_minutes=int(r["unpaid_break_minutes"]),
                        crosses_midnight=bool(r["crosses_midnight"]),
                        scheduled_hours=net_hours,
                        duration_minutes=dur_mins,
                    )
                )
                slot_idx += 1
    return slots


def generate_weekly_schedule(
    branch_id: int,
    week_start_date: str | date,
    generated_by: str = "Manager",
    allow_cross_branch: bool | None = None,
    confirm_overwrite: bool = False,
    time_limit_seconds: float | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Generate a weekly schedule for a branch using OR-Tools CP-SAT and persist as Draft.
    Refuses to overwrite an existing Approved/Published schedule unless confirm_overwrite=True.
    """
    wk_start = parse_iso_date(week_start_date)
    wk_str = wk_start.isoformat()

    min_rest = get_setting_float("min_rest_hours", 11.0, db_path=db_path)
    max_consec = get_setting_int("max_consecutive_days", 6, db_path=db_path)
    cross_branch = (
        get_setting_bool("allow_cross_branch_default", False, db_path=db_path)
        if allow_cross_branch is None
        else bool(allow_cross_branch)
    )
    t_limit = (
        get_setting_float("solver_time_limit_seconds", 10.0, db_path=db_path)
        if time_limit_seconds is None
        else float(time_limit_seconds)
    )
    warn_pct = get_setting_float("hour_limit_warning_pct", 90.0, db_path=db_path)

    with get_connection(db_path) as conn:
        existing = conn.execute(
            """
            SELECT * FROM schedules
            WHERE branch_id = ? AND week_start_date = ? AND status != 'Archived'
            ORDER BY version DESC LIMIT 1
            """,
            (branch_id, wk_str),
        ).fetchone()

        if existing and existing["status"] in ("Approved", "Published") and not confirm_overwrite:
            raise ScheduleOverwriteRequiredError(
                f"A {existing['status']} schedule (v{existing['version']}) already exists for {wk_str}. "
                "Confirmation is required before regenerating."
            )

        next_version = (existing["version"] + 1) if existing else 1
        was_protected = bool(existing and existing["status"] in ("Approved", "Published"))

        slots = _build_shift_slots(branch_id, wk_start, db_path=db_path)
        employees = _load_employee_specs(conn)
        avail_map = get_availability_rules_map(db_path=db_path)
        leaves_map = _load_leaves_map(conn, wk_start)
        locked_map = _load_locked_shifts_map(conn, branch_id, wk_start)

        opt_result: OptimizationResult = optimize_weekly_schedule(
            branch_id=branch_id,
            week_start_date=wk_str,
            slots=slots,
            employees=employees,
            availability_by_emp=avail_map,
            leaves_by_emp=leaves_map,
            locked_shifts_by_emp=locked_map,
            min_rest_hours=min_rest,
            max_consecutive_days=max_consec,
            allow_cross_branch=cross_branch,
            time_limit_seconds=t_limit,
            hour_warning_pct=warn_pct,
        )

        # Archive prior non-archived schedules for this branch & week
        if existing:
            conn.execute(
                "UPDATE schedules SET status = 'Archived' WHERE branch_id = ? AND week_start_date = ? AND status != 'Archived'",
                (branch_id, wk_str),
            )

        cur = conn.execute(
            """
            INSERT INTO schedules (
                branch_id, week_start_date, version, status, generated_by,
                solver_status, solve_time_ms, notes
            ) VALUES (?, ?, ?, 'Draft', ?, ?, ?, ?)
            """,
            (
                branch_id,
                wk_str,
                next_version,
                generated_by,
                opt_result.solver_status,
                opt_result.solve_time_ms,
                f"Filled {opt_result.filled_count}/{opt_result.total_required_slots} slots",
            ),
        )
        schedule_id = cur.lastrowid

        for a in opt_result.assigned_shifts:
            s = a.slot
            conn.execute(
                """
                INSERT INTO scheduled_shifts (
                    schedule_id, branch_id, shift_date, shift_template_id, shift_name,
                    shift_category, position_id, employee_id, original_employee_id,
                    start_time, end_time, unpaid_break_minutes, crosses_midnight,
                    scheduled_hours, status, is_replacement, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Assigned', 0, ?)
                """,
                (
                    schedule_id,
                    s.branch_id,
                    s.shift_date,
                    s.shift_template_id,
                    s.shift_name,
                    s.shift_category,
                    s.position_id,
                    a.employee_id,
                    a.employee_id,
                    s.start_time,
                    s.end_time,
                    s.unpaid_break_minutes,
                    1 if s.crosses_midnight else 0,
                    s.scheduled_hours,
                    "Preferred shift" if a.is_preferred else ("Cross-branch" if a.is_cross_branch else ""),
                ),
            )

        for u in opt_result.unfilled_slots:
            s = u.slot
            conn.execute(
                """
                INSERT INTO scheduled_shifts (
                    schedule_id, branch_id, shift_date, shift_template_id, shift_name,
                    shift_category, position_id, employee_id, original_employee_id,
                    start_time, end_time, unpaid_break_minutes, crosses_midnight,
                    scheduled_hours, status, is_replacement, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, 'Unfilled', 0, ?)
                """,
                (
                    schedule_id,
                    s.branch_id,
                    s.shift_date,
                    s.shift_template_id,
                    s.shift_name,
                    s.shift_category,
                    s.position_id,
                    s.start_time,
                    s.end_time,
                    s.unpaid_break_minutes,
                    1 if s.crosses_midnight else 0,
                    s.scheduled_hours,
                    u.reason_summary,
                ),
            )

        change_type = "Regenerated" if existing else "Generated"
        reason_text = (
            f"Regenerated over prior {existing['status']} v{existing['version']}"
            if was_protected and existing
            else f"Generated v{next_version} ({opt_result.filled_count}/{opt_result.total_required_slots} filled)"
        )
        conn.execute(
            """
            INSERT INTO schedule_changes (schedule_id, change_type, reason, changed_by)
            VALUES (?, ?, ?, ?)
            """,
            (schedule_id, change_type, reason_text, generated_by),
        )

    return {
        "schedule_id": schedule_id,
        "version": next_version,
        "result": opt_result,
    }


def get_active_schedule(
    branch_id: int,
    week_start_date: str | date,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    wk_str = parse_iso_date(week_start_date).isoformat()
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT s.*, b.name AS branch_name
            FROM schedules s
            JOIN branches b ON b.id = s.branch_id
            WHERE s.branch_id = ? AND s.week_start_date = ? AND s.status != 'Archived'
            ORDER BY s.version DESC LIMIT 1
            """,
            (branch_id, wk_str),
        ).fetchone()
    return dict(row) if row else None


def get_schedule_shifts(
    schedule_id: int,
    employee_id: int | None = None,
    employment_type: str | None = None,
    position_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["ss.schedule_id = ?"]
    params: list[Any] = [schedule_id]
    if employee_id is not None:
        clauses.append("ss.employee_id = ?")
        params.append(employee_id)
    if employment_type:
        clauses.append("e.employment_type = ?")
        params.append(employment_type)
    if position_id is not None:
        clauses.append("ss.position_id = ?")
        params.append(position_id)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT ss.*, p.name AS position_name, b.name AS branch_name,
                   e.employee_code, e.full_name AS employee_name, e.employment_type,
                   oe.full_name AS original_employee_name
            FROM scheduled_shifts ss
            JOIN positions p ON p.id = ss.position_id
            JOIN branches b ON b.id = ss.branch_id
            LEFT JOIN employees e ON e.id = ss.employee_id
            LEFT JOIN employees oe ON oe.id = ss.original_employee_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ss.shift_date, ss.start_time, p.name, ss.id
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def update_scheduled_shift(
    shift_id: int,
    new_employee_id: int | None,
    reason: str = "Manual roster adjustment",
    changed_by: str = "Manager",
    allow_cross_branch: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Manually assign, reassign, or unassign a shift after verifying hard constraints."""
    min_rest = get_setting_float("min_rest_hours", 11.0, db_path=db_path)
    with get_connection(db_path) as conn:
        sh = conn.execute(
            """
            SELECT ss.*, p.name AS position_name, s.week_start_date
            FROM scheduled_shifts ss
            JOIN positions p ON p.id = ss.position_id
            JOIN schedules s ON s.id = ss.schedule_id
            WHERE ss.id = ?
            """,
            (shift_id,),
        ).fetchone()
        if sh is None:
            raise ValueError(f"Shift ID {shift_id} not found.")

        prev_emp_id = sh["employee_id"]
        if new_employee_id is None:
            conn.execute(
                "UPDATE scheduled_shifts SET employee_id = NULL, status = 'Unfilled', notes = ? WHERE id = ?",
                (reason, shift_id),
            )
        else:
            specs = {e.id: e for e in _load_employee_specs(conn)}
            emp = specs.get(new_employee_id)
            if emp is None:
                raise ValueError(f"Employee ID {new_employee_id} not found.")

            avail_map = get_availability_rules_map([new_employee_id], db_path=db_path)
            wk_start = parse_iso_date(sh["week_start_date"])
            leaves_map = _load_leaves_map(conn, wk_start)

            # All other active shifts of this employee in the week (+ adjacent days)
            wk_prev = (wk_start - timedelta(days=1)).isoformat()
            wk_next = (wk_start + timedelta(days=7)).isoformat()
            other_rows = conn.execute(
                """
                SELECT ss.id, ss.employee_id, ss.branch_id, ss.shift_date, ss.start_time,
                       ss.end_time, ss.crosses_midnight, ss.scheduled_hours, ss.schedule_id
                FROM scheduled_shifts ss
                JOIN schedules s ON s.id = ss.schedule_id
                WHERE ss.employee_id = ?
                  AND ss.id != ?
                  AND ss.status IN ('Assigned', 'Replaced')
                  AND s.status IN ('Draft', 'Approved', 'Published')
                  AND ss.shift_date BETWEEN ? AND ?
                """,
                (new_employee_id, shift_id, wk_prev, wk_next),
            ).fetchall()
            other_shifts = [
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
                for r in other_rows
            ]

            slot = ShiftSlot(
                slot_idx=0,
                branch_id=sh["branch_id"],
                shift_date=sh["shift_date"],
                day_of_week=parse_iso_date(sh["shift_date"]).weekday(),
                shift_template_id=sh["shift_template_id"],
                shift_name=sh["shift_name"],
                shift_category=sh["shift_category"],
                position_id=sh["position_id"],
                position_name=sh["position_name"],
                start_time=sh["start_time"],
                end_time=sh["end_time"],
                unpaid_break_minutes=sh["unpaid_break_minutes"],
                crosses_midnight=bool(sh["crosses_midnight"]),
                scheduled_hours=float(sh["scheduled_hours"]),
                duration_minutes=int(round(float(sh["scheduled_hours"]) * 60)),
            )

            # Filter other shifts strictly inside target week for weekly hours check, keep adjacent for rest check
            week_end_str = (wk_start + timedelta(days=6)).isoformat()
            week_other = [o for o in other_shifts if wk_start.isoformat() <= o.shift_date <= week_end_str]
            adj_only = [o for o in other_shifts if o not in week_other]
            ok, err_msg = validate_single_assignment(
                emp=emp,
                slot=slot,
                avail_rules=avail_map.get(new_employee_id, []),
                leaves=leaves_map.get(new_employee_id, []),
                other_shifts=week_other + adj_only,
                min_rest_hours=min_rest,
                allow_cross_branch=allow_cross_branch,
            )
            if not ok:
                raise ValueError(f"Cannot assign {emp.full_name}: {err_msg}")

            conn.execute(
                """
                UPDATE scheduled_shifts
                SET employee_id = ?,
                    original_employee_id = COALESCE(original_employee_id, ?),
                    status = 'Assigned',
                    notes = ?
                WHERE id = ?
                """,
                (new_employee_id, new_employee_id, reason, shift_id),
            )

        conn.execute(
            """
            INSERT INTO schedule_changes (
                schedule_id, scheduled_shift_id, change_type, previous_employee_id, new_employee_id, reason, changed_by
            ) VALUES (?, ?, 'Manual Edit', ?, ?, ?, ?)
            """,
            (sh["schedule_id"], shift_id, prev_emp_id, new_employee_id, reason, changed_by),
        )
        updated = conn.execute("SELECT * FROM scheduled_shifts WHERE id = ?", (shift_id,)).fetchone()
    return dict(updated)


def approve_schedule(
    schedule_id: int,
    approved_by: str = "Manager",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        if row is None:
            raise ValueError(f"Schedule ID {schedule_id} not found.")
        conn.execute(
            """
            UPDATE schedules SET status = 'Approved', approved_at = datetime('now'), approved_by = ?
            WHERE id = ?
            """,
            (approved_by, schedule_id),
        )
        conn.execute(
            """
            INSERT INTO schedule_changes (schedule_id, change_type, reason, changed_by)
            VALUES (?, 'Approved', 'Schedule approved by manager', ?)
            """,
            (schedule_id, approved_by),
        )
        updated = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    return dict(updated)


def publish_schedule(
    schedule_id: int,
    published_by: str = "Manager",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        if row is None:
            raise ValueError(f"Schedule ID {schedule_id} not found.")
        conn.execute(
            """
            UPDATE schedules SET
                status = 'Published',
                approved_at = COALESCE(approved_at, datetime('now')),
                approved_by = COALESCE(approved_by, ?),
                published_at = datetime('now'),
                published_by = ?
            WHERE id = ?
            """,
            (published_by, published_by, schedule_id),
        )
        conn.execute(
            """
            INSERT INTO schedule_changes (schedule_id, change_type, reason, changed_by)
            VALUES (?, 'Published', 'Schedule published to staff', ?)
            """,
            (schedule_id, published_by),
        )
        updated = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    return dict(updated)


def list_schedule_history(
    branch_id: int | None = None,
    limit: int = 25,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clause = "WHERE s.branch_id = ?" if branch_id is not None else ""
    params: list[Any] = [branch_id] if branch_id is not None else []
    params.append(limit)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT s.*, b.name AS branch_name,
                   (SELECT COUNT(*) FROM scheduled_shifts ss WHERE ss.schedule_id = s.id AND ss.status IN ('Assigned','Replaced')) AS assigned_count,
                   (SELECT COUNT(*) FROM scheduled_shifts ss WHERE ss.schedule_id = s.id AND ss.status IN ('Unfilled','Needs Replacement')) AS open_count,
                   (SELECT MAX(sc.changed_at) FROM schedule_changes sc WHERE sc.schedule_id = s.id) AS last_changed_at
            FROM schedules s
            JOIN branches b ON b.id = s.branch_id
            {clause}
            ORDER BY s.week_start_date DESC, s.version DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def list_schedule_changes(
    schedule_id: int | None = None,
    branch_id: int | None = None,
    limit: int = 100,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if schedule_id is not None:
        clauses.append("sc.schedule_id = ?")
        params.append(schedule_id)
    if branch_id is not None:
        clauses.append("s.branch_id = ?")
        params.append(branch_id)
    params.append(limit)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT sc.*, s.week_start_date, b.name AS branch_name,
                   ss.shift_date, ss.shift_name,
                   pe.full_name AS previous_employee_name,
                   ne.full_name AS new_employee_name
            FROM schedule_changes sc
            JOIN schedules s ON s.id = sc.schedule_id
            JOIN branches b ON b.id = s.branch_id
            LEFT JOIN scheduled_shifts ss ON ss.id = sc.scheduled_shift_id
            LEFT JOIN employees pe ON pe.id = sc.previous_employee_id
            LEFT JOIN employees ne ON ne.id = sc.new_employee_id
            WHERE {' AND '.join(clauses)}
            ORDER BY sc.changed_at DESC, sc.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]
