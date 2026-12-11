"""Branch Setup, Shift Templates, and Staffing Requirements page for SHIFTWISE."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.branches import (
    VALID_DAY_TYPES,
    VALID_SHIFT_CATEGORIES,
    copy_staffing_requirements,
    create_branch,
    create_shift_template,
    delete_shift_template,
    delete_staffing_requirement,
    get_staffing_requirements,
    list_branches,
    list_positions,
    list_shift_templates,
    update_branch,
    upsert_staffing_requirement,
)
from ui.styles import page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Branch & Shift Setup",
        "Configure restaurant branches, operating hours, shift templates, and weekday/weekend staffing rules.",
    )

    branches = list_branches()
    positions = list_positions()
    pos_by_name = {p["name"]: p["id"] for p in positions}

    tab_req, tab_tpl, tab_br = st.tabs([
        "Staffing Requirements",
        "Shift Templates",
        "Branches & Operating Hours",
    ])

    with tab_req:
        if not branches:
            st.warning("Create a branch first.")
        else:
            br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}
            c1, c2 = st.columns([2, 2])
            with c1:
                sel_br_lbl = st.selectbox("Select Branch", list(br_map.keys()), key="req_br")
                branch_id = br_map[sel_br_lbl]
            with c2:
                scope = st.radio("Requirement Scope", ["Default Baseline", "Specific Week Override"], horizontal=True, key="req_scope")
                wk_str = ""
                if scope == "Specific Week Override":
                    wk_pick = st.date_input("Week Starting (any date in week)", value=date.today(), key="req_wk")
                    wk_str = _monday_of(wk_pick).isoformat()
                    st.caption(f"Week override starting: **{wk_str}**")

            reqs = get_staffing_requirements(branch_id, week_start_date=wk_str or None)
            if reqs:
                df_req = pd.DataFrame([
                    {
                        "ID": r["id"],
                        "Day Type": r["day_type"],
                        "Shift": f"{r['shift_name']} ({r['start_time']}-{r['end_time']})",
                        "Position": r["position_name"],
                        "Min Staff": r["min_staff"],
                        "Max Staff": r["max_staff"],
                        "Scope": r["week_start_date"] or "Baseline",
                    }
                    for r in reqs
                ])
                st.dataframe(df_req, use_container_width=True, hide_index=True)

                del_col1, del_col2 = st.columns([3, 1])
                with del_col1:
                    req_del_id = st.selectbox(
                        "Remove a Requirement Rule",
                        [r["id"] for r in reqs],
                        format_func=lambda rid: next(
                            f"#{x['id']} | {x['day_type']} | {x['shift_name']} | {x['position_name']} ({x['min_staff']})"
                            for x in reqs if x["id"] == rid
                        ),
                    )
                with del_col2:
                    st.write("")
                    st.write("")
                    if st.button("Delete Rule", type="secondary"):
                        delete_staffing_requirement(req_del_id)
                        st.success("Requirement deleted.")
                        st.rerun()
            else:
                st.info("No staffing requirements configured yet for this branch.")

            st.markdown("---")
            col_add, col_copy = st.columns(2)
            with col_add:
                st.subheader("Add / Update Requirement")
                tpls = list_shift_templates(branch_id)
                if not tpls:
                    st.warning("Add shift templates first in the Shift Templates tab.")
                else:
                    tpl_map = {f"{t['name']} ({t['start_time']}-{t['end_time']})": t["id"] for t in tpls}
                    with st.form("upsert_req_form"):
                        r_day = st.selectbox("Day Type", list(VALID_DAY_TYPES))
                        r_tpl = st.selectbox("Shift Template", list(tpl_map.keys()))
                        r_pos = st.selectbox("Position", list(pos_by_name.keys()))
                        r_min = st.number_input("Required Employees (Min)", min_value=0, max_value=30, value=2)
                        r_max = st.number_input("Maximum Planned Staff", min_value=0, max_value=30, value=3)
                        if st.form_submit_button("Save Requirement", type="primary"):
                            try:
                                upsert_staffing_requirement(
                                    branch_id=branch_id,
                                    shift_template_id=tpl_map[r_tpl],
                                    position_id=pos_by_name[r_pos],
                                    day_type=r_day,
                                    min_staff=int(r_min),
                                    max_staff=int(r_max),
                                    week_start_date=wk_str,
                                )
                                st.success("Staffing requirement saved.")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

            with col_copy:
                st.subheader("Copy Requirements Between Weeks")
                with st.form("copy_req_form"):
                    src_mode = st.selectbox("Source", ["Default Baseline", "Specific Week"], key="copy_src_mode")
                    src_dt = st.date_input("Source Week Date", value=date.today(), key="copy_src_dt")
                    tgt_dt = st.date_input("Target Week Date", value=date.today() + timedelta(days=7), key="copy_tgt_dt")
                    if st.form_submit_button("Copy Staffing Requirements"):
                        try:
                            src_wk = "" if src_mode == "Default Baseline" else _monday_of(src_dt).isoformat()
                            tgt_wk = _monday_of(tgt_dt).isoformat()
                            cnt = copy_staffing_requirements(branch_id, src_wk, tgt_wk)
                            st.success(f"Copied {cnt} requirement rule(s) to week starting {tgt_wk}.")
                        except ValueError as exc:
                            st.error(str(exc))

    with tab_tpl:
        br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}
        sel_br_tpl = st.selectbox("Branch", list(br_map.keys()), key="tpl_br")
        b_id_tpl = br_map[sel_br_tpl]
        tpls = list_shift_templates(b_id_tpl, active_only=False)
        if tpls:
            df_t = pd.DataFrame([
                {
                    "ID": t["id"],
                    "Template Name": t["name"],
                    "Category": t["shift_category"],
                    "Start": t["start_time"],
                    "End": t["end_time"],
                    "Break (min)": t["unpaid_break_minutes"],
                    "Overnight": "Yes" if t["crosses_midnight"] else "No",
                    "Net Hours": t["net_hours"],
                    "Active": "Yes" if t["is_active"] else "No",
                }
                for t in tpls
            ])
            st.dataframe(df_t, use_container_width=True, hide_index=True)

        with st.form("add_shift_tpl_form"):
            st.subheader("Add Shift Template")
            c1, c2, c3 = st.columns(3)
            with c1:
                t_name = st.text_input("Template Name", placeholder="e.g. Split Dinner")
                t_cat = st.selectbox("Category", list(VALID_SHIFT_CATEGORIES))
            with c2:
                t_start = st.text_input("Start Time (HH:MM)", value="17:00")
                t_end = st.text_input("End Time (HH:MM)", value="23:00")
            with c3:
                t_brk = st.number_input("Unpaid Break (minutes)", min_value=0, max_value=120, value=30, step=15)
            if st.form_submit_button("Create Shift Template", type="primary"):
                try:
                    created = create_shift_template(b_id_tpl, t_name, t_cat, t_start, t_end, int(t_brk))
                    st.success(f"Created shift template **{created['name']}** ({created['net_hours']}h net).")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    with tab_br:
        df_b = pd.DataFrame(branches)[["branch_code", "name", "operating_days", "opening_time", "closing_time", "address", "is_active"]]
        df_b.columns = ["Code", "Branch Name", "Operating Days", "Opens", "Closes", "Address", "Active"]
        st.dataframe(df_b, use_container_width=True, hide_index=True)

        c_edit, c_new = st.columns(2)
        with c_edit:
            st.subheader("Edit Branch")
            b_sel = st.selectbox("Choose Branch", [f"{b['branch_code']} - {b['name']}" for b in branches], key="edit_br_sel")
            b_obj = next(b for b in branches if f"{b['branch_code']} - {b['name']}" == b_sel)
            with st.form("edit_branch_form"):
                eb_name = st.text_input("Branch Name", value=b_obj["name"])
                eb_addr = st.text_input("Address", value=b_obj["address"] or "")
                eb_days = st.text_input("Operating Days", value=b_obj["operating_days"])
                eb_open = st.text_input("Opening Time (HH:MM)", value=b_obj["opening_time"])
                eb_close = st.text_input("Closing Time (HH:MM)", value=b_obj["closing_time"])
                eb_active = st.checkbox("Active", value=bool(b_obj["is_active"]))
                if st.form_submit_button("Update Branch", type="primary"):
                    try:
                        update_branch(b_obj["id"], eb_name, eb_addr, eb_days, eb_open, eb_close, eb_active)
                        st.success("Branch updated.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

        with c_new:
            st.subheader("Add New Branch")
            with st.form("new_branch_form"):
                nb_code = st.text_input("Branch Code", placeholder="e.g. BR-MK")
                nb_name = st.text_input("Branch Name", placeholder="e.g. Mont Kiara Outlet")
                nb_addr = st.text_input("Address", placeholder="Solaris Mont Kiara, Kuala Lumpur")
                nb_days = st.text_input("Operating Days", value="Mon,Tue,Wed,Thu,Fri,Sat,Sun")
                nb_open = st.text_input("Opening Time", value="08:00")
                nb_close = st.text_input("Closing Time", value="22:00")
                if st.form_submit_button("Create Branch", type="primary"):
                    try:
                        create_branch(nb_code, nb_name, nb_addr, nb_days, nb_open, nb_close)
                        st.success(f"Branch {nb_name} created!")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
