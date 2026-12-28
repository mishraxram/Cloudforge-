"""Cost estimation and budget guards.

Prices are always the *current* ones returned by a provider adapter (live
catalog / marketplace search). This module never hardcodes a provider price
as if it were permanent -- the numbers in provider fixtures labelled MOCK
are illustrative only.

Honesty rules (Phase 1):

- The estimate is broken into buckets: compute, ephemeral storage,
  persistent storage, network, and unknowns. A bucket the provider did not
  report is `None` ("unknown -- the provider may bill for this separately"),
  never silently treated as free.
- A budget cap is a **client-side estimate ceiling**. It is NOT a
  provider-enforced invoice limit: hourly prices drift, storage bills while
  stopped on some providers, and bandwidth/fees can exceed the estimate.
  The messages here say so plainly.
- Paid provisioning requires a finite positive cap by default. "No cap" is
  only available through the explicit, warning-bearing
  `allow_uncapped=True` opt-in (advanced).
"""
from __future__ import annotations

import math

from .errors import BudgetExceeded


def validate_amount(value, name: str, *, allow_none: bool = False,
                    allow_zero: bool = True) -> float:
    """Validate a monetary/quantity input; return it as float.

    Review fix (unknown/non-finite pricing): NaN and infinities must never
    flow into estimates or budget comparisons -- NaN comparisons are all
    False, which would silently wave an invalid cap or price through.
    ``None`` means "unknown" and is only acceptable where the caller
    explicitly allows an unknown bucket. Negative values are rejected.
    Zero is rejected only when ``allow_zero=False`` (e.g. a budget cap,
    where 0 is the legacy "unset" sentinel handled by check_budget).
    """
    if value is None:
        if allow_none:
            return None  # type: ignore[return-value]
        raise BudgetExceeded(
            f"Unknown {name}: no value was reported, so it cannot be "
            "treated as zero-cost. Re-run offer selection to fetch a "
            "current price; nothing was provisioned."
        )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetExceeded(f"Invalid {name}: {value!r} is not a number.")
    amount = float(value)
    if not math.isfinite(amount):
        raise BudgetExceeded(
            f"Invalid {name}: {value!r} is not finite (NaN/infinity are "
            "never valid prices or budget caps)."
        )
    if amount < 0:
        raise BudgetExceeded(f"Invalid {name}: {amount} must not be negative.")
    if amount == 0 and not allow_zero:
        raise BudgetExceeded(f"Invalid {name}: must be greater than zero.")
    return amount


def estimate(hourly_usd: float, hours_per_day: float = 24.0, days: int = 30,
             storage_usd_per_day: float = 0.0,
             persistent_storage_usd_per_day: float | None = None,
             network_usd_per_day: float | None = None) -> dict:
    """Cost breakdown for an instance.

    Buckets the caller does not know about stay ``None`` (unknown) instead
    of 0 -- callers must pass real provider-reported figures or leave the
    bucket unknown. Legacy keys (``hourly_usd``, ``per_day_usd``,
    ``per_30_days_usd``) are kept for backward compatibility and cover
    compute + explicitly reported storage only.
    """
    # Review fix: validate every monetary input. An unknown (None), NaN,
    # infinite, or negative price can never become an estimate -- and can
    # therefore never silently pass a budget check downstream.
    hourly_usd = validate_amount(hourly_usd, "hourly price")
    hours_per_day = validate_amount(hours_per_day, "hours per day",
                                    allow_zero=False)
    if isinstance(days, bool) or not isinstance(days, (int, float)) \
            or not math.isfinite(float(days)) or float(days) <= 0:
        raise BudgetExceeded(f"Invalid days: {days!r} must be a positive number.")
    days = int(days)
    storage_usd_per_day = validate_amount(storage_usd_per_day,
                                          "storage price per day")
    persistent_storage_usd_per_day = validate_amount(
        persistent_storage_usd_per_day, "persistent storage price per day",
        allow_none=True)
    network_usd_per_day = validate_amount(
        network_usd_per_day, "network price per day", allow_none=True)
    compute_daily = hourly_usd * hours_per_day
    eph_daily = storage_usd_per_day
    known_daily = compute_daily + eph_daily
    for extra in (persistent_storage_usd_per_day, network_usd_per_day):
        if extra is not None:
            known_daily += extra
    unknowns = []
    if persistent_storage_usd_per_day is None:
        unknowns.append("persistent storage (may bill while stopped)")
    if network_usd_per_day is None:
        unknowns.append("network/bandwidth")
    unknowns.append("provider fees/taxes not quoted in the hourly price")
    return {
        "hourly_usd": round(hourly_usd, 4),
        "per_day_usd": round(known_daily, 2),
        "per_30_days_usd": round(known_daily * days, 2),
        "breakdown_per_30_days_usd": {
            "compute": round(compute_daily * days, 2),
            "storage_ephemeral": round(eph_daily * days, 2),
            "storage_persistent": (
                round(persistent_storage_usd_per_day * days, 2)
                if persistent_storage_usd_per_day is not None else None),
            "network": (
                round(network_usd_per_day * days, 2)
                if network_usd_per_day is not None else None),
            "unknown": unknowns,
        },
        "assumptions": (
            f"{hours_per_day} h/day x {days} days, plus "
            f"${storage_usd_per_day:.2f}/day storage. Stopped instances may "
            "still bill storage -- check your provider."
        ),
        "disclaimer": (
            "Client-side estimate only. This is NOT a provider-enforced "
            "invoice ceiling: prices can drift between selection and "
            "billing, and storage/network/fees may be billed separately."
        ),
    }


