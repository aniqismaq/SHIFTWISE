"""Automatic Staff Scheduling Engine UI page for SHIFTWISE."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.branches import get_staffing_requirements, list_branches, list_shift_templates
from modules.employees import list_employees
from modules.scheduling import (
    ScheduleOverwriteRequiredError,
    approve_schedule,
    generate_weekly_schedule,
    get_active_schedule,
    get_schedule_shifts,
    list_schedule_history,
    publish_schedule,
    update_scheduled_shift,
)
from ui.styles import kpi_card, page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Generate Schedule (CP-SAT Optimizer)",
        "Automatically build constraint-compliant weekly schedules, review warnings, make manual adjustments, and publish.",
    )

    branches = list_branches(active_only=True)
    if not branches:
        st.warning("No active branches found.")
        return

    br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}

    c1, c2, c3, c4 = st.columns([2, 1.4, 1.4, 1.2])
    with c1:
        br_lbl = st.selectbox("Select Branch", list(br_map.keys()), key="gen_br")
        branch_id = br_map[br_lbl]
    with c2:
        wk_pick = st.date_input("Scheduling Week", value=date.today(), key="gen_wk")
        wk_start = _monday_of(wk_pick)
        st.caption(f"Mon **{wk_start.isoformat()}** → Sun **{(wk_start + timedelta(days=6)).isoformat()}**")
    with c3:
        allow_cross = st.checkbox("Allow Cross-Branch Transfers", value=False, key="gen_cross")
        time_limit = st.slider("Solver Time Limit (s)", min_value=2, max_value=20, value=10, key="gen_tlim")
    with c4:
        manager_name = st.text_input("Manager Name", value="Daniel Tan", key="gen_mgr")

    # Show staffing requirements & templates summary before generating
    reqs = get_staffing_requirements(branch_id, week_start_date=wk_start.isoformat())
    tpls = list_shift_templates(branch_id)
    with st.expander(f"Loaded Shift Templates ({len(tpls)}) & Staffing Requirements ({len(reqs)} rules)", expanded=False):
        if reqs:
            req_df = pd.DataFrame(reqs)[["day_type", "shift_name", "start_time", "end_time", "position_name", "min_staff"]]
            req_df.columns = ["Day Type", "Shift", "Start", "End", "Position", "Required"]
            st.dataframe(req_df, use_container_width=True, hide_index=True)
        else:
            st.warning("No staffing requirements configured for this branch.")

    existing_sched = get_active_schedule(branch_id, wk_start)
    btn_label = "REGENERATE SCHEDULE" if existing_sched else "GENERATE SCHEDULE"

    col_btn1, col_btn2, col_btn3 = st.columns([1.4, 1.2, 1.2])
    generate_clicked = col_btn1.button(btn_label, type="primary", use_container_width=True)

    if existing_sched:
        if existing_sched["status"] == "Draft":
            if col_btn2.button("APPROVE SCHEDULE", use_container_width=True):
                approve_schedule(existing_sched["id"], approved_by=manager_name)
                st.success(f"Schedule v{existing_sched['version']} approved.")
                st.rerun()
        if existing_sched["status"] in ("Draft", "Approved"):
            if col_btn3.button("PUBLISH SCHEDULE", use_container_width=True):
                publish_schedule(existing_sched["id"], published_by=manager_name)
                st.success(f"Schedule v{existing_sched['version']} published to staff!")
                st.rerun()

    if generate_clicked:
        try:
            out = generate_weekly_schedule(
                branch_id=branch_id,
                week_start_date=wk_start,
                generated_by=manager_name,
                allow_cross_branch=allow_cross,
                confirm_overwrite=False,
                time_limit_seconds=float(time_limit),
            )
            st.session_state["last_opt_result"] = out["result"]
            st.success(
                f"Generated Schedule v{out['version']} in {out['result'].solve_time_ms} ms "
                f"({out['result'].filled_count}/{out['result'].total_required_slots} slots filled)."
            )
            st.rerun()
        except ScheduleOverwriteRequiredError as exc:
            st.session_state["pending_regen_confirm"] = (branch_id, wk_start.isoformat(), str(exc))

    # Explicit confirmation gate when regenerating over Approved/Published schedule
    if "pending_regen_confirm" in st.session_state:
        p_bid, p_wk, msg = st.session_state["pending_regen_confirm"]
        if p_bid == branch_id and p_wk == wk_start.isoformat():
            st.warning(f"**Protected Schedule:** {msg}")
            c_conf1, c_conf2 = st.columns(2)
            if c_conf1.button("Confirm Regeneration (Archive Prior & Create New Draft)", type="primary"):
                out = generate_weekly_schedule(
                    branch_id=branch_id,
                    week_start_date=wk_start,
                    generated_by=manager_name,
                    allow_cross_branch=allow_cross,
                    confirm_overwrite=True,
                    time_limit_seconds=float(time_limit),
                )
                st.session_state["last_opt_result"] = out["result"]
                del st.session_state["pending_regen_confirm"]
                st.success(f"Archived prior version and generated Draft v{out['version']}.")
                st.rerun()
            if c_conf2.button("Cancel Regeneration"):
                del st.session_state["pending_regen_confirm"]
                st.rerun()

    # Display active schedule details
    active = get_active_schedule(branch_id, wk_start)
    if active:
        st.markdown("---")
        shifts = get_schedule_shifts(active["id"])
        filled = [s for s in shifts if s["status"] in ("Assigned", "Replaced")]
        unfilled = [s for s in shifts if s["status"] in ("Unfilled", "Needs Replacement")]

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            kpi_card("Schedule Status", f"{active['status']} (v{active['version']})", f"Solver: {active['solver_status']} ({active['solve_time_ms']} ms)")
        with k2:
            kpi_card("Filled Positions", len(filled), f"of {len(shifts)} required slots", "#16A34A")
        with k3:
            kpi_card("Unfilled / Open", len(unfilled), "Requires staffing review", "#DC2626" if unfilled else "#16A34A")
        with k4:
            tot_hrs = sum(float(s["scheduled_hours"]) for s in filled)
            kpi_card("Total Roster Hours", f"{tot_hrs:.1f}h", f"Generated by {active['generated_by']}", "#2563EB")

        opt_res = st.session_state.get("last_opt_result")
        if opt_res and opt_res.branch_id == branch_id and opt_res.week_start_date == wk_start.isoformat():
            if opt_res.warnings:
                with st.expander(f"Optimizer Warnings ({len(opt_res.warnings)})", expanded=True):
                    for w in opt_res.warnings:
                        st.warning(w)

        tab_shifts, tab_unfilled, tab_emp_hrs, tab_adjust, tab_hist = st.tabs([
            "Generated Shifts",
            f"Unfilled Positions ({len(unfilled)})",
            "Employee Weekly Hours",
            "Manual Adjustment",
            "Generation History",
        ])

        with tab_shifts:
            if shifts:
                df_s = pd.DataFrame([
                    {
                        "Shift ID": s["id"],
                        "Employee": s["employee_name"] or "[UNFILLED]",
                        "Branch": s["branch_name"],
                        "Date": s["shift_date"],
                        "Shift": s["shift_name"],
                        "Start": s["start_time"],
                        "End": s["end_time"],
                        "Position": s["position_name"],
                        "Hours": s["scheduled_hours"],
                        "Status": s["status"],
                    }
                    for s in shifts
                ])
                st.dataframe(df_s, use_container_width=True, hide_index=True)

        with tab_unfilled:
            if unfilled:
                df_u = pd.DataFrame([
                    {
                        "Shift ID": s["id"],
                        "Date": s["shift_date"],
                        "Shift": f"{s['shift_name']} ({s['start_time']}-{s['end_time']})",
                        "Position": s["position_name"],
                        "Status": s["status"],
                        "Reason / Diagnostics": s["notes"],
                    }
                    for s in unfilled
                ])
                st.dataframe(df_u, use_container_width=True, hide_index=True)
            else:
                st.success("All staffing requirements are filled!")

        with tab_emp_hrs:
            branch_emps = list_employees(branch_id=branch_id, active_only=True)
            hrs_by_emp = {}
            cnt_by_emp = {}
            for s in filled:
                eid = s["employee_id"]
                hrs_by_emp[eid] = hrs_by_emp.get(eid, 0.0) + float(s["scheduled_hours"])
                cnt_by_emp[eid] = cnt_by_emp.get(eid, 0) + 1
            emp_rows = []
            for e in branch_emps:
                sch_h = round(hrs_by_emp.get(e["id"], 0.0), 2)
                flags = []
                if cnt_by_emp.get(e["id"], 0) == 0:
                    flags.append("No Shifts Assigned")
                if e["max_weekly_hours"] > 0 and sch_h >= 0.9 * e["max_weekly_hours"]:
                    flags.append("Approaching Limit")
                if e["employment_type"] == "Part-time" and sch_h < e["target_weekly_hours"] - 0.5:
                    flags.append("PT Below Target")
                emp_rows.append({
                    "ID": e["employee_code"],
                    "Employee": e["full_name"],
                    "Type": e["employment_type"],
                    "Position": e["position_name"],
                    "Shifts": cnt_by_emp.get(e["id"], 0),
                    "Scheduled Hours": sch_h,
                    "Target": e["target_weekly_hours"],
                    "Max Limit": e["max_weekly_hours"],
                    "Flags": ", ".join(flags) if flags else "OK",
                })
            st.dataframe(pd.DataFrame(emp_rows), use_container_width=True, hide_index=True)

        with tab_adjust:
            st.markdown("Manually reassign or unassign a shift. Hard constraints (availability, leave, skill, rest period, hour cap) are enforced.")
            if shifts:
                shift_opts = {
                    f"#{s['id']} | {s['shift_date']} | {s['shift_name']} ({s['position_name']}) → {s['employee_name'] or 'UNFILLED'}": s["id"]
                    for s in shifts
                }
                sel_sh = st.selectbox("Select Shift Slot", list(shift_opts.keys()), key="adj_shift_sel")
                all_active = list_employees(active_only=True)
                emp_assign_opts = {"[Leave Unfilled]": None} | {
                    f"{e['employee_code']} - {e['full_name']} ({e['branch_name']} / {e['position_name']})": e["id"]
                    for e in all_active
                }
                sel_new_emp = st.selectbox("Assign Employee", list(emp_assign_opts.keys()), key="adj_emp_sel")
                adj_reason = st.text_input("Reason for Manual Edit", value="Manager manual adjustment", key="adj_reason")
                if st.button("Apply Shift Update", type="primary"):
                    try:
                        update_scheduled_shift(
                            shift_id=shift_opts[sel_sh],
                            new_employee_id=emp_assign_opts[sel_new_emp],
                            reason=adj_reason,
                            changed_by=manager_name,
                            allow_cross_branch=allow_cross,
                        )
                        st.success("Shift updated successfully.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

        with tab_hist:
            hist = list_schedule_history(branch_id=branch_id)
            if hist:
                df_h = pd.DataFrame(hist)[
                    ["week_start_date", "version", "status", "assigned_count", "open_count", "generated_at", "generated_by", "approved_by", "published_at", "last_changed_at"]
                ]
                df_h.columns = ["Week", "Ver", "Status", "Assigned", "Open", "Generated At", "Generated By", "Approved By", "Published At", "Last Changed"]
                st.dataframe(df_h, use_container_width=True, hide_index=True)
    else:
        st.info("No schedule generated yet for this branch and week. Click **GENERATE SCHEDULE** above.")
