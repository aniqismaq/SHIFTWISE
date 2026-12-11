"""Scheduling engine & business rule tests (all Section 9 scheduling cases)."""

from __future__ import annotations

import pytest

from modules.availability import set_date_availability, set_weekly_availability
from modules.branches import upsert_staffing_requirement
from modules.employees import create_employee, set_employee_active
from modules.leave_management import submit_leave_request
from modules.scheduling import (
    ScheduleOverwriteRequiredError,
    approve_schedule,
    generate_weekly_schedule,
    get_schedule_shifts,
    publish_schedule,
)
from scheduling_engine.constraints import calc_net_hours, intervals_conflict, shift_interval


def test_full_available_vs_unavailable_vs_not_specified(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    # Staff 1: fully available Monday
    e1 = create_employee("Staff Full", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(e1["id"], 0, "All Day", "Available", db_path=db)

    # Staff 2: marked Unavailable Monday
    e2 = create_employee("Staff Unavail", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(e2["id"], 0, "All Day", "Unavailable", db_path=db)

    # Staff 3: availability NOT specified at all (never auto-scheduled!)
    e3 = create_employee("Staff Unspecified", "Full-time", kit, b_a, db_path=db)

    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 2, 2, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    shifts = [s for s in get_schedule_shifts(gen["schedule_id"], db_path=db) if s["shift_date"] == "2026-12-07"]
    assigned_ids = {s["employee_id"] for s in shifts if s["employee_id"] is not None}

    assert e1["id"] in assigned_ids
    assert e2["id"] not in assigned_ids
    assert e3["id"] not in assigned_ids
    assert any(s["status"] == "Unfilled" for s in shifts)


def test_partial_availability_blocks_full_shift(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    # Shift is 08:00-14:00, employee only available 10:00-14:00 -> partially available -> NOT scheduled
    emp = create_employee("Partial Staff", "Part-time", kit, b_a, db_path=db)
    set_weekly_availability(emp["id"], 0, "Custom", "Available", "10:00", "14:00", db_path=db)

    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)
    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    mon_shifts = [s for s in get_schedule_shifts(gen["schedule_id"], db_path=db) if s["shift_date"] == "2026-12-07"]
    assert mon_shifts[0]["status"] == "Unfilled"
    assert "Partially available" in mon_shifts[0]["notes"]


def test_unqualified_position_and_inactive_excluded(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]
    svc = base_setup["pos_svc"]["id"]

    emp_kit = create_employee("Kitchen Only", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(emp_kit["id"], 0, "All Day", "Available", db_path=db)

    emp_inact = create_employee("Inactive Svc", "Full-time", svc, b_a, db_path=db)
    set_weekly_availability(emp_inact["id"], 0, "All Day", "Available", db_path=db)
    set_employee_active(emp_inact["id"], False, db_path=db)

    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], svc, "Weekday", 1, 1, db_path=db)
    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    mon_shifts = [s for s in get_schedule_shifts(gen["schedule_id"], db_path=db) if s["shift_date"] == "2026-12-07"]
    assert mon_shifts[0]["status"] == "Unfilled"


def test_overlapping_shifts_rest_period_and_overnight(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    # Verify overnight calculation 18:00 -> 01:00 minus 30m break = 6.5h
    assert calc_net_hours("18:00", "01:00", 30) == 6.5

    # Verify rest period violation between Late Closing (Mon 18:00 -> Tue 01:00) and Tue Morning (08:00-14:00)
    st1, en1 = shift_interval("2026-12-07", "18:00", "01:00", True)
    st2, en2 = shift_interval("2026-12-08", "08:00", "14:00", False)
    conflict, reason = intervals_conflict(st1, en1, st2, en2, min_rest_hours=11.0)
    assert conflict is True
    assert "Insufficient rest period" in reason

    emp = create_employee("Solo Worker", "Full-time", kit, b_a, target_weekly_hours=40, max_weekly_hours=45, db_path=db)
    for d in range(7):
        set_weekly_availability(emp["id"], d, "All Day", "Available", db_path=db)

    # Require Late Closing + Morning every weekday -> solo worker cannot work Late Closing Mon AND Morning Tue (7h gap < 11h)
    upsert_staffing_requirement(b_a, base_setup["tpl_late"]["id"], kit, "Weekday", 1, 1, db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    assigned = [s for s in get_schedule_shifts(gen["schedule_id"], db_path=db) if s["employee_id"] == emp["id"]]
    # Ensure no two assigned shifts violate overlap or 11h rest
    intervals = [shift_interval(s["shift_date"], s["start_time"], s["end_time"], bool(s["crosses_midnight"])) for s in assigned]
    for i in range(len(intervals)):
        for j in range(i + 1, len(intervals)):
            bad, _ = intervals_conflict(intervals[i][0], intervals[i][1], intervals[j][0], intervals[j][1], 11.0)
            assert not bad


def test_weekly_hour_limit_cross_branch_double_booking_and_pt_target(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    b_b = base_setup["branch_b"]["id"]
    kit = base_setup["pos_kit"]["id"]

    # Part-time staff with target 12h, max 12h (cannot exceed 12h even if 5 shifts needed)
    pt = create_employee("PT Capped", "Part-time", kit, b_a, target_weekly_hours=12, max_weekly_hours=12, db_path=db)
    for d in range(7):
        set_weekly_availability(pt["id"], d, "All Day", "Available", db_path=db)

    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)
    gen_a = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    pt_shifts = [s for s in get_schedule_shifts(gen_a["schedule_id"], db_path=db) if s["employee_id"] == pt["id"]]
    # Each Morning shift is 6h -> exactly 2 shifts = 12h (meets target, never exceeds 12h max)
    assert len(pt_shifts) == 2
    assert sum(s["scheduled_hours"] for s in pt_shifts) == 12.0

    # Cross-branch check: if PT Capped is already at 12h in Branch A, Branch B with cross-branch=True cannot schedule them
    upsert_staffing_requirement(b_b, base_setup["tpl_b2_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)
    gen_b = generate_weekly_schedule(b_b, "2026-12-07", allow_cross_branch=True, db_path=db)
    b_assigned = [s for s in get_schedule_shifts(gen_b["schedule_id"], db_path=db) if s["employee_id"] == pt["id"]]
    assert len(b_assigned) == 0


def test_regeneration_confirmation_gate_protects_published_schedule(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]
    emp = create_employee("Aiman", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(emp["id"], 0, "All Day", "Available", db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen1 = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    approve_schedule(gen1["schedule_id"], db_path=db)
    publish_schedule(gen1["schedule_id"], db_path=db)

    with pytest.raises(ScheduleOverwriteRequiredError):
        generate_weekly_schedule(b_a, "2026-12-07", confirm_overwrite=False, db_path=db)

    gen2 = generate_weekly_schedule(b_a, "2026-12-07", confirm_overwrite=True, db_path=db)
    assert gen2["version"] == 2