def check_budget(hourly_usd: float, budget_cap_usd: float,
                 hours_per_day: float = 24.0, days: int = 30,
                 *, allow_uncapped: bool = False,
                 storage_usd_per_day: float = 0.0,
                 persistent_storage_usd_per_day: float | None = None,
                 network_usd_per_day: float | None = None) -> dict:
    """Return the estimate, or raise BudgetExceeded if over the cap.

    A finite positive cap is required by default. `budget_cap_usd <= 0`
    raises unless the caller explicitly opted into uncapped provisioning
    via `allow_uncapped=True` (advanced; the CLI surfaces a conspicuous
    warning for this). Zero no longer silently means "no cap".
    """
    est = estimate(hourly_usd, hours_per_day=hours_per_day, days=days,
                   storage_usd_per_day=storage_usd_per_day,
                   persistent_storage_usd_per_day=persistent_storage_usd_per_day,
                   network_usd_per_day=network_usd_per_day)
    # Review fix: a NaN cap would make every comparison False (silently
    # pass); an infinite cap is an uncapped budget in disguise. Both are
    # rejected outright -- uncapped provisioning requires the explicit
    # allow_uncapped opt-in, never a magic float.
    if budget_cap_usd is not None:
        if isinstance(budget_cap_usd, bool) \
                or not isinstance(budget_cap_usd, (int, float)) \
                or not math.isfinite(float(budget_cap_usd)):
            raise BudgetExceeded(
                f"Invalid budget cap: {budget_cap_usd!r}. The cap must be "
                "a finite number (NaN/infinity are rejected); for genuinely "
                "uncapped provisioning use the explicit advanced opt-in."
            )
        if budget_cap_usd < 0:
            raise BudgetExceeded(
                f"Invalid budget cap: {budget_cap_usd} is negative."
            )
    if budget_cap_usd is None or budget_cap_usd <= 0:
        if not allow_uncapped:
            raise BudgetExceeded(
                "No finite budget cap set. Paid provisioning requires a "
                "positive --budget-cap (USD per 30 days) so a drifting "
                "marketplace price cannot bill you without limit. "
                "Set one explicitly, or pass the advanced "
                "--allow-uncapped-budget opt-in if you accept unbounded "
                "spend (a warning is shown for that path). Note the cap is "
                "a client-side estimate ceiling, not a provider invoice "
                "limit."
            )
        return est
    if est["per_30_days_usd"] > budget_cap_usd:
        raise BudgetExceeded(
            f"Estimated ${est['per_30_days_usd']:.2f}/30 days exceeds your "
            f"budget cap of ${budget_cap_usd:.2f}. Choose a cheaper GPU, "
            "fewer hours/day, or raise the cap explicitly. The cap is a "
            "client-side estimate, not a provider-enforced invoice ceiling: "
            "storage/network/fees may add more."
        )
    return est
