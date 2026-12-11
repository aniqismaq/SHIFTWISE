"""Working Hours, Attendance, Part-Time Tracking, and Overtime Review page for SHIFTWISE."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.attendance import import_attendance_from_file, list_attendance_records, record_attendance
from modules.branches import list_branches
from modules.employees import list_employees
from modules.working_hours import calculate_working_hours, get_monthly_working_hours, review_overtime
from scheduling_engine.constraints import calc_net_hours, detect_crosses_midnight
from ui.styles import kpi_card, page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Working Hours & Overtime Review",
        "Compare scheduled vs actual hours, track part-time targets, handle overnight shifts & breaks, and review potential overtime.",
    )

    branches = list_branches(active_only=True)
    br_opts = {"All Branches": None} | {b["name"]: b["id"] for b in branches}

    c1, c2, c3 = st.columns([1.8, 1.4, 2])
    with c1:
        br_lbl = st.selectbox("Branch", list(br_opts.keys()), key="hrs_br")
        branch_id = br_opts[br_lbl]
    with c2:
        period_mode = st.radio("Period", ["Weekly", "Monthly"], horizontal=True, key="hrs_mode")
    with c3:
        ref_dt = st.date_input("Reference Date", value=date.today(), key="hrs_dt")
        if period_mode == "Weekly":
            p_start = _monday_of(ref_dt)
            p_end = p_start + timedelta(days=6)
            rows = calculate_working_hours(p_start, p_end, branch_id=branch_id)
        else:
            _, last_day = calendar.monthrange(ref_dt.year, ref_dt.month)
            p_start = date(ref_dt.year, ref_dt.month, 1)
            p_end = date(ref_dt.year, ref_dt.month, last_day)
            rows = get_monthly_working_hours(ref_dt.year, ref_dt.month, branch_id=branch_id)

    st.caption(f"Tracking period: **{p_start.isoformat()}** to **{p_end.isoformat()}**")

    tot_sched = round(sum(r["scheduled_hours"] for r in rows), 1)
    tot_actual = round(sum(r["actual_hours"] for r in rows), 1)
    tot_addl = round(sum(r["additional_hours"] for r in rows), 1)
    tot_pot_ot = round(sum(r["potential_overtime_hours"] for r in rows), 1)

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Scheduled Hours", f"{tot_sched:.1f}h", f"{len(rows)} staff in scope", "#1E3A8A")
    with k2:
        kpi_card("Actual Recorded Hours", f"{tot_actual:.1f}h", "After break deductions", "#2563EB")
    with k3:
        kpi_card("Additional Hours", f"{tot_addl:.1f}h", "Above target / agreed hours", "#D97706")
    with k4:
        kpi_card("Potential Overtime", f"{tot_pot_ot:.1f}h", "Pending manager verification", "#7C3AED")

    st.markdown("---")
    tab_all, tab_pt, tab_ft, tab_att, tab_imp = st.tabs([
        "Overview & Overtime Review",
        "Part-Time Tracker",
        "Full-Time Tracker",
        "Manual Clock-in / Clock-out",
        "Attendance Import (Excel/CSV)",
    ])

    with tab_all:
        if rows:
            df_all = pd.DataFrame([
                {
                    "ID": r["employee_code"],
                    "Employee": r["full_name"],
                    "Type": r["employment_type"],
                    "Branch": r["branch_name"],
                    "Target": r["target_hours"],
                    "Max": r["max_hours"],
                    "Scheduled": r["scheduled_hours"],
                    "Actual": r["actual_hours"],
                    "Normal": r["normal_hours"],
                    "Additional": r["additional_hours"],
                    "Potential OT": r["potential_overtime_hours"],
                    "Approved OT": r["approved_overtime_hours"],
                    "OT Status": r["overtime_status"],
                    "Warning": "Limit Warning" if r["limit_warning"] else ("Review" if r["review_required"] else "OK"),
                }
                for r in rows
            ])
            st.dataframe(df_all, use_container_width=True, hide_index=True)

            review_candidates = [r for r in rows if r["potential_overtime_hours"] > 0 or r["additional_hours"] > 0]
            if review_candidates:
                st.subheader("Approve or Reject Potential Overtime")
                cand_map = {
                    f"{r['employee_code']} - {r['full_name']} (Actual: {r['actual_hours']}h | Sched: {r['scheduled_hours']}h | Pot. OT: {r['potential_overtime_hours']}h | {r['overtime_status']})": r
                    for r in review_candidates
                }
                sel_ot = st.selectbox("Select Employee for OT Review", list(cand_map.keys()), key="ot_rev_sel")
                sel_r = cand_map[sel_ot]
                with st.form("ot_review_form"):
                    c_o1, c_o2, c_o3 = st.columns(3)
                    app_hrs = c_o1.number_input(
                        "Approved OT Hours",
                        min_value=0.0,
                        max_value=50.0,
                        value=float(sel_r["potential_overtime_hours"]),
                        step=0.5,
                    )
                    ot_dec = c_o2.selectbox("Decision", ["Approved", "Rejected", "Pending Review"])
                    rate_mult = c_o3.selectbox("OT Multiplier", [1.5, 2.0, 3.0], index=0)
                    ot_mgr = st.text_input("Reviewed By", value="Daniel Tan")
                    ot_note = st.text_input("Review Note", placeholder="e.g. Approved 1h closing rush cleanup")
                    if st.form_submit_button("Save Overtime Review", type="primary"):
                        review_overtime(
                            employee_id=sel_r["employee_id"],
                            period_start=p_start,
                            period_end=p_end,
                            approved_overtime_hours=app_hrs,
                            status=ot_dec,
                            reviewed_by=ot_mgr,
                            overtime_rate_multiplier=float(rate_mult),
                            notes=ot_note,
                        )
                        st.success(f"Overtime review saved for {sel_r['full_name']} ({ot_dec}).")
                        st.rerun()
        else:
            st.info("No working-hour records found.")

    with tab_pt:
        pt_rows = [r for r in rows if r["employment_type"] == "Part-time"]
        if pt_rows:
            df_pt = pd.DataFrame([
                {
                    "ID": r["employee_code"],
                    "Employee": r["full_name"],
                    "Branch": r["branch_name"],
                    "Agreed Weekly Hrs": r["target_hours"],
                    "Scheduled Hrs": r["scheduled_hours"],
                    "Actual Hrs": r["actual_hours"],
                    "Remaining Target": r["remaining_target_hours"],
                    "Additional Hrs": r["additional_hours"],
                    "Review Required": "Yes" if r["review_required"] else "No",
                }
                for r in pt_rows
            ])
            st.dataframe(df_pt, use_container_width=True, hide_index=True)
        else:
            st.info("No part-time employees in this filter.")

    with tab_ft:
        ft_rows = [r for r in rows if r["employment_type"] == "Full-time"]
        if ft_rows:
            df_ft = pd.DataFrame([
                {
                    "ID": r["employee_code"],
                    "Employee": r["full_name"],
                    "Branch": r["branch_name"],
                    "Contracted Hrs": r["target_hours"],
                    "Max Limit": r["max_hours"],
                    "Scheduled Hrs": r["scheduled_hours"],
                    "Actual Hrs": r["actual_hours"],
                    "Additional Hrs": r["additional_hours"],
                    "Limit Warning": "Approaching / At Limit" if r["limit_warning"] else "OK",
                }
                for r in ft_rows
            ])
            st.dataframe(df_ft, use_container_width=True, hide_index=True)
        else:
            st.info("No full-time employees in this filter.")

    with tab_att:
        emps = list_employees(branch_id=branch_id, active_only=True)
        br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}
        if emps:
            emp_map = {f"{e['employee_code']} - {e['full_name']} ({e['branch_name']})": e for e in emps}
            with st.form("manual_attendance_form"):
                c1, c2, c3 = st.columns(3)
                with c1:
                    sel_e_lbl = st.selectbox("Employee *", list(emp_map.keys()))
                    att_date = st.date_input("Work Date *", value=date.today())
                with c2:
                    ci = st.text_input("Clock-in (HH:MM) *", value="18:00")
                    co = st.text_input("Clock-out (HH:MM) *", value="01:00")
                with c3:
                    brk = st.number_input("Unpaid Break (Minutes)", min_value=0, max_value=180, value=30, step=15)
                    att_br = st.selectbox("Branch", list(br_map.keys()))
                att_note = st.text_input("Notes (Optional)")
                try:
                    preview_hrs = calc_net_hours(ci, co, int(brk))
                    overnight = detect_crosses_midnight(ci, co)
                    st.caption(
                        f"Calculated Actual Hours: **{preview_hrs:.2f}h** "
                        f"({'Overnight shift detected' if overnight else 'Same-day shift'})"
                    )
                except ValueError:
                    st.caption("Enter valid HH:MM times to preview hours.")

                if st.form_submit_button("Save Attendance Record", type="primary"):
                    try:
                        emp_obj = emp_map[sel_e_lbl]
                        rec = record_attendance(
                            employee_id=emp_obj["id"],
                            branch_id=br_map[att_br],
                            work_date=att_date,
                            clock_in=ci,
                            clock_out=co,
                            unpaid_break_minutes=int(brk),
                            notes=att_note,
                            source="Manual",
                        )
                        st.success(f"Saved attendance for {rec['employee_name']}: **{rec['actual_hours']}h** net.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

        st.subheader("Attendance Log for Selected Period")
        att_logs = list_attendance_records(start_date=p_start.isoformat(), end_date=p_end.isoformat(), branch_id=branch_id)
        if att_logs:
            df_log = pd.DataFrame(att_logs)[
                ["work_date", "employee_code", "employee_name", "branch_name", "clock_in", "clock_out", "unpaid_break_minutes", "crosses_midnight", "actual_hours", "source"]
            ]
            df_log.columns = ["Date", "ID", "Employee", "Branch", "Clock-in", "Clock-out", "Break (m)", "Overnight", "Actual Hrs", "Source"]
            st.dataframe(df_log, use_container_width=True, hide_index=True)
        else:
            st.info("No attendance records logged in this period.")

    with tab_imp:
        st.markdown("Upload a filled `attendance_import.xlsx` or `.csv` file. Overnight shifts and break deductions are computed automatically.")
        up_att = st.file_uploader("Upload Attendance File (.xlsx / .csv)", type=["xlsx", "csv"], key="att_upload")
        if up_att is not None and st.button("Validate & Import Attendance", type="primary"):
            res = import_attendance_from_file(up_att, filename=up_att.name)
            if res["imported_count"] > 0:
                st.success(f"Imported **{res['imported_count']}** attendance record(s).")
            if res["errors"]:
                st.error(f"Found **{len(res['errors'])}** validation error(s):")
                st.dataframe(pd.DataFrame(res["errors"]), use_container_width=True, hide_index=True)
