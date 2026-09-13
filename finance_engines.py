from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Literal, Optional, Tuple

TWO_PLACES = Decimal("0.01")

SlabTable = List[Tuple[Decimal, Optional[Decimal], Decimal]]


def _to_decimal(value: Any) -> Decimal:
    """Coerce any numeric input to Decimal without going through binary float error.

    Converting via str() (rather than Decimal(float)) avoids baking in IEEE-754
    representation artifacts, e.g. Decimal(1200000.10) != Decimal("1200000.10").
    A Decimal input is returned as-is (it's already exact).
    """
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class TaxEngine:
    """Versioned, Decimal-precise Indian new-regime tax computation engine.

    Slab tables are keyed by assessment year under TAX_TABLES so a future
    budget's slab changes are a data update, never a code change.
    """

    STANDARD_DEDUCTION: Decimal = Decimal("75000")
    SECTION_87A_REBATE_LIMIT: Decimal = Decimal("1200000")
    SECTION_87A_MAX_REBATE: Decimal = Decimal("60000")
    HEALTH_EDUCATION_CESS_RATE: Decimal = Decimal("0.04")
    DEFAULT_REGIME_YEAR: str = "2026-27"

    # (lower, upper, rate) — upper=None marks the open-ended top slab.
    TAX_TABLES: Dict[str, SlabTable] = {
        "2026-27": [
            (Decimal("0"), Decimal("400000"), Decimal("0.00")),
            (Decimal("400000"), Decimal("800000"), Decimal("0.05")),
            (Decimal("800000"), Decimal("1200000"), Decimal("0.10")),
            (Decimal("1200000"), Decimal("1600000"), Decimal("0.15")),
            (Decimal("1600000"), Decimal("2000000"), Decimal("0.20")),
            (Decimal("2000000"), Decimal("2400000"), Decimal("0.25")),
            (Decimal("2400000"), None, Decimal("0.30")),
        ],
    }

    @classmethod
    def _slabs_for(cls, regime_year: str) -> SlabTable:
        try:
            return cls.TAX_TABLES[regime_year]
        except KeyError as exc:
            available = ", ".join(sorted(cls.TAX_TABLES))
            raise ValueError(
                f"Unknown regime_year {regime_year!r}. Available: {available}"
            ) from exc

    @classmethod
    def compute_tax(
        cls,
        annual_gross_income: Any,
        regime_year: str = DEFAULT_REGIME_YEAR,
    ) -> Dict[str, Any]:
        gross_income = _to_decimal(annual_gross_income)
        if gross_income < 0:
            raise ValueError("annual_gross_income must be non-negative")

        slabs = cls._slabs_for(regime_year)

        taxable_income = max(Decimal("0"), gross_income - cls.STANDARD_DEDUCTION)

        slab_breakdown: List[Dict[str, Any]] = []
        tax_before_rebate = Decimal("0")

        for lower, upper, rate in slabs:
            if taxable_income <= lower:
                break

            slab_cap = upper if upper is not None else taxable_income
            slab_amount = min(taxable_income, slab_cap) - lower
            if slab_amount <= 0:
                continue

            slab_tax = slab_amount * rate
            tax_before_rebate += slab_tax
            slab_breakdown.append(
                {
                    "lower": _quantize(lower),
                    "upper": _quantize(upper) if upper is not None else None,
                    "rate_percent": _quantize(rate * 100),
                    "taxable_amount": _quantize(slab_amount),
                    "tax": _quantize(slab_tax),
                }
            )

        # Section 87A: eligibility is keyed on TAXABLE income (post standard
        # deduction), never gross income — a gross-income check wrongly denies
        # the rebate to anyone whose gross falls in the ~12.0L-12.75L band
        # whose taxable income is nonetheless at or under the 12L threshold.
        rebate_eligible = taxable_income <= cls.SECTION_87A_REBATE_LIMIT
        marginal_relief_applied = False

        if rebate_eligible:
            rebate = min(tax_before_rebate, cls.SECTION_87A_MAX_REBATE)
            tax_after_rebate = tax_before_rebate - rebate
        else:
            rebate = Decimal("0")
            # Statutory marginal relief: just above the rebate threshold, tax
            # payable is capped at the amount of income earned over the
            # threshold, so a rupee of extra income can never cost more than
            # a rupee of extra tax (no "cliff" at exactly taxable_income ==
            # 12,00,000).
            excess_over_limit = taxable_income - cls.SECTION_87A_REBATE_LIMIT
            capped_tax = min(tax_before_rebate, excess_over_limit)
            marginal_relief_applied = capped_tax < tax_before_rebate
            tax_after_rebate = capped_tax

        net_tax_before_cess = max(Decimal("0"), tax_after_rebate)
        cess = net_tax_before_cess * cls.HEALTH_EDUCATION_CESS_RATE
        final_tax = _quantize(net_tax_before_cess + cess)

        effective_rate = (
            _quantize((final_tax / gross_income) * Decimal("100"))
            if gross_income > 0
            else Decimal("0.00")
        )

        return {
            "regime": f"new_fy_{regime_year.replace('-', '_')}",
            "regime_year": regime_year,
            "annual_gross_income": _quantize(gross_income),
            "standard_deduction": _quantize(cls.STANDARD_DEDUCTION),
            "taxable_income": _quantize(taxable_income),
            "tax_before_rebate": _quantize(tax_before_rebate),
            "section_87a_rebate": _quantize(rebate),
            "marginal_relief_applied": marginal_relief_applied,
            "net_tax_before_cess": _quantize(net_tax_before_cess),
            "health_and_education_cess": _quantize(cess),
            "final_tax": final_tax,
            "effective_tax_rate_percent": effective_rate,
            "slab_breakdown": slab_breakdown,
            "rebate_eligible": rebate_eligible,
        }


