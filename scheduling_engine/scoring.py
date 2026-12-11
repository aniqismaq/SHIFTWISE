"""Configurable soft-preference scoring weights for SHIFTWISE CP-SAT optimizer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScoringWeights:
    """Penalty and bonus weights (integer scaled for OR-Tools CP-SAT)."""

    unfilled_slot_penalty: int = 100_000
    preferred_shift_bonus: int = 300
    preferred_day_bonus: int = 150
    cross_branch_penalty: int = 500
    # Scaled per 30-minute block (0.5h) to keep CP-SAT objective integers clean
    under_target_per_half_hour_ft: int = 55
    under_target_per_half_hour_pt: int = 65
    under_target_per_half_hour_temp: int = 30
    over_target_per_half_hour: int = 90
    excess_evening_penalty: int = 200
    sixth_day_penalty: int = 400
    fair_shift_spread_penalty: int = 35
    trainee_pairing_penalty: int = 40

    def under_target_weight(self, employment_type: str) -> int:
        if employment_type == "Full-time":
            return self.under_target_per_half_hour_ft
        if employment_type == "Part-time":
            return self.under_target_per_half_hour_pt
        return self.under_target_per_half_hour_temp
