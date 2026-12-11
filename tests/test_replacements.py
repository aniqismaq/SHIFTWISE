"""Emergency absence and shift replacement recommendation tests (all Section 9 cases)."""

from __future__ import annotations

from modules.availability import set_weekly_availability
from modules.branches import upsert_staffing_requirement
from modules.employees import create_employee
from modules.leave_management import submit_leave_request
from modules.replacements import (
    confirm_replacement,
    find_replacement_candidates,
    mark_shift_unfilled,
    record_emergency_absence,
)
from modules.scheduling import (
    generate_weekly_schedule,
    get_schedule_shifts,
    list_schedule_changes,
    publish_schedule,
)


def test_replacement_ranking_all_eligibility_cases(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]
    svc = base_setup["pos_svc"]["id"]

    # Scheduled employee who will call in emergency sick on Monday Morning
    emp_sick = create_employee("Staff A (Sick)", "Full-time", kit, b_a, target_weekly_hours=40, max_weekly_hours=45, db_path=db)
    set_weekly_availability(emp_sick["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 1: Best candidate (Available, qualified Kitchen, under target) -> Recommended
    c_best = create_employee("Staff B (Best)", "Part-time", kit, b_a, target_weekly_hours=20, max_weekly_hours=30, db_path=db)
    set_weekly_availability(c_best["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 2: Conditional (Available, qualified, target=0 so additional hours require review)
    c_cond = create_employee("Staff C (Conditional)", "Part-time", kit, b_a, target_weekly_hours=0, max_weekly_hours=20, db_path=db)
    set_weekly_availability(c_cond["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 3: Already scheduled on another Monday Morning shift -> Not Eligible
    c_sched = create_employee("Staff D (Scheduled)", "Full-time", svc, b_a, skill_position_ids=[svc, kit], db_path=db)
    set_weekly_availability(c_sched["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 4: Exceeds working hour limit (max=4h < 6h shift) -> Not Eligible
    c_cap = create_employee("Staff E (At Limit)", "Part-time", kit, b_a, target_weekly_hours=4, max_weekly_hours=4, db_path=db)
    set_weekly_availability(c_cap["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 5: Lacks required Kitchen skill -> Not Eligible
    c_noskill = create_employee("Staff F (No Skill)", "Full-time", svc, b_a, db_path=db)
    set_weekly_availability(c_noskill["id"], 0, "All Day", "Available", db_path=db)

    # Candidate 6: On approved leave on Monday -> Not Eligible
    c_leave = create_employee("Staff G (On Leave)", "Part-time", kit, b_a, db_path=db)
    set_weekly_availability(c_leave["id"], 0, "All Day", "Available", db_path=db)
    submit_leave_request(c_leave["id"], "Annual Leave", "2026-12-07", "2026-12-07", auto_approve=True, db_path=db)

    # Require 1 Kitchen + 1 Service on Monday Morning; restrict c_best/c_cond/c_cap/c_noskill on Monday during initial generation
    # so Staff A gets Mon Kitchen and Staff D gets Mon Service deterministically
    for emp_obj in (c_best, c_cond, c_cap, c_noskill):
        set_weekly_availability(emp_obj["id"], 0, "All Day", "Unavailable", db_path=db)

    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], svc, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    publish_schedule(gen["schedule_id"], db_path=db)

    # Now make c_best, c_cond, c_cap, c_noskill available on Monday for replacement evaluation
    for emp_obj in (c_best, c_cond, c_cap, c_noskill):
        set_weekly_availability(emp_obj["id"], 0, "All Day", "Available", db_path=db)

    mon_kit_shift = next(
        s for s in get_schedule_shifts(gen["schedule_id"], db_path=db)
        if s["shift_date"] == "2026-12-07" and s["position_id"] == kit
    )
    assert mon_kit_shift["employee_id"] == emp_sick["id"]

    # Record emergency absence
    abs_res = record_emergency_absence(mon_kit_shift["id"], reason="Sudden illness", reported_by="Daniel Tan", db_path=db)
    by_id = {c["employee_id"]: c for c in abs_res["candidates"]}

    assert by_id[c_best["id"]]["result"] == "Recommended"
    assert by_id[c_cond["id"]]["result"] == "Conditional"
    assert by_id[c_sched["id"]]["result"] == "Not Eligible"
    assert "Already scheduled" in by_id[c_sched["id"]]["reason"]
    assert by_id[c_cap["id"]]["result"] == "Not Eligible"
    assert "Exceeds weekly limit" in by_id[c_cap["id"]]["reason"]
    assert by_id[c_noskill["id"]]["result"] == "Not Eligible"
    assert "Lacks required skill" in by_id[c_noskill["id"]]["reason"]
    assert by_id[c_leave["id"]]["result"] == "Not Eligible"
    assert "approved leave" in by_id[c_leave["id"]]["reason"].lower()

    # Confirm replacement with Staff B -> audit trail preserved
    confirmed = confirm_replacement(
        mon_kit_shift["id"], c_best["id"], reason="Confirmed best candidate", approved_by="Daniel Tan", db_path=db
    )
    assert confirmed["employee_id"] == c_best["id"]
    assert confirmed["original_employee_id"] == emp_sick["id"]
    assert confirmed["status"] == "Replaced"
    assert confirmed["is_replacement"] == 1

    changes = list_schedule_changes(schedule_id=gen["schedule_id"], db_path=db)
    assert any(c["change_type"] == "Replacement" and c["new_employee_id"] == c_best["id"] for c in changes)


def test_no_eligible_candidate_and_reject_leave_unfilled(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    solo = create_employee("Only Staff", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(solo["id"], 0, "All Day", "Available", db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    publish_schedule(gen["schedule_id"], db_path=db)

    mon_shift = next(
        s for s in get_schedule_shifts(gen["schedule_id"], db_path=db) if s["shift_date"] == "2026-12-07"
    )
    abs_res = record_emergency_absence(mon_shift["id"], reason="Family emergency", db_path=db)
    eligible = [c for c in abs_res["candidates"] if c["result"] != "Not Eligible"]
    assert len(eligible) == 0

    unfilled = mark_shift_unfilled(mon_shift["id"], reason="Manager left shift unfilled", db_path=db)
    assert unfilled["status"] == "Unfilled"
    assert unfilled["employee_id"] is None