class DebtOptimizerEngine:
    """Snowball and Avalanche debt payoff ordering strategies (Decimal-precise)."""

    @staticmethod
    def optimize(
        debts: List[Dict[str, Any]],
        strategy: Literal["snowball", "avalanche"] = "avalanche",
    ) -> Dict[str, Any]:
        if strategy not in ("snowball", "avalanche"):
            raise ValueError("strategy must be 'snowball' or 'avalanche'")

        if not debts:
            return {
                "strategy": strategy,
                "optimized_order": [],
                "total_debt": Decimal("0.00"),
                "total_minimum_payment": Decimal("0.00"),
            }

        validated: List[Dict[str, Any]] = []
        for debt in debts:
            try:
                balance = _to_decimal(debt.get("remaining_balance", 0))
                rate = _to_decimal(debt.get("interest_rate", 0))
                payment = _to_decimal(debt.get("minimum_payment", 0))
            except ValueError as exc:
                raise ValueError(
                    f"Invalid numeric field on debt {debt.get('name')!r}: {exc}"
                ) from exc

            if balance <= 0 or payment <= 0:
                raise ValueError(
                    "Each debt requires positive remaining_balance and minimum_payment"
                )
            validated.append(
                {**debt, "remaining_balance": balance, "interest_rate": rate, "minimum_payment": payment}
            )

        if strategy == "snowball":
            sorted_debts = sorted(validated, key=lambda d: d["remaining_balance"])
        else:  # avalanche
            sorted_debts = sorted(
                validated,
                key=lambda d: (-d["interest_rate"], d["remaining_balance"]),
            )

        optimized_order = [
            {
                "priority": index + 1,
                "id": debt.get("id"),
                "name": debt.get("name"),
                "remaining_balance": _quantize(debt["remaining_balance"]),
                "interest_rate": _quantize(debt["interest_rate"]),
                "minimum_payment": _quantize(debt["minimum_payment"]),
            }
            for index, debt in enumerate(sorted_debts)
        ]

        total_debt = sum((d["remaining_balance"] for d in sorted_debts), Decimal("0"))
        total_minimum_payment = sum((d["minimum_payment"] for d in sorted_debts), Decimal("0"))

        return {
            "strategy": strategy,
            "optimized_order": optimized_order,
            "total_debt": _quantize(total_debt),
            "total_minimum_payment": _quantize(total_minimum_payment),
        }
