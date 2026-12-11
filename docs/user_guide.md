# SHIFTWISE — User Guide & Excel Import/Export Manual

## 1. Quick Operational Workflows

### Workflow A: Employee Registration & Availability
1. Open **Employees** → **Register New Employee**.
2. Fill in full name, employment type (`Full-time`, `Part-time`, or `Temporary`), primary position, assigned branch, target/max weekly hours, and qualified skills. Leave Employee ID automatic (`SW-XXXX`).
3. Open **Availability** → **Edit Recurring Availability** (or **Specific Date Override**) to declare each day as `Available`, `Preferred`, `Unavailable`, or `Not Specified`.
   > **Important:** Days left `Not Specified` are never auto-scheduled.
4. If an availability change conflicts with an existing `Approved` or `Published` shift, SHIFTWISE flags the conflict immediately without altering the published roster.

### Workflow B: Automatic Schedule Generation & Publication
1. Open **Branch and Shift Setup** to verify shift templates and Weekday/Weekend staffing requirements (or copy requirements from a previous week).
2. Open **Generate Schedule**, choose the Branch and Week, and click **GENERATE SCHEDULE**.
3. Review the **Generated Shifts**, **Unfilled Positions** diagnostics, **Employee Weekly Hours**, and **Optimizer Warnings**.
4. Use **Manual Adjustment** if needed (all hard constraints are validated in real time).
5. Click **APPROVE SCHEDULE** and then **PUBLISH SCHEDULE**.
6. View the published grid anytime under **Weekly Roster** (Weekly Grid View or Daily View) with color-coded shifts.

### Workflow C: Leave & Emergency Shift Replacement
1. Record leave in **Leave Requests** → **Submit Leave / Absence Request** (Pending requests appear as risk alerts without changing published rosters).
2. Approving a leave request—or reporting a sudden absence in **Emergency Replacement** → **Report Emergency Absence**—marks affected shifts as `Needs Replacement`.
3. In **Emergency Replacement** → **Find & Confirm Replacement**, review candidates ranked as `Recommended`, `Conditional`, or `Not Eligible` (with exact reasons).
4. Select an eligible candidate and click **Confirm Replacement & Update Roster** (or **Leave Shift Unfilled**). The original employee and change reason remain in **Change Audit History**.

### Workflow D: Working Hours & Overtime Review
1. Open **Working Hours** → **Manual Clock-in / Clock-out** (or **Attendance Import**).
2. Enter `Clock-in`, `Clock-out` (24-hour `HH:MM`), and `Unpaid Break (Minutes)`. Overnight shifts (e.g., `18:00` to `01:00`) are calculated automatically.
3. Review **Overview & Overtime Review**, **Part-Time Tracker**, and **Full-Time Tracker**.
4. Approve or reject **Potential Overtime** hours for manager sign-off.

### Workflow E: Dashboard & Exports
1. Open **Dashboard** and filter by Branch and Week to review coverage, leave risks, hour limits, and charts.
2. Open **Reports** to generate and download styled Excel (`.xlsx`) and PDF (`.pdf`) schedules and working-hour reports.

---

## 2. Excel Import & Export Guide
Pre-formatted templates are located in `templates/` (and downloadable from the **Reports** page):

| Template File | Required Columns | Notes |
|---|---|---|
| `templates/employee_import.xlsx` | `Name`, `Employment Type`, `Position`, `Branch`, `Weekly Hour Target`, `Maximum Hours`, `Employment Status` | Optional `Employee ID` (auto-generated if blank), `Contact Number`, `Start Date`. Rejects duplicate IDs and invalid branch/position references. |
| `templates/availability_import.xlsx` | `Employee ID`, `Date or Weekday`, `Availability Status` | Supports `Monday`–`Sunday` or `YYYY-MM-DD`, optional `Available from` / `Available until` (`HH:MM`), and `Preferred Shift`. |
| `templates/attendance_import.xlsx` | `Employee ID`, `Date`, `Clock-in`, `Clock-out` | Supports `.xlsx` and `.csv`. Optional `Break Duration` (minutes). Handles overnight shifts automatically. |

Every upload is validated row-by-row before committing; invalid rows are reported in an explicit error table rather than silently skipped.
