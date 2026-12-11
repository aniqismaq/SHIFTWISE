"""Employee Registration & Directory page for SHIFTWISE."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from modules.branches import list_branches, list_positions
from modules.employees import (
    VALID_EMPLOYMENT_TYPES,
    create_employee,
    get_employee,
    get_employee_upcoming_schedule,
    import_employees_from_excel,
    list_employees,
    set_employee_active,
    update_employee,
)
from ui.styles import page_banner


def render() -> None:
    page_banner(
        "Employee Registration",
        "Register staff, manage multi-position skills, target/maximum weekly hours, and view upcoming rosters.",
    )

    branches = list_branches()
    positions = list_positions()
    branch_by_label = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}
    pos_by_name = {p["name"]: p["id"] for p in positions}

    tab_dir, tab_add, tab_edit, tab_import = st.tabs([
        "Staff Directory & Schedule",
        "Register New Employee",
        "Edit / Deactivate Employee",
        "Excel Import",
    ])

    with tab_dir:
        c1, c2, c3, c4 = st.columns([2, 1.5, 1.2, 1])
        with c1:
            search = st.text_input("Search by Name, ID, or Position", placeholder="e.g. SW-0001 or Hakim", key="emp_search")
        with c2:
            br_filter_lbl = st.selectbox("Branch", ["All"] + list(branch_by_label.keys()), key="emp_br_filter")
            br_filter = None if br_filter_lbl == "All" else branch_by_label[br_filter_lbl]
        with c3:
            type_filter = st.selectbox("Employment Type", ["All", *VALID_EMPLOYMENT_TYPES], key="emp_type_filter")
        with c4:
            status_filter = st.selectbox("Status", ["Active Only", "All", "Inactive Only"], key="emp_status_filter")

        active_flag = True if status_filter == "Active Only" else (False if status_filter == "Inactive Only" else None)
        emps = list_employees(
            branch_id=br_filter,
            employment_type=None if type_filter == "All" else type_filter,
            active_only=active_flag,
            search=search,
        )
        st.caption(f"Showing **{len(emps)}** employee record(s)")

        if emps:
            df = pd.DataFrame([
                {
                    "ID": e["employee_code"],
                    "Full Name": e["full_name"],
                    "Type": e["employment_type"],
                    "Primary Position": e["position_name"],
                    "Qualified Skills": ", ".join(e["skill_names"]),
                    "Branch": e["branch_name"],
                    "Target Hrs": e["target_weekly_hours"],
                    "Max Hrs": e["max_weekly_hours"],
                    "Status": "Active" if e["is_active"] else "Inactive",
                }
                for e in emps
            ])
            st.dataframe(df, use_container_width=True, hide_index=True)

            st.subheader("View Employee Upcoming Schedule")
            emp_pick_map = {f"{e['employee_code']} - {e['full_name']} ({e['branch_name']})": e["id"] for e in emps}
            sel_emp_lbl = st.selectbox("Select Employee", list(emp_pick_map.keys()), key="emp_sched_pick")
            upcoming = get_employee_upcoming_schedule(emp_pick_map[sel_emp_lbl])
            if upcoming:
                up_df = pd.DataFrame(upcoming)[
                    ["shift_date", "branch_name", "shift_name", "position_name", "start_time", "end_time", "scheduled_hours", "status", "schedule_status"]
                ]
                up_df.columns = ["Date", "Branch", "Shift", "Position", "Start", "End", "Hours", "Shift Status", "Roster"]
                st.dataframe(up_df, use_container_width=True, hide_index=True)
            else:
                st.info("No upcoming scheduled shifts found for this employee.")

    with tab_add:
        with st.form("add_employee_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                full_name = st.text_input("Full Name *", placeholder="e.g. Nurul Iman binti Zahid")
                contact = st.text_input("Contact Number (Optional)", placeholder="+60 12-345 6789")
                emp_type = st.selectbox("Employment Type *", list(VALID_EMPLOYMENT_TYPES))
                primary_pos_lbl = st.selectbox("Primary Position *", list(pos_by_name.keys()))
                branch_lbl = st.selectbox("Assigned Branch *", list(branch_by_label.keys()))
            with c2:
                start_dt = st.date_input("Employment Start Date", value=date.today())
                default_target = 40.0 if emp_type == "Full-time" else (20.0 if emp_type == "Part-time" else 16.0)
                default_max = 45.0 if emp_type == "Full-time" else (30.0 if emp_type == "Part-time" else 32.0)
                target_hrs = st.number_input("Contracted / Target Weekly Hours", min_value=0.0, max_value=72.0, value=default_target, step=1.0)
                max_hrs = st.number_input("Maximum Configurable Weekly Hours", min_value=0.0, max_value=84.0, value=default_max, step=1.0)
                rate_rm = st.number_input("Reference Hourly Rate (RM)", min_value=5.0, max_value=100.0, value=11.0, step=0.5)
                extra_skills = st.multiselect("Qualified Positions / Skills", list(pos_by_name.keys()), default=[primary_pos_lbl])

            pref_days = st.multiselect("Preferred Working Days", ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], default=["Mon", "Tue", "Wed", "Thu", "Fri"])
            gen_avail = st.text_input("General Availability Note", placeholder="e.g. Available morning & afternoon weekdays")
            submitted = st.form_submit_button("Register Employee", type="primary")
            if submitted:
                try:
                    created = create_employee(
                        full_name=full_name,
                        employment_type=emp_type,
                        primary_position_id=pos_by_name[primary_pos_lbl],
                        assigned_branch_id=branch_by_label[branch_lbl],
                        contact_number=contact,
                        start_date=start_dt.isoformat(),
                        is_active=True,
                        target_weekly_hours=target_hrs,
                        max_weekly_hours=max_hrs,
                        preferred_days=",".join(pref_days),
                        general_availability=gen_avail,
                        hourly_rate_rm=rate_rm,
                        skill_position_ids=[pos_by_name[p] for p in extra_skills],
                    )
                    st.success(f"Registered **{created['full_name']}** with Employee ID **{created['employee_code']}**! Next, set their weekly availability in the **Availability** page.")
                except ValueError as exc:
                    st.error(str(exc))

    with tab_edit:
        all_emps = list_employees()
        if not all_emps:
            st.info("No employees registered yet.")
        else:
            edit_map = {f"{e['employee_code']} - {e['full_name']} ({'Active' if e['is_active'] else 'Inactive'})": e["id"] for e in all_emps}
            sel_edit = st.selectbox("Select Employee to Edit", list(edit_map.keys()), key="emp_edit_select")
            emp = get_employee(edit_map[sel_edit])
            if emp:
                with st.form("edit_employee_form"):
                    c1, c2 = st.columns(2)
                    with c1:
                        e_name = st.text_input("Full Name", value=emp["full_name"])
                        e_contact = st.text_input("Contact Number", value=emp["contact_number"] or "")
                        e_type = st.selectbox("Employment Type", list(VALID_EMPLOYMENT_TYPES), index=list(VALID_EMPLOYMENT_TYPES).index(emp["employment_type"]))
                        pos_names = list(pos_by_name.keys())
                        e_pos = st.selectbox("Primary Position", pos_names, index=pos_names.index(emp["position_name"]))
                        br_labels = list(branch_by_label.keys())
                        cur_br_lbl = next(k for k, v in branch_by_label.items() if v == emp["assigned_branch_id"])
                        e_br = st.selectbox("Assigned Branch", br_labels, index=br_labels.index(cur_br_lbl))
                    with c2:
                        e_target = st.number_input("Target Weekly Hours", min_value=0.0, max_value=72.0, value=float(emp["target_weekly_hours"]), step=1.0)
                        e_max = st.number_input("Max Weekly Hours", min_value=0.0, max_value=84.0, value=float(emp["max_weekly_hours"]), step=1.0)
                        e_rate = st.number_input("Hourly Rate (RM)", min_value=5.0, max_value=100.0, value=float(emp["hourly_rate_rm"]), step=0.5)
                        e_skills = st.multiselect("Qualified Positions", pos_names, default=emp["skill_names"])
                        e_active = st.checkbox("Active Employee", value=bool(emp["is_active"]))
                    e_pref = st.text_input("Preferred Working Days (comma-separated)", value=emp["preferred_days"] or "")
                    e_gen = st.text_input("General Availability Note", value=emp["general_availability"] or "")

                    col_b1, col_b2 = st.columns(2)
                    save_btn = col_b1.form_submit_button("Save Changes", type="primary")
                    toggle_lbl = "Deactivate Employee" if emp["is_active"] else "Reactivate Employee"
                    toggle_btn = col_b2.form_submit_button(toggle_lbl)

                    if save_btn:
                        try:
                            update_employee(
                                employee_id=emp["id"],
                                full_name=e_name,
                                employment_type=e_type,
                                primary_position_id=pos_by_name[e_pos],
                                assigned_branch_id=branch_by_label[e_br],
                                contact_number=e_contact,
                                is_active=e_active,
                                target_weekly_hours=e_target,
                                max_weekly_hours=e_max,
                                preferred_days=e_pref,
                                general_availability=e_gen,
                                hourly_rate_rm=e_rate,
                                skill_position_ids=[pos_by_name[s] for s in e_skills],
                            )
                            st.success(f"Updated {emp['employee_code']} ({e_name}).")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                    if toggle_btn:
                        set_employee_active(emp["id"], not bool(emp["is_active"]))
                        st.warning(
                            f"Employee {emp['employee_code']} set to {'Inactive' if emp['is_active'] else 'Active'}. Historical schedules and attendance remain intact."
                        )
                        st.rerun()

    with tab_import:
        st.markdown("Upload a filled `employee_import.xlsx` file. All rows are strictly validated before importing.")
        uploaded = st.file_uploader("Choose Excel (.xlsx) File", type=["xlsx"], key="emp_excel_upload")
        if uploaded is not None and st.button("Validate & Import Employees", type="primary"):
            res = import_employees_from_excel(uploaded)
            if res["imported_count"] > 0:
                st.success(f"Imported **{res['imported_count']}** employee(s): {', '.join(res['imported_codes'])}")
            if res["errors"]:
                st.error(f"Found **{len(res['errors'])}** validation error(s). Invalid records were NOT silently skipped:")
                st.dataframe(pd.DataFrame(res["errors"]), use_container_width=True, hide_index=True)
            elif res["imported_count"] == 0:
                st.warning("No rows imported.")
