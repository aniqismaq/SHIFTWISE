# SHIFTWISE — Portfolio Case Study

## Executive Summary
**SHIFTWISE** is a practical workforce scheduling, availability management, and shift replacement automation application built for a multi-branch Malaysian restaurant scenario (**Rasa Nusantara Kitchen**, 3 outlets, 50 staff). Instead of error-prone spreadsheet rosters or bloated enterprise HR suites, SHIFTWISE combines a normalized SQLite database, a **Google OR-Tools CP-SAT** constraint optimizer, and an interactive **Streamlit** operations UI.

## Problem Statement
Restaurant managers spend hours every week reconciling full-time contracts, part-time availability, multi-role qualifications, rest periods after late closing shifts, and last-minute absences across spreadsheets—frequently resulting in double-bookings, accidental overtime, or unstaffed shifts.

## Solution Architecture
1. **Strict Availability & Safety Layer (`scheduling_engine/constraints.py`):** Treats missing or `Not Specified` availability as non-schedulable, enforces full shift-window coverage (including overnight shifts crossing midnight), checks approved leave, enforces an 11-hour minimum rest period, and caps weekly hours.
2. **CP-SAT Roster Optimization (`scheduling_engine/optimizer.py`):** Separates unbreakable hard constraints from soft fairness and preference objectives, solving 3 branch rosters (72–104 shift slots each) in ~1.4–10.2 seconds while surfacing explicit diagnostics for any understaffed slot.
3. **Post-Publication Resilience (`modules/leave_management.py`, `modules/replacements.py`):** Isolates pending leave as risk alerts, flags affected shifts automatically when leave or emergency absences are approved, ranks replacement candidates (`Recommended`, `Conditional`, `Not Eligible`) with clear explanations, and preserves full audit history.
4. **Hours & Reporting (`modules/working_hours.py`, `modules/reporting.py`):** Tracks scheduled vs actual clock-in/out hours with unpaid break deductions, overnight calculations, part-time targets, and manager-reviewed potential overtime, exporting directly to styled Excel (`.xlsx`) and PDF (`.pdf`).

## Verified Outcomes
- **16/16 automated pytest tests passing** across scheduling constraints, leave workflows, replacement ranking, employee validation, working hours, and Excel import validation.
- **50-employee, 3-branch Malaysian restaurant simulation** verified end-to-end in the live Streamlit interface with zero runtime errors.
