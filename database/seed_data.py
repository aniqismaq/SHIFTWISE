"""Idempotent synthetic Malaysian restaurant dataset seeder for SHIFTWISE."""

from __future__ import annotations

import csv
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.db import DEFAULT_DB_PATH, get_connection, init_db
from modules.attendance import record_attendance
from modules.availability import set_weekly_availability
from modules.branches import (
    create_branch,
    create_position,
    create_shift_template,
    upsert_staffing_requirement,
)
from modules.employees import create_employee
from modules.leave_management import submit_leave_request
from modules.replacements import record_emergency_absence
from modules.reporting import generate_import_templates
from modules.scheduling import generate_weekly_schedule, publish_schedule


def current_week_monday(ref_date: date | None = None) -> date:
    d = ref_date or date.today()
    return d - timedelta(days=d.weekday())


def seed_all(db_path: Path | str | None = None, reset: bool = False) -> dict[str, Any]:
    """
    Initialize and populate the SHIFTWISE database with synthetic data for
    'Rasa Nusantara Kitchen' (3 branches, 50 employees, published rosters,
    leaves, emergency replacement case, attendance, and Excel templates).
    """
    target_db = Path(db_path) if db_path else DEFAULT_DB_PATH
    if reset and target_db.exists():
        target_db.unlink()

    init_db(target_db)

    with get_connection(target_db) as conn:
        existing_emp_count = conn.execute("SELECT COUNT(*) AS cnt FROM employees").fetchone()["cnt"]
        if existing_emp_count > 0 and not reset:
            return {"skipped": True, "reason": "Database already seeded", "employees": existing_emp_count}

    # 1. Branches
    branches_spec = [
        ("BR-KLCC", "KLCC Pavilion Outlet", "Lot 4.12, Bukit Bintang / KLCC, Kuala Lumpur", "Mon,Tue,Wed,Thu,Fri,Sat,Sun", "08:00", "22:00"),
        ("BR-PJ", "Petaling Jaya SS2 Outlet", "No. 28 Jalan SS2/66, Petaling Jaya, Selangor", "Mon,Tue,Wed,Thu,Fri,Sat,Sun", "08:00", "22:00"),
        ("BR-BGS", "Bangsar Village Outlet", "G-15 Jalan Telawi 1, Bangsar, Kuala Lumpur", "Mon,Tue,Wed,Thu,Fri,Sat,Sun", "08:00", "01:00"),
    ]
    branches: dict[str, dict[str, Any]] = {}
    for code, name, addr, op_days, o_t, c_t in branches_spec:
        branches[code] = create_branch(code, name, addr, op_days, o_t, c_t, db_path=target_db)

    # 2. Positions
    positions_spec = [
        ("KIT", "Kitchen Crew", "Kitchen", "Food prep, plating, and kitchen hygiene"),
        ("COOK", "Line Cook", "Kitchen", "Hot wok, grill, and main course station"),
        ("SVC", "Service Crew", "Front of House", "Guest seating, order taking, and table service"),
        ("CSH", "Cashier", "Front of House", "POS billing, e-wallet/card settlements, and counter"),
        ("SUP", "Shift Supervisor", "Management", "Floor coordination, opening/closing, and cash audit"),
        ("BAR", "Barista / Beverage", "Beverage", "Kopi, teh tarik, mocktails, and dessert counter"),
    ]
    positions: dict[str, dict[str, Any]] = {}
    for code, name, dept, desc in positions_spec:
        positions[code] = create_position(code, name, dept, desc, db_path=target_db)

    # 3. Users
    with get_connection(target_db) as conn:
        users_data = [
            ("daniel.tan", "Daniel Tan", "Operations Manager", None),
            ("nurul.aina", "Nurul Aina", "Branch Manager", branches["BR-KLCC"]["id"]),
            ("arvind.nair", "Arvind Nair", "Branch Manager", branches["BR-PJ"]["id"]),
            ("mei.ling", "Lim Mei Ling", "Branch Manager", branches["BR-BGS"]["id"]),
        ]
        for uname, fname, role, bid in users_data:
            conn.execute(
                "INSERT OR IGNORE INTO users (username, full_name, role, branch_id) VALUES (?, ?, ?, ?)",
                (uname, fname, role, bid),
            )

    # 4. Shift Templates & Staffing Requirements per Branch
    templates: dict[tuple[str, str], dict[str, Any]] = {}
    for b_code, b in branches.items():
        bid = b["id"]
        templates[(b_code, "Morning")] = create_shift_template(bid, "Morning", "Morning", "08:00", "14:00", 0, db_path=target_db)
        templates[(b_code, "Afternoon")] = create_shift_template(bid, "Afternoon", "Afternoon", "12:00", "18:00", 0, db_path=target_db)
        templates[(b_code, "Evening")] = create_shift_template(bid, "Evening", "Evening", "14:00", "22:00", 30, db_path=target_db)
        if b_code == "BR-BGS":
            templates[(b_code, "Late Closing")] = create_shift_template(
                bid, "Late Closing", "Late Closing", "18:00", "01:00", 30, db_path=target_db
            )

    # Requirements: (branch_code, shift_name, pos_code, weekday_min, weekend_min)
    req_matrix = [
        # KLCC (busiest outlet)
        ("BR-KLCC", "Morning", "SUP", 1, 1),
        ("BR-KLCC", "Morning", "COOK", 1, 1),
        ("BR-KLCC", "Morning", "KIT", 1, 2),
        ("BR-KLCC", "Morning", "SVC", 2, 2),
        ("BR-KLCC", "Morning", "CSH", 1, 1),
        ("BR-KLCC", "Afternoon", "BAR", 1, 1),
        ("BR-KLCC", "Evening", "SUP", 1, 1),
        ("BR-KLCC", "Evening", "COOK", 1, 2),
        ("BR-KLCC", "Evening", "KIT", 2, 2),
        ("BR-KLCC", "Evening", "SVC", 2, 3),
        ("BR-KLCC", "Evening", "CSH", 1, 1),
        # Petaling Jaya SS2
        ("BR-PJ", "Morning", "SUP", 1, 1),
        ("BR-PJ", "Morning", "COOK", 1, 1),
        ("BR-PJ", "Morning", "KIT", 1, 1),
        ("BR-PJ", "Morning", "SVC", 1, 2),
        ("BR-PJ", "Afternoon", "BAR", 1, 1),
        ("BR-PJ", "Evening", "SUP", 1, 1),
        ("BR-PJ", "Evening", "COOK", 1, 1),
        ("BR-PJ", "Evening", "KIT", 1, 2),
        ("BR-PJ", "Evening", "SVC", 2, 2),
        ("BR-PJ", "Evening", "CSH", 1, 1),
        # Bangsar Village (includes Late Closing overnight shift)
        ("BR-BGS", "Morning", "SUP", 1, 1),
        ("BR-BGS", "Morning", "COOK", 1, 1),
        ("BR-BGS", "Morning", "KIT", 1, 1),
        ("BR-BGS", "Morning", "SVC", 1, 2),
        ("BR-BGS", "Evening", "COOK", 1, 1),
        ("BR-BGS", "Evening", "SVC", 2, 2),
        ("BR-BGS", "Evening", "CSH", 1, 1),
        ("BR-BGS", "Late Closing", "BAR", 1, 1),
        ("BR-BGS", "Late Closing", "SVC", 1, 1),
    ]
    for b_code, s_name, p_code, wd_cnt, we_cnt in req_matrix:
        bid = branches[b_code]["id"]
        stid = templates[(b_code, s_name)]["id"]
        pid = positions[p_code]["id"]
        upsert_staffing_requirement(bid, stid, pid, "Weekday", wd_cnt, wd_cnt + 1, db_path=target_db)
        upsert_staffing_requirement(bid, stid, pid, "Weekend", we_cnt, we_cnt + 1, db_path=target_db)

    # 5. 50 Synthetic Malaysian Restaurant Employees (20 KLCC, 16 PJ, 14 Bangsar)
    # (name, branch_code, emp_type, primary_pos, extra_skills, target_hrs, max_hrs, rate_rm, avail_profile)
    # avail_profile: 'FT_MORNING', 'FT_EVENING', 'FT_FLEX', 'PT_EVENINGS_WKND', 'PT_MORNINGS', 'TEMP_WKND', 'UNSPECIFIED_TEST'
    roster_defs: list[tuple[str, str, str, str, list[str], float, float, float, str]] = [
        # --- KLCC Pavilion Outlet (20) ---
        ("Muhammad Hakim bin Rosli", "BR-KLCC", "Full-time", "SUP", ["SVC", "CSH"], 40, 45, 16.5, "FT_MORNING"),
        ("Siti Nurhaliza binti Aziz", "BR-KLCC", "Full-time", "SUP", ["CSH", "BAR"], 40, 45, 16.5, "FT_EVENING"),
        ("Wong Jia Hao", "BR-KLCC", "Full-time", "COOK", ["KIT"], 40, 45, 14.5, "FT_MORNING"),
        ("Ramesh a/l Subramaniam", "BR-KLCC", "Full-time", "COOK", ["KIT"], 40, 45, 14.5, "FT_EVENING"),
        ("Nurul Izzati binti Hamid", "BR-KLCC", "Full-time", "COOK", ["KIT"], 40, 45, 14.0, "FT_FLEX"),
        ("Ahmad Faizal bin Yusof", "BR-KLCC", "Full-time", "KIT", ["COOK"], 40, 45, 11.5, "FT_MORNING"),
        ("Chong Wei Keong", "BR-KLCC", "Full-time", "KIT", ["SVC"], 40, 45, 11.5, "FT_EVENING"),
        ("Aisyah Sofea binti Mazlan", "BR-KLCC", "Full-time", "SVC", ["CSH", "BAR"], 40, 45, 11.0, "FT_MORNING"),
        ("Jason Lim Boon Kiat", "BR-KLCC", "Full-time", "SVC", ["CSH"], 40, 45, 11.0, "FT_EVENING"),
        ("Priya Darshini a/p Kumar", "BR-KLCC", "Full-time", "CSH", ["SVC"], 40, 45, 11.5, "FT_FLEX"),
        ("Hafizuddin bin Zulkifli", "BR-KLCC", "Part-time", "KIT", ["SVC"], 20, 30, 10.0, "PT_MORNINGS"),
        ("Emily Tan Xin Yi", "BR-KLCC", "Part-time", "SVC", ["CSH"], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Nadia Farhana binti Idris", "BR-KLCC", "Part-time", "SVC", ["BAR"], 20, 30, 10.0, "PT_MORNINGS"),
        ("Kevin Ng Chun Kit", "BR-KLCC", "Part-time", "BAR", ["SVC", "CSH"], 20, 30, 10.5, "PT_EVENINGS_WKND"),
        ("Shalini a/p Murugan", "BR-KLCC", "Part-time", "CSH", ["SVC"], 18, 28, 10.0, "PT_EVENINGS_WKND"),
        ("Zainal Abidin bin Kassim", "BR-KLCC", "Part-time", "KIT", [], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Chloe Yap Siew Mei", "BR-KLCC", "Part-time", "BAR", ["SVC"], 20, 28, 10.5, "PT_MORNINGS"),
        ("Irfan Syahmi bin Othman", "BR-KLCC", "Part-time", "SVC", ["KIT"], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Darren Goh Ming Xuan", "BR-KLCC", "Temporary", "SVC", ["KIT"], 16, 32, 9.5, "TEMP_WKND"),
        ("Syahirah binti Mokhtar", "BR-KLCC", "Temporary", "KIT", ["SVC"], 16, 32, 9.5, "UNSPECIFIED_TEST"),

        # --- Petaling Jaya SS2 Outlet (16) ---
        ("Mohd Amirul bin Hassan", "BR-PJ", "Full-time", "SUP", ["SVC", "CSH"], 40, 45, 16.0, "FT_MORNING"),
        ("Rachel Lee Pei Shan", "BR-PJ", "Full-time", "SUP", ["BAR", "CSH"], 40, 45, 16.0, "FT_EVENING"),
        ("Suresh a/l Krishnan", "BR-PJ", "Full-time", "COOK", ["KIT"], 40, 45, 14.0, "FT_MORNING"),
        ("Azman Shah bin Rahman", "BR-PJ", "Full-time", "COOK", ["KIT"], 40, 45, 14.0, "FT_EVENING"),
        ("Tan Kah Seng", "BR-PJ", "Full-time", "KIT", ["COOK"], 40, 45, 11.5, "FT_FLEX"),
        ("Farah Wahida binti Zain", "BR-PJ", "Full-time", "SVC", ["CSH"], 40, 45, 11.0, "FT_MORNING"),
        ("Bryan Ooi Zi Yang", "BR-PJ", "Full-time", "CSH", ["SVC", "BAR"], 40, 45, 11.5, "FT_EVENING"),
        ("Deepa a/p Selvam", "BR-PJ", "Part-time", "KIT", [], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Nabilah Huda binti Salleh", "BR-PJ", "Part-time", "SVC", ["CSH"], 20, 30, 10.0, "PT_MORNINGS"),
        ("Marcus Lau Sheng Jie", "BR-PJ", "Part-time", "SVC", ["BAR"], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Hannah Chew Mei Qi", "BR-PJ", "Part-time", "BAR", ["SVC"], 20, 28, 10.5, "PT_MORNINGS"),
        ("Imran Hakim bin Razali", "BR-PJ", "Part-time", "KIT", ["COOK"], 20, 30, 10.5, "PT_EVENINGS_WKND"),
        ("Vivian Koh Hui Ying", "BR-PJ", "Part-time", "SVC", ["CSH"], 18, 28, 10.0, "PT_EVENINGS_WKND"),
        ("Firdaus bin Ismail", "BR-PJ", "Temporary", "KIT", ["SVC"], 16, 32, 9.5, "TEMP_WKND"),
        ("Amanda Ong Jia Min", "BR-PJ", "Temporary", "SVC", [], 16, 32, 9.5, "TEMP_WKND"),
        ("Harith Iskandar bin Nordin", "BR-PJ", "Temporary", "BAR", ["SVC"], 16, 30, 9.5, "UNSPECIFIED_TEST"),

        # --- Bangsar Village Outlet (14) ---
        ("Derrick Yong Chee Keong", "BR-BGS", "Full-time", "SUP", ["SVC", "CSH"], 40, 45, 16.5, "FT_MORNING"),
        ("Zulaikha binti Mansor", "BR-BGS", "Full-time", "COOK", ["KIT"], 40, 45, 14.5, "FT_MORNING"),
        ("Vignesh a/l Baskaran", "BR-BGS", "Full-time", "COOK", ["KIT"], 40, 45, 14.5, "FT_EVENING"),
        ("Nur HIDAYAH binti Bakar".title(), "BR-BGS", "Full-time", "SVC", ["CSH", "BAR"], 40, 45, 11.5, "FT_FLEX"),
        ("Gabriel Teoh Wei Liang", "BR-BGS", "Full-time", "BAR", ["SVC", "CSH"], 40, 45, 12.0, "FT_FLEX"),
        ("Khairul Anuar bin Samad", "BR-BGS", "Part-time", "KIT", ["COOK"], 20, 30, 10.5, "PT_MORNINGS"),
        ("Melissa Kwan Pei Ying", "BR-BGS", "Part-time", "SVC", ["BAR"], 20, 30, 10.5, "PT_EVENINGS_WKND"),
        ("Syafiq Aiman bin Latif", "BR-BGS", "Part-time", "SVC", ["CSH"], 20, 30, 10.0, "PT_MORNINGS"),
        ("Joanne Sim Yi Ling", "BR-BGS", "Part-time", "CSH", ["SVC"], 20, 30, 10.5, "PT_EVENINGS_WKND"),
        ("Danial Hakim bin Kamarul", "BR-BGS", "Part-time", "BAR", ["SVC"], 20, 30, 11.0, "FT_FLEX"),
        ("Kavitha a/p Ganesan", "BR-BGS", "Part-time", "KIT", [], 20, 30, 10.0, "PT_EVENINGS_WKND"),
        ("Eugene Foo Wai Kit", "BR-BGS", "Temporary", "SVC", ["BAR"], 16, 32, 9.5, "TEMP_WKND"),
        ("Intan Baizura binti Ali", "BR-BGS", "Temporary", "SVC", ["CSH"], 16, 32, 9.5, "TEMP_WKND"),
        ("Aliff Haikal bin Zamri", "BR-BGS", "Temporary", "KIT", ["SVC"], 16, 32, 9.5, "TEMP_WKND"),
    ]

    created_employees: list[tuple[dict[str, Any], str]] = []
    for idx, (name, b_code, emp_type, p_code, extra_skills, target_h, max_h, rate, profile) in enumerate(roster_defs, start=1):
        skill_ids = [positions[p_code]["id"]] + [positions[s]["id"] for s in extra_skills]
        contact = f"+60 1{2 + (idx % 7)}-{300 + idx:03d} {4100 + idx * 17:04d}"
        pref_days = "Mon,Tue,Wed,Thu,Fri" if emp_type == "Full-time" else "Fri,Sat,Sun"
        emp = create_employee(
            full_name=name,
            employment_type=emp_type,
            primary_position_id=positions[p_code]["id"],
            assigned_branch_id=branches[b_code]["id"],
            contact_number=contact,
            start_date="2025-06-01" if emp_type == "Full-time" else "2026-03-15",
            is_active=True,
            target_weekly_hours=target_h,
            max_weekly_hours=max_h,
            preferred_days=pref_days,
            general_availability=profile.replace("_", " "),
            hourly_rate_rm=rate,
            skill_position_ids=skill_ids,
            db_path=target_db,
        )
        created_employees.append((emp, profile))

        # Populate weekly availability rules
        for dow in range(7):
            if profile == "FT_MORNING":
                if dow == 2:  # Wednesday rest day
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
                elif dow in (0, 1, 3, 4):
                    set_weekly_availability(emp["id"], dow, "Morning", "Preferred", db_path=target_db)
                    set_weekly_availability(emp["id"], dow, "Afternoon", "Available", replace_day=False, db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
            elif profile == "FT_EVENING":
                if dow == 1:  # Tuesday rest day
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
                elif dow in (2, 3, 4, 5):
                    set_weekly_availability(emp["id"], dow, "Evening", "Preferred", db_path=target_db)
                    set_weekly_availability(emp["id"], dow, "Afternoon", "Available", replace_day=False, db_path=target_db)
                    set_weekly_availability(emp["id"], dow, "Late Closing", "Available", replace_day=False, db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
            elif profile == "FT_FLEX":
                if dow == 0:
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
            elif profile == "PT_MORNINGS":
                if dow in (1, 3):
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
                elif dow in (0, 2, 4):
                    set_weekly_availability(emp["id"], dow, "Morning", "Preferred", db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
            elif profile == "PT_EVENINGS_WKND":
                if dow in (0, 2):
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
                elif dow in (4, 5, 6):
                    set_weekly_availability(emp["id"], dow, "All Day", "Preferred", db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "Evening", "Available", db_path=target_db)
            elif profile == "TEMP_WKND":
                if dow in (4, 5, 6):
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
                else:
                    set_weekly_availability(emp["id"], dow, "All Day", "Unavailable", db_path=target_db)
            elif profile == "UNSPECIFIED_TEST":
                if dow in (5, 6):
                    set_weekly_availability(emp["id"], dow, "All Day", "Available", db_path=target_db)
                else:
                    # Leave Mon-Fri as explicit 'Not Specified' to demonstrate safe exclusion
                    set_weekly_availability(emp["id"], dow, "All Day", "Not Specified", db_path=target_db)

    # 6. Pre-seed 2 Approved leaves BEFORE generating schedules so optimizer excludes them cleanly
    wk_start = current_week_monday()
    # Employee 6 (KLCC Kitchen Crew) approved Medical Leave on Thursday
    emp_klcc_leave = created_employees[5][0]
    thu_date = (wk_start + timedelta(days=3)).isoformat()
    submit_leave_request(
        employee_id=emp_klcc_leave["id"],
        leave_type="Medical Leave",
        start_date=thu_date,
        end_date=thu_date,
        reason="Outpatient clinic follow-up",
        submitted_by="Nurul Aina",
        auto_approve=True,
        reviewed_by="Daniel Tan",
        db_path=target_db,
    )
    # Employee 24 (PJ Line Cook) approved Annual Leave on Friday-Saturday
    emp_pj_leave = created_employees[23][0]
    fri_date = (wk_start + timedelta(days=4)).isoformat()
    sat_date = (wk_start + timedelta(days=5)).isoformat()
    submit_leave_request(
        employee_id=emp_pj_leave["id"],
        leave_type="Annual Leave",
        start_date=fri_date,
        end_date=sat_date,
        reason="Family event in Ipoh",
        submitted_by="Arvind Nair",
        auto_approve=True,
        reviewed_by="Daniel Tan",
        db_path=target_db,
    )

    # 7. Generate & Publish Current Week Schedules for all 3 Branches via OR-Tools CP-SAT
    sched_summaries = []
    for b_code, b in branches.items():
        gen = generate_weekly_schedule(
            branch_id=b["id"],
            week_start_date=wk_start,
            generated_by="Daniel Tan",
            allow_cross_branch=False,
            db_path=target_db,
        )
        publish_schedule(gen["schedule_id"], published_by="Daniel Tan", db_path=target_db)
        sched_summaries.append(
            {
                "branch": b_code,
                "filled": gen["result"].filled_count,
                "total": gen["result"].total_required_slots,
                "unfilled": gen["result"].unfilled_count,
                "solve_ms": gen["result"].solve_time_ms,
            }
        )

    # 8. Post-publication: Seed 2 Pending leaves (overlapping published shifts -> Risk Alerts!)
    with get_connection(target_db) as conn:
        klcc_mon_shift = conn.execute(
            """
            SELECT ss.id, ss.employee_id, ss.shift_date
            FROM scheduled_shifts ss
            WHERE ss.branch_id = ? AND ss.employee_id IS NOT NULL AND ss.shift_date = ?
            LIMIT 1
            """,
            (branches["BR-KLCC"]["id"], (wk_start + timedelta(days=6)).isoformat()),
        ).fetchone()
        pj_sun_shift = conn.execute(
            """
            SELECT ss.id, ss.employee_id, ss.shift_date
            FROM scheduled_shifts ss
            WHERE ss.branch_id = ? AND ss.employee_id IS NOT NULL AND ss.shift_date = ?
            LIMIT 1
            """,
            (branches["BR-PJ"]["id"], (wk_start + timedelta(days=6)).isoformat()),
        ).fetchone()
        # Pick a Saturday Evening Service Crew shift at KLCC for Emergency Absence demo (has eligible replacements)
        klcc_sat_evening = conn.execute(
            """
            SELECT ss.id, ss.employee_id, ss.shift_date
            FROM scheduled_shifts ss
            JOIN positions p ON p.id = ss.position_id
            WHERE ss.branch_id = ? AND ss.shift_date = ? AND ss.shift_category = 'Evening'
              AND p.code = 'SVC' AND ss.employee_id IS NOT NULL
            LIMIT 1
            """,
            (branches["BR-KLCC"]["id"], sat_date),
        ).fetchone()

    if klcc_mon_shift:
        submit_leave_request(
            employee_id=klcc_mon_shift["employee_id"],
            leave_type="Annual Leave",
            start_date=klcc_mon_shift["shift_date"],
            end_date=klcc_mon_shift["shift_date"],
            reason="Requested personal day off (pending approval)",
            submitted_by="Employee Portal",
            auto_approve=False,
            db_path=target_db,
        )
    if pj_sun_shift:
        submit_leave_request(
            employee_id=pj_sun_shift["employee_id"],
            leave_type="Unpaid Leave",
            start_date=pj_sun_shift["shift_date"],
            end_date=pj_sun_shift["shift_date"],
            reason="University exam preparation",
            submitted_by="Employee Portal",
            auto_approve=False,
            db_path=target_db,
        )

    # 9. Seed 1 Emergency Absence on Saturday Evening shift so Replacement screen is immediately actionable
    if klcc_sat_evening:
        record_emergency_absence(
            shift_id=klcc_sat_evening["id"],
            reason="Sudden fever reported Saturday morning",
            reported_by="Nurul Aina",
            leave_type="Emergency Leave",
            db_path=target_db,
        )

    # 10. Seed Attendance records for Mon-Thu of current week (including overnight & extra hours for OT review)
    with get_connection(target_db) as conn:
        early_week_shifts = conn.execute(
            """
            SELECT ss.*
            FROM scheduled_shifts ss
            WHERE ss.employee_id IS NOT NULL
              AND ss.status IN ('Assigned', 'Replaced')
              AND ss.shift_date <= ?
            ORDER BY ss.shift_date, ss.start_time
            """,
            ((wk_start + timedelta(days=3)).isoformat(),),
        ).fetchall()

    for idx, sh in enumerate(early_week_shifts):
        clock_out = sh["end_time"]
        if idx in (0, 5):
            # Stayed 3 hours extra on a shift (> 8h daily normal) to populate Potential OT review queue
            hh, mm = map(int, sh["end_time"].split(":"))
            clock_out = f"{(hh + 3) % 24:02d}:{mm:02d}"
        record_attendance(
            employee_id=sh["employee_id"],
            branch_id=sh["branch_id"],
            work_date=sh["shift_date"],
            clock_in=sh["start_time"],
            clock_out=clock_out,
            unpaid_break_minutes=int(sh["unpaid_break_minutes"]),
            scheduled_shift_id=sh["id"],
            notes="Seeded attendance record",
            source="Seed",
            db_path=target_db,
        )

    # Ensure at least one full-time employee has a full week of attendance exceeding 45h for OT & Limit Warning demo
    demo_ft = created_employees[2][0]  # Wong Jia Hao (KLCC Line Cook)
    for extra_d in range(4, 7):
        d_str = (wk_start + timedelta(days=extra_d)).isoformat()
        record_attendance(
            employee_id=demo_ft["id"],
            branch_id=demo_ft["assigned_branch_id"],
            work_date=d_str,
            clock_in="08:00",
            clock_out="17:30",
            unpaid_break_minutes=30,
            notes="Peak weekend kitchen cover (seed OT demo)",
            source="Seed",
            db_path=target_db,
        )

    # 11. Generate Excel import templates & synthetic CSV export snapshot
    generate_import_templates(PROJECT_ROOT / "templates")
    synth_dir = PROJECT_ROOT / "data" / "synthetic"
    synth_dir.mkdir(parents=True, exist_ok=True)
    with (synth_dir / "employees_synthetic.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["employee_code", "full_name", "employment_type", "branch", "target_weekly_hours", "max_weekly_hours", "hourly_rate_rm"])
        for emp, _ in created_employees:
            writer.writerow([
                emp["employee_code"],
                emp["full_name"],
                emp["employment_type"],
                emp["branch_name"],
                emp["target_weekly_hours"],
                emp["max_weekly_hours"],
                emp["hourly_rate_rm"],
            ])

    return {
        "skipped": False,
        "employees": len(created_employees),
        "branches": len(branches),
        "week_start": wk_start.isoformat(),
        "schedules": sched_summaries,
    }


if __name__ == "__main__":
    summary = seed_all(reset=True)
    print("SHIFTWISE seed completed:", summary)
