"""Decimal EUR arithmetic (architecture section 7.3). Used by trusted code and the validator."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def money(value: str | int | Decimal) -> Decimal:
    if isinstance(value, float):  # pragma: no cover - guarded by callers
        raise TypeError("floats are not accepted for money")
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def eligible_amount(repair_total: Decimal, deductible: Decimal) -> Decimal:
    """max(repair - deductible, 0). No caps, depreciation or tax rules exist in the trusted policy data."""
    return max(money(repair_total) - money(deductible), Decimal("0.00")).quantize(CENT, rounding=ROUND_HALF_UP)
