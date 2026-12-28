"""Cost estimation and budget guards.

Prices are always the *current* ones returned by a provider adapter (live
catalog / marketplace search). This module never hardcodes a provider price
as if it were permanent -- the numbers in provider fixtures labelled MOCK
are illustrative only.
"""
from __future__ import annotations

from .errors import BudgetExceeded


def estimate(hourly_usd: float, hours_per_day: float = 24.0, days: int = 30,
             storage_usd_per_day: float = 0.0) -> dict:
    daily = hourly_usd * hours_per_day + storage_usd_per_day
    return {
        "hourly_usd": round(hourly_usd, 4),
        "per_day_usd": round(daily, 2),
        "per_30_days_usd": round(daily * days, 2),
        "assumptions": (
            f"{hours_per_day} h/day x {days} days, plus "
            f"${storage_usd_per_day:.2f}/day storage. Stopped instances may "
            "still bill storage -- check your provider."
        ),
    }


def check_budget(hourly_usd: float, budget_cap_usd: float,
                 hours_per_day: float = 24.0, days: int = 30) -> dict:
    """Return the estimate, or raise BudgetExceeded if over the cap.

    `budget_cap_usd == 0` means 'no cap set' (wizard asks for one).
    """
    est = estimate(hourly_usd, hours_per_day=hours_per_day, days=days)
    if budget_cap_usd > 0 and est["per_30_days_usd"] > budget_cap_usd:
        raise BudgetExceeded(
            f"Estimated ${est['per_30_days_usd']:.2f}/30 days exceeds your "
            f"budget cap of ${budget_cap_usd:.2f}. Choose a cheaper GPU, "
            "fewer hours/day, or raise the cap explicitly."
        )
    return est
