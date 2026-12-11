"""Shared CSS styling, color-coded badges, and UI helper widgets for SHIFTWISE."""

from __future__ import annotations

import html
import streamlit as st

SHIFT_COLORS = {
    "Morning": ("#DBEAFE", "#1E40AF", "#93C5FD"),       # Blue
    "Afternoon": ("#FEF3C7", "#92400E", "#FCD34D"),     # Amber
    "Evening": ("#EDE9FE", "#5B21B6", "#C4B5FD"),       # Violet
    "Late Closing": ("#F3E8FF", "#6B21A8", "#D8B4FE"),  # Deep Purple
    "Off": ("#F1F5F9", "#475569", "#CBD5E1"),           # Slate Gray
    "Leave": ("#FCE7F3", "#9D174D", "#F9A8D4"),         # Rose
    "Unassigned": ("#FEE2E2", "#991B1B", "#FCA5A5"),    # Red
    "Needs Replacement": ("#FEE2E2", "#991B1B", "#EF4444"),
    "Replacement": ("#CCFBF1", "#115E59", "#5EEAD4"),   # Teal
    "Pending": ("#FFEDD5", "#9A3412", "#FDBA74"),       # Orange
}

AVAIL_COLORS = {
    "Available": ("#DCFCE7", "#166534"),
    "Preferred": ("#DBEAFE", "#1E40AF"),
    "Unavailable": ("#FEE2E2", "#991B1B"),
    "Not Specified": ("#F1F5F9", "#64748B"),
}


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
            max-width: 1400px;
        }
        .sw-header {
            background: linear-gradient(135deg, #1E3A8A 0%, #2563EB 100%);
            color: #FFFFFF;
            padding: 1rem 1.4rem;
            border-radius: 10px;
            margin-bottom: 1.2rem;
        }
        .sw-header h2 {
            margin: 0;
            font-size: 1.45rem;
            font-weight: 700;
            color: #FFFFFF;
        }
        .sw-header p {
            margin: 0.25rem 0 0 0;
            font-size: 0.9rem;
            color: #DBEAFE;
        }
        .sw-kpi-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.9rem 1rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
        }
        .sw-kpi-label {
            font-size: 0.78rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.03em;
            color: #64748B;
        }
        .sw-kpi-val {
            font-size: 1.65rem;
            font-weight: 700;
            color: #0F172A;
            margin-top: 0.15rem;
        }
        .sw-kpi-sub {
            font-size: 0.78rem;
            color: #475569;
            margin-top: 0.15rem;
        }
        .sw-legend {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 10px;
        }
        .sw-badge {
            display: inline-block;
            padding: 3px 9px;
            border-radius: 6px;
            font-size: 0.76rem;
            font-weight: 600;
            border: 1px solid transparent;
        }
        table.sw-grid {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.82rem;
            background: #FFFFFF;
        }
        table.sw-grid th {
            background: #1E3A8A;
            color: #FFFFFF;
            padding: 8px 6px;
            text-align: left;
            border: 1px solid #CBD5E1;
            font-weight: 600;
        }
        table.sw-grid td {
            padding: 6px;
            border: 1px solid #E2E8F0;
            vertical-align: top;
        }
        .sw-cell-pill {
            display: block;
            padding: 4px 6px;
            border-radius: 5px;
            margin-bottom: 3px;
            font-size: 0.76rem;
            line-height: 1.25;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_banner(title: str, subtitle: str) -> None:
    st.markdown(
        f"""
        <div class="sw-header">
            <h2>{html.escape(title)}</h2>
            <p>{html.escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def kpi_card(label: str, value: str | int | float, sub: str = "", accent: str = "#0F172A") -> None:
    st.markdown(
        f"""
        <div class="sw-kpi-card">
            <div class="sw-kpi-label">{html.escape(str(label))}</div>
            <div class="sw-kpi-val" style="color: {accent};">{html.escape(str(value))}</div>
            <div class="sw-kpi-sub">{html.escape(str(sub))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def shift_legend_html() -> str:
    items = [
        ("Morning", "Morning"),
        ("Afternoon", "Afternoon"),
        ("Evening", "Evening"),
        ("Late Closing", "Late Closing (Overnight)"),
        ("Replacement", "Replacement Shift"),
        ("Leave", "Approved Leave"),
        ("Unassigned", "Unassigned / Needs Replacement"),
        ("Off", "Off Day"),
    ]
    pills = []
    for key, label in items:
        bg, fg, bd = SHIFT_COLORS[key]
        pills.append(
            f'<span class="sw-badge" style="background:{bg};color:{fg};border-color:{bd};">{html.escape(label)}</span>'
        )
    return '<div class="sw-legend">' + "".join(pills) + "</div>"


def availability_legend_html() -> str:
    pills = []
    for status, (bg, fg) in AVAIL_COLORS.items():
        pills.append(
            f'<span class="sw-badge" style="background:{bg};color:{fg};border-color:{fg}33;">{html.escape(status)}</span>'
        )
    return '<div class="sw-legend">' + "".join(pills) + "</div>"
