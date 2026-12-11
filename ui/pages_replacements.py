"""Emergency Absence & Ranked Shift Replacement page for SHIFTWISE."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.branches import list_branches
from modules.employees import list_employees
from modules.replacements import (
    confirm_replacement,
    find_replacement_candidates,
    list_shifts_needing_replacement,
    mark_shift_unfilled,
    record_emergency_absence,
)
from modules.scheduling import get_active_schedule, get_schedule_shifts, list_schedule_changes
from ui.styles import page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Emergency Absence & Shift Replacement",
        "Record sudden absences on published shifts, evaluate ranked replacement candidates, and maintain a complete audit trail.",
    )

    branches = list_branches(active_only=True)
    br_opts = {"All Branches": None} | {b["name"]: b["id"] for b in branches}

    tab_replace, tab_report_abs, tab_audit = st.tabs([
        "Find & Confirm Replacement",
        "Report Emergency Absence",
        "Change Audit History",
    ])

    with tab_replace:
        c1, c2 = st.columns([2, 1.5])
        with c1:
            br_lbl = st.selectbox("Filter Branch", list(br_opts.keys()), key="repl_br")
            br_id = br_opts[br_lbl]
        with c2:
            inc_cross = st.checkbox("Include Cross-Branch Candidates", value=True, key="repl_cross")

        open_shifts = list_shifts_needing_replacement(branch_id=br_id, include_unfilled=True)
        if not open_shifts:
            st.success("No shifts currently require replacement or filling.")
        else:
            st.warning(f"**{len(open_shifts)}** open shift(s) needing replacement or staffing:")
            shift_map = {
                f"#{s['id']} | {s['status']} | {s['shift_date']} | {s['branch_name']} | {s['shift_name']} ({s['position_name']}) "
                f"[Was: {s['original_employee_name'] or 'Unfilled'}]": s
                for s in open_shifts
            }
            sel_lbl = st.selectbox("Select Affected Shift", list(shift_map.keys()), key="repl_shift_sel")
            sh = shift_map[sel_lbl]

            i1, i2, i3, i4 = st.columns(4)
            i1.metric("Date & Shift", f"{sh['shift_date']} ({sh['shift_name']})")
            i2.metric("Branch & Position", f"{sh['branch_name']} · {sh['position_name']}")
            i3.metric("Hours", f"{sh['start_time']}–{sh['end_time']} ({sh['scheduled_hours']}h)")
            i4.metric("Absent Staff", sh["original_employee_name"] or "Unfilled")

            candidates = find_replacement_candidates(sh["id"], include_cross_branch=inc_cross)
            df_cand = pd.DataFrame([
                {
                    "ID": c["employee_code"],
                    "Candidate": c["full_name"],
                    "Type": c["employment_type"],
                    "Branch": c["branch_name"],
                    "Curr Hrs": c["current_weekly_hours"],
                    "After Repl": c["projected_weekly_hours"],
                    "Max Hrs": c["max_weekly_hours"],
                    "Result": c["result"],
                    "Reason": c["reason"],
                }
                for c in candidates
            ])

            def _highlight_result(val: str) -> str:
                if val == "Recommended":
                    return "background-color: #DCFCE7; color: #166534; font-weight: 700;"
                if val == "Conditional":
                    return "background-color: #FEF3C7; color: #92400E; font-weight: 700;"
                return "background-color: #FEE2E2; color: #991B1B;"

            st.subheader("Ranked Replacement Candidates")
            st.dataframe(
                df_cand.style.map(_highlight_result, subset=["Result"]),
                use_container_width=True,
                hide_index=True,
            )

            eligible_cands = [c for c in candidates if c["result"] != "Not Eligible"]
            st.markdown("---")
            col_act1, col_act2 = st.columns([2, 1])
            with col_act1:
                st.subheader("Confirm Replacement Assignment")
                if eligible_cands:
                    cand_opts = {
                        f"[{c['result']}] {c['employee_code']} - {c['full_name']} ({c['projected_weekly_hours']}h/{c['max_weekly_hours']}h) — {c['reason']}": c["employee_id"]
                        for c in eligible_cands
                    }
                    sel_cand = st.selectbox("Select Replacement Employee", list(cand_opts.keys()), key="repl_cand_pick")
                    repl_reason = st.text_input("Confirmation Reason", value="Approved shift replacement", key="repl_conf_reason")
                    mgr_name = st.text_input("Approved By", value="Daniel Tan", key="repl_mgr")
                    if st.button("Confirm Replacement & Update Roster", type="primary"):
                        try:
                            upd = confirm_replacement(
                                shift_id=sh["id"],
                                replacement_employee_id=cand_opts[sel_cand],
                                reason=repl_reason,
                                approved_by=mgr_name,
                                allow_cross_branch=inc_cross,
                            )
                            st.success(
                                f"Confirmed **{upd['employee_name']}** as replacement (originally **{upd['original_employee_name'] or 'Unfilled'}**). "
                                "Weekly hours and audit history updated."
                            )
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                else:
                    st.error("No eligible candidates exist under current hard constraints.")

            with col_act2:
                st.subheader("Reject Suggestions")
                rej_reason = st.text_input("Unfilled Note", value="No suitable candidate accepted", key="repl_rej_reason")
                if st.button("Leave Shift Unfilled", type="secondary", use_container_width=True):
                    mark_shift_unfilled(sh["id"], reason=rej_reason, changed_by="Daniel Tan")
                    st.warning("Shift marked as Unfilled and logged in audit history.")
                    st.rerun()

    with tab_report_abs:
        st.markdown("Select an active scheduled shift where an employee has become unavailable after publication.")
        b_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}
        c1, c2 = st.columns(2)
        with c1:
            abs_br = st.selectbox("Branch", list(b_map.keys()), key="abs_br")
        with c2:
            abs_wk = _monday_of(st.date_input("Week", value=date.today(), key="abs_wk"))

        sched = get_active_schedule(b_map[abs_br], abs_wk)
        if not sched:
            st.info("No active schedule found for this branch and week.")
        else:
            assigned_shifts = [
                s for s in get_schedule_shifts(sched["id"]) if s["status"] in ("Assigned", "Replaced") and s["employee_id"]
            ]
            if not assigned_shifts:
                st.info("No assigned shifts available.")
            else:
                sh_opts = {
                    f"#{s['id']} | {s['shift_date']} | {s['shift_name']} ({s['position_name']}) → {s['employee_name']}": s["id"]
                    for s in assigned_shifts
                }
                with st.form("emergency_absence_form"):
                    sel_abs_sh = st.selectbox("Affected Scheduled Shift", list(sh_opts.keys()))
                    abs_ltype = st.selectbox("Absence Category", ["Emergency Leave", "Medical Leave", "Unpaid Leave"])
                    abs_reason = st.text_input("Absence Reason", value="Emergency absence reported by staff")
                    abs_rep_by = st.text_input("Recorded By", value="Daniel Tan")
                    if st.form_submit_button("Record Emergency Absence & Find Replacements", type="primary"):
                        res = record_emergency_absence(
                            shift_id=sh_opts[sel_abs_sh],
                            reason=abs_reason,
                            reported_by=abs_rep_by,
                            leave_type=abs_ltype,
                        )
                        st.success(
                            f"Recorded absence for {len(res['affected_shifts'])} shift(s). "
                            f"Found {sum(1 for c in res['candidates'] if c['result'] != 'Not Eligible')} eligible replacement candidate(s)."
                        )
                        st.rerun()

    with tab_audit:
        changes = list_schedule_changes(limit=100)
        if changes:
            df_c = pd.DataFrame(changes)[
                ["changed_at", "branch_name", "week_start_date", "change_type", "shift_date", "shift_name", "previous_employee_name", "new_employee_name", "reason", "changed_by"]
            ]
            df_c.columns = ["Timestamp", "Branch", "Week", "Action", "Shift Date", "Shift", "Previous Staff", "New Staff", "Reason", "Approved By"]
            st.dataframe(df_c, use_container_width=True, hide_index=True)
        else:
            st.info("No schedule changes logged yet.")
