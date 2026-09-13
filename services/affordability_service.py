from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List

TWO_PLACES = Decimal("0.01")


def _to_decimal(value: Any) -> Decimal:
    """Coerce any numeric input to Decimal without going through binary float error.

    Converting via str() (rather than Decimal(float)) avoids baking in IEEE-754
    representation artifacts. A Decimal input is returned as-is.
    """
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class AffordabilityService:
    """20/4/10 auto financing rule validation (Decimal-precise)."""

    DOWN_PAYMENT_MIN_PERCENT: Decimal = Decimal("20")
    MAX_LOAN_TERM_MONTHS: int = 48  # the "4-year rule" itself
    MAX_AUTO_COST_INCOME_PERCENT: Decimal = Decimal("10")

    # A separate, outer sanity bound — independent of the 48-month "4-year
    # rule" above, which is a *business* threshold a loan can legitimately
    # fail. This is a hard input ceiling that exists purely to keep
    # (1 + monthly_rate) ** loan_term_months inside sane magnitudes; mirrored
    # by AutoAffordabilityRequest.loan_term_months's `le` constraint in
    # schemas.py as defense-in-depth for callers that bypass the API schema.
    ABSOLUTE_MAX_LOAN_TERM_MONTHS: int = 120

    @classmethod
    def _monthly_loan_payment(
        cls,
        loan_amount: Decimal,
        annual_interest_rate: Decimal,
        loan_term_months: int,
    ) -> Decimal:
        if loan_amount <= 0:
            return Decimal("0")

        if annual_interest_rate == 0:
            payment = loan_amount / Decimal(loan_term_months)
        else:
            monthly_rate = annual_interest_rate / Decimal("100") / Decimal("12")
            factor = (Decimal("1") + monthly_rate) ** loan_term_months
            denominator = factor - Decimal("1")
            if denominator == 0:
                # An interest rate small enough (relative to the term) that
                # (1 + monthly_rate) ** term rounds back to exactly 1 at the
                # current Decimal precision. Falls back to straight-line
                # amortization rather than dividing by zero.
                payment = loan_amount / Decimal(loan_term_months)
            else:
                payment = loan_amount * monthly_rate * factor / denominator

        if not payment.is_finite():
            raise ValueError(
                "Computed monthly payment is not a finite number; check input magnitudes."
            )

        return payment

    @classmethod
    def evaluate_auto_affordability(
        cls,
        gross_monthly_income: Any,
        vehicle_price: Any,
        down_payment: Any,
        loan_term_months: int,
        annual_interest_rate: Any,
        estimated_monthly_insurance: Any = 0,
        estimated_monthly_maintenance: Any = 0,
    ) -> Dict[str, Any]:
        gross_monthly_income = _to_decimal(gross_monthly_income)
        vehicle_price = _to_decimal(vehicle_price)
        down_payment = _to_decimal(down_payment)
        annual_interest_rate = _to_decimal(annual_interest_rate)
        estimated_monthly_insurance = _to_decimal(estimated_monthly_insurance)
        estimated_monthly_maintenance = _to_decimal(estimated_monthly_maintenance)

        if not isinstance(loan_term_months, int) or isinstance(loan_term_months, bool):
            raise ValueError("loan_term_months must be an integer number of months")
        if loan_term_months <= 0:
            raise ValueError("loan_term_months must be a positive integer")
        if loan_term_months > cls.ABSOLUTE_MAX_LOAN_TERM_MONTHS:
            raise ValueError(
                f"loan_term_months cannot exceed {cls.ABSOLUTE_MAX_LOAN_TERM_MONTHS} months"
            )
        if down_payment > vehicle_price:
            raise ValueError("down_payment cannot exceed vehicle_price")

        down_payment_percent = (
            (down_payment / vehicle_price) * Decimal("100") if vehicle_price > 0 else Decimal("0")
        )
        loan_amount = vehicle_price - down_payment
        monthly_payment = cls._monthly_loan_payment(loan_amount, annual_interest_rate, loan_term_months)
        total_monthly_auto_cost = (
            monthly_payment + estimated_monthly_insurance + estimated_monthly_maintenance
        )
        max_allowed_monthly_auto_cost = gross_monthly_income * (
            cls.MAX_AUTO_COST_INCOME_PERCENT / Decimal("100")
        )

        rule_down_payment = down_payment_percent >= cls.DOWN_PAYMENT_MIN_PERCENT
        rule_loan_term = loan_term_months <= cls.MAX_LOAN_TERM_MONTHS
        rule_income_cap = total_monthly_auto_cost <= max_allowed_monthly_auto_cost

        recommendations: List[str] = []
        if not rule_down_payment:
            required_down = vehicle_price * (cls.DOWN_PAYMENT_MIN_PERCENT / Decimal("100"))
            recommendations.append(
                f"Increase down payment to at least ₹{_quantize(required_down):,.0f} "
                "(20% of vehicle price)."
            )
        if not rule_loan_term:
            recommendations.append(
                f"Reduce loan term to {cls.MAX_LOAN_TERM_MONTHS} months or fewer (4-year rule)."
            )
        if not rule_income_cap:
            recommendations.append(
                f"Reduce total monthly auto costs to ₹{_quantize(max_allowed_monthly_auto_cost):,.0f} "
                "(10% of gross monthly income)."
            )

        return {
            "is_affordable": rule_down_payment and rule_loan_term and rule_income_cap,
            "rules": {
                "down_payment_20_percent": {
                    "passed": rule_down_payment,
                    "required_percent": _quantize(cls.DOWN_PAYMENT_MIN_PERCENT),
                    "actual_percent": _quantize(down_payment_percent),
                },
                "loan_term_4_years": {
                    "passed": rule_loan_term,
                    "max_months": cls.MAX_LOAN_TERM_MONTHS,
                    "actual_months": loan_term_months,
                },
                "total_cost_10_percent_income": {
                    "passed": rule_income_cap,
                    "max_percent": _quantize(cls.MAX_AUTO_COST_INCOME_PERCENT),
                    "actual_monthly_cost": _quantize(total_monthly_auto_cost),
                    "max_allowed_monthly_cost": _quantize(max_allowed_monthly_auto_cost),
                },
            },
            "monthly_payment": _quantize(monthly_payment),
            "total_monthly_auto_cost": _quantize(total_monthly_auto_cost),
            "max_allowed_monthly_auto_cost": _quantize(max_allowed_monthly_auto_cost),
            "recommendations": recommendations,
        }
