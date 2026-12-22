"""Regression test: Numeric columns arrive as Decimal and must still score."""
import unittest
from decimal import Decimal

from models import DebtModel, UserModel
from services.analytics_service import AnalyticsService


class HealthScoreTest(unittest.TestCase):
    def test_scores_decimal_columns(self):
        user = UserModel(
            id=1,
            monthly_income=Decimal("154166.67"),
            monthly_expenses=Decimal("91925.00"),
            emergency_fund_balance=Decimal("185000.00"),
            debts=[DebtModel(minimum_payment=Decimal("63925.00"))],
        )
        result = AnalyticsService.compute_health_score(user)
        self.assertAlmostEqual(result["health_score"], 52.79, places=2)
        self.assertEqual(result["rating"], "fair")


if __name__ == "__main__":
    unittest.main()
