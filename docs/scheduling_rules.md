# SHIFTWISE — Scheduling Rules & Algorithm Explanation

## 1. Plain-Language Explanation for Restaurant Managers
Think of SHIFTWISE's scheduling engine like a tireless assistant who builds the weekly roster by checking every employee against a strict safety checklist first, and then picking the fairest, happiest combination possible:

1. **Safety Checklist (Never Broken):**
   - Only **Active** staff who are **qualified** for that job role (e.g., Kitchen Crew, Cashier, Shift Supervisor) can be placed on a shift.
   - Staff are only scheduled on days and hours where they have explicitly confirmed they are **Available** or **Preferred**. If an employee's availability is **Not Specified** or **Unavailable**, SHIFTWISE will never guess or schedule them.
   - Staff on **Approved Leave** are automatically excluded. (Pending leave requests do not block the roster yet, but are highlighted as risks.)
   - No employee can be double-booked on overlapping shifts (even across branches), exceed their **Maximum Weekly Hours**, or work back-to-back shifts without at least **11 hours of rest** (e.g., finishing a 01:00 AM closing shift and opening at 08:00 AM).
   - If not enough eligible staff exist for a shift, SHIFTWISE leaves that slot **Unfilled** and explains exactly why—never silently breaking a rule.

2. **Smart Preferences (Best-Fit Optimization):**
   - Gives priority to shifts and days an employee marked as **Preferred**.
   - Helps **Full-time** and **Part-time** staff hit their target weekly hours without pushing anyone into unnecessary overtime.
   - Balances late evening shifts fairly and avoids scheduling someone 6+ consecutive days when alternatives exist.

## 2. Technical CP-SAT Formulation (`scheduling_engine/optimizer.py`)
SHIFTWISE models weekly scheduling as a **Constraint Programming (CP-SAT)** problem using Google OR-Tools:

- **Decision Variables:**
  - $x_{e,s} \in \{0, 1\}$ for each hard-eligible `(employee e, shift slot s)` pair.
  - $u_s \in \{0, 1\}$ slack variable indicating whether slot $s$ remains `Unfilled`.
  - $w_{e,d} \in \{0, 1\}$ indicating whether employee $e$ works on day $d \in \{0..6\}$.
  - $\text{under}_e, \text{over}_e \in \mathbb{Z}_{\ge 0}$ measuring deviation from `target_weekly_hours` in 30-minute units.

- **Hard Constraints:**
  1. **Slot Coverage:** $\sum_{e} x_{e,s} + u_s = 1 \quad \forall s$
  2. **No Overlap & Minimum Rest:** For any pair $(s_1, s_2)$ where intervals overlap or the gap is $< \text{min\_rest\_hours}$ (11.0h default), $x_{e,s_1} + x_{e,s_2} \le 1$.
  3. **Weekly Hour Cap:** $\sum_s \text{minutes}(s) \cdot x_{e,s} + \text{locked\_minutes}_e \le \text{max\_minutes}_e$.
  4. **Max Consecutive Days:** Rolling window sum over $w_{e,d}$ capped at `max_consecutive_days` (6 default).

- **Objective Function (Minimize):**
  $$\sum_s 100000 \cdot u_s + \sum_e \left( W_{\text{under}}(e)\cdot \text{under}_e + 90\cdot \text{over}_e + 200\cdot \text{excessLate}_e + 400\cdot \text{sixthDay}_e \right) - \sum_{e,s} \text{prefBonus}_{e,s} \cdot x_{e,s}$$

## 3. Shift Replacement Ranking (`modules/replacements.py`)
When an employee takes emergency leave or an approved leave affects a published shift, SHIFTWISE evaluates every active employee across 10 rules and classifies them into:
- **Recommended:** Fully available, qualified, same branch, no overlap/rest conflict, and stays within target hours.
- **Conditional:** Eligible under hard rules, but triggers additional hours above target (requiring review), cross-branch transfer, or has a pending leave warning.
- **Not Eligible:** Blocked by approved leave, missing skill, already scheduled/rest violation, exceeds max weekly hours, or unavailable—with the exact reason displayed.
