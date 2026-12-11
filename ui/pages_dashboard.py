"""Operations Dashboard page for SHIFTWISE."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from modules.branches import list_branches
from modules.reporting import get_dashboard_metrics
from ui.styles import kpi_card, page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Operations Dashboard",
        "Real-time staffing coverage, weekly scheduled hours, leave risks, and replacement alerts.",
    )

    branches = list_branches(active_only=True)
    branch_options = {"All Branches": None} | {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}

    col_f1, col_f2, col_f3 = st.columns([2, 1.5, 2.5])
    with col_f1:
        selected_branch_lbl = st.selectbox("Branch Filter", list(branch_options.keys()), key="dash_branch")
        branch_id = branch_options[selected_branch_lbl]
    with col_f2:
        picked_date = st.date_input("Week Containing Date", value=date.today(), key="dash_date")
        wk_start = _monday_of(picked_date)
    with col_f3:
        st.info(f"Viewing week: **{wk_start.isoformat()}** to **{(wk_start + timedelta(days=6)).isoformat()}** (Malaysia Time / RM)")

    data = get_dashboard_metrics(branch_id=branch_id, week_start_date=wk_start)
    k = data["kpis"]

    # Row 1 KPIs
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    with c1:
        kpi_card("Active Staff", k["total_active_employees"], f"{k['employees_scheduled_this_week']} scheduled this week", "#1E3A8A")
    with c2:
        kpi_card("Scheduled Hours", f"{k['total_scheduled_hours']:.1f}h", "Total assigned this week", "#2563EB")
    with c3:
        color_open = "#DC2626" if k["shifts_requiring_staff"] > 0 else "#16A34A"
        kpi_card(
            "Shifts Needing Staff",
            k["shifts_requiring_staff"],
            f"{k['understaffed_shifts']} unfilled · {k['emergency_replacements']} repl.",
            color_open,
        )
    with c4:
        kpi_card(
            "Leave & Risks",
            k["employees_on_leave"],
            f"{k['pending_leave_requests']} pending ({k['pending_leave_risks']} at risk)",
            "#D97706" if k["pending_leave_risks"] > 0 else "#0F172A",
        )
    with c5:
        kpi_card(
            "Hour Limit Warnings",
            k["approaching_limit_count"],
            f"{k['pt_below_target_count']} PT below target",
            "#EA580C" if k["approaching_limit_count"] > 0 else "#0F172A",
        )
    with c6:
        kpi_card(
            "Potential OT Hours",
            f"{k['total_potential_ot_hours']:.1f}h",
            "Flagged for manager review",
            "#7C3AED" if k["total_potential_ot_hours"] > 0 else "#0F172A",
        )

    st.markdown("---")

    # Actionable Operational Alerts
    alerts = data["alerts"]
    if k["emergency_replacements"] > 0 or k["pending_leave_risks"] > 0 or k["understaffed_shifts"] > 0:
        with st.expander("Operational Alerts & Action Queue", expanded=True):
            if k["emergency_replacements"] > 0:
                st.error(
                    f"**Emergency Replacement Needed:** {k['emergency_replacements']} shift(s) require immediate replacement. "
                    "Open **Emergency Replacement** in the sidebar to review ranked candidates."
                )
            if k["understaffed_shifts"] > 0:
                st.warning(
                    f"**Understaffed Shifts:** {k['understaffed_shifts']} shift slot(s) are currently unfilled in the selected period."
                )
            if alerts["pending_leave_risks"]:
                risk_df = pd.DataFrame(alerts["pending_leave_risks"])[
                    ["employee_name", "branch_name", "shift_date", "shift_name", "leave_type", "schedule_status"]
                ]
                risk_df.columns = ["Employee", "Branch", "Shift Date", "Shift", "Pending Leave", "Roster Status"]
                st.warning("**Pending Leave Requests Overlapping Scheduled Shifts (Not Yet Approved):**")
                st.dataframe(risk_df, use_container_width=True, hide_index=True)

    # Charts Row 1
    charts = data["charts"]
    ch1, ch2 = st.columns(2)
    with ch1:
        st.subheader("Scheduled Hours by Branch")
        df_br = pd.DataFrame(charts["hours_by_branch"])
        if not df_br.empty:
            fig = px.bar(
                df_br, x="branch", y="hours", text="hours", color="branch",
                color_discrete_sequence=["#2563EB", "#0D9488", "#7C3AED"],
            )
            fig.update_layout(showlegend=False, height=300, margin=dict(t=15, b=15, l=10, r=10), xaxis_title="", yaxis_title="Hours")
            fig.update_traces(texttemplate="%{text:.1f}h", textposition="outside")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No scheduled shifts for this selection.")

    with ch2:
        st.subheader("Scheduled Hours by Employment Type")
        df_tp = pd.DataFrame(charts["hours_by_type"])
        if not df_tp.empty:
            fig = px.pie(
                df_tp, names="employment_type", values="hours", hole=0.45,
                color_discrete_sequence=["#1E3A8A", "#0D9488", "#F59E0B"],
            )
            fig.update_layout(height=300, margin=dict(t=15, b=15, l=10, r=10))
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No scheduled shifts for this selection.")

    # Charts Row 2
    ch3, ch4 = st.columns(2)
    with ch3:
        st.subheader("Daily Shift Coverage (Filled vs Open)")
        df_day = pd.DataFrame(charts["daily_coverage"])
        if not df_day.empty and df_day["required"].sum() > 0:
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Filled", x=df_day["date"], y=df_day["filled"], marker_color="#16A34A"))
            fig.add_trace(go.Bar(name="Open / Needs Repl.", x=df_day["date"], y=df_day["open"], marker_color="#DC2626"))
            fig.update_layout(barmode="stack", height=300, margin=dict(t=15, b=15, l=10, r=10), yaxis_title="Shift Slots")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No shift coverage data for this week.")

    with ch4:
        st.subheader("Staffing Requirements vs Assigned Staff")
        df_bc = pd.DataFrame(charts["branch_coverage"])
        if not df_bc.empty:
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Required Slots", x=df_bc["branch"], y=df_bc["required"], marker_color="#94A3B8"))
            fig.add_trace(go.Bar(name="Assigned Staff", x=df_bc["branch"], y=df_bc["assigned"], marker_color="#2563EB"))
            fig.update_layout(barmode="group", height=300, margin=dict(t=15, b=15, l=10, r=10), yaxis_title="Slots")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No branch staffing comparison available.")

    # Charts Row 3: Overtime & Hour Limit Alerts
    ch5, ch6 = st.columns([1.2, 1])
    with ch5:
        st.subheader("Additional & Potential Overtime Hours by Employee")
        df_ot = pd.DataFrame(charts["ot_by_employee"])
        if not df_ot.empty:
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Additional Hours", x=df_ot["employee"], y=df_ot["additional_hours"], marker_color="#F59E0B"))
            fig.add_trace(go.Bar(name="Potential Overtime", x=df_ot["employee"], y=df_ot["potential_overtime"], marker_color="#7C3AED"))
            fig.update_layout(barmode="group", height=290, margin=dict(t=15, b=15, l=10, r=10), yaxis_title="Hours")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.success("No employees currently have additional hours or potential overtime in this week.")

    with ch6:
        st.subheader("Part-Time Staff Below Target Hours")
        pt_list = alerts["pt_below_target"]
        if pt_list:
            pt_df = pd.DataFrame(pt_list)[["full_name", "branch_name", "scheduled_hours", "target_hours", "remaining_target_hours"]]
            pt_df.columns = ["Employee", "Branch", "Scheduled", "Target", "Remaining"]
            st.dataframe(pt_df, use_container_width=True, hide_index=True, height=270)
        else:
            st.success("All active part-time staff meet their target hours.")
