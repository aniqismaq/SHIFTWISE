# SHIFTWISE — Business Requirements

## 1. Business Context
**Rasa Nusantara Kitchen** operates 3 Malaysian restaurant outlets (**KLCC Pavilion Outlet**, **Petaling Jaya SS2 Outlet**, and **Bangsar Village Outlet**) employing approximately 50 staff across Full-time, Part-time, and Temporary categories. Preparing weekly rosters manually in spreadsheets causes recurring conflicts, missed availability constraints, unmonitored overtime, and scramble during emergency absences.

## 2. Primary Objective
Eliminate repetitive manual roster preparation, enforce availability and labour-rest rules automatically, streamline leave & emergency replacement workflows, and provide transparent working-hour and overtime tracking (in Malaysian Ringgit, `RM`, and `Asia/Kuala_Lumpur` time) without unnecessary enterprise HR or payroll complexity.

## 3. Core Functional Scope
1. **Employee Registration**: Auto-generated IDs (`SW-XXXX`), duplicate prevention, multi-position skill tagging, branch assignment, target/max weekly hours, and soft deactivation that retains historical records.
2. **Employee Availability Management**: Day-by-day recurring and date-specific availability (`Available`, `Preferred`, `Unavailable`, `Not Specified`), strict non-assumption of missing availability, visual weekly availability calendar, Excel import with validation, and conflict flagging against published schedules.
3. **Branch & Shift Requirements**: Configurable branches, operating hours, shift templates (including overnight/midnight-crossing shifts and unpaid break deductions), weekday vs weekend staffing requirements, and week-to-week requirement copying.
4. **Automatic Staff Scheduling Engine**: OR-Tools CP-SAT constraint optimization separating hard rules (availability, approved leave, overlap, minimum rest period, max weekly hours, skills, active status) from soft preferences (preferred shifts/days, target hours, fair evening distribution, avoiding 6th consecutive days). Safe regeneration confirmation gate for approved/published rosters.
5. **Weekly Staff Roster**: Color-coded Employee × Monday–Sunday shift grid, daily view, multi-filter bar, and interactive Shift Detail Inspector.
6. **Leave & Unavailability Management**: Request submission, approval/rejection, risk detection for pending leave overlapping published shifts, and automatic flagging of affected shifts as `Needs Replacement` upon approval.
7. **Emergency Absence & Shift Replacement**: Post-publication absence recording, automated 10-point eligibility & suitability ranking (`Recommended`, `Conditional`, `Not Eligible` with reasons), manager confirmation/rejection, and full audit history preservation.
8. **Working Hours & Overtime Tracking**: Scheduled vs actual clock-in/out hours with break deductions and overnight math, distinction between normal, additional, potential overtime, and manager-approved overtime hours, plus Part-time target tracking.
9. **Operational Dashboard & Reporting**: Key staffing KPIs, operational alerts, 5 Plotly visualizations, and one-click Excel (`.xlsx`) & PDF (`.pdf`) exports.
