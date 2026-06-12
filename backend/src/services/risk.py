"""Risk Engine implementation.

Provides the abstract RiskEngine protocol and the concrete DefaultRiskEngine
that enforces position sizing and risk rules.
"""

import logging
from abc import ABC, abstractmethod

from src.models.portfolio import Portfolio
from src.models.recommendation import DraftRecommendation
from src.models.risk import RiskResult, RiskViolation

logger = logging.getLogger(__name__)


class RiskEngine(ABC):
    """Validates recommendations against position sizing and risk rules.

    Rules enforced:
    - Max position size: 50% of total account value
    - Cash reserve: min 10% of total account value after purchase
    - Max positions: 3 distinct open positions
    - Fee ratio: max 1% of position value
    """

    @abstractmethod
    def validate(
        self, recommendation: DraftRecommendation, portfolio: Portfolio
    ) -> RiskResult:
        """Validate a draft recommendation against all risk rules.

        Evaluates ALL rules and enumerates each violation before rejecting.

        Args:
            recommendation: The draft recommendation to validate.
            portfolio: Current portfolio state.

        Returns:
            RiskResult indicating approved/rejected with violation details.
        """
        ...


class DefaultRiskEngine(RiskEngine):
    """Concrete risk engine that enforces position sizing rules.

    Evaluates ALL rules regardless of earlier failures, collecting every
    violation before returning a combined result. Logs violations via
    Python logging (Recommendation Store integration is deferred).

    Args:
        max_position_pct: Maximum allowed position value as % of total account.
        cash_reserve_pct: Minimum cash reserve as % of total account after purchase.
        max_positions: Maximum number of distinct open positions allowed.
        max_fee_ratio_pct: Maximum fee ratio as % of position value.
    """

    def __init__(
        self,
        max_position_pct: float = 50.0,
        cash_reserve_pct: float = 10.0,
        max_positions: int = 3,
        max_fee_ratio_pct: float = 1.0,
    ) -> None:
        self._max_position_pct = max_position_pct
        self._cash_reserve_pct = cash_reserve_pct
        self._max_positions = max_positions
        self._max_fee_ratio_pct = max_fee_ratio_pct

    def validate(
        self, recommendation: DraftRecommendation, portfolio: Portfolio
    ) -> RiskResult:
        """Validate a draft recommendation against all risk rules.

        Evaluates ALL rules and enumerates each violation before rejecting.
        """
        violations: list[RiskViolation] = []

        position_value = recommendation.suggested_allocation_gbp
        total_value = portfolio.total_value

        # Rule 1: Position value must not exceed max_position_pct of total account value
        violations.extend(
            self._check_max_position(position_value, total_value)
        )

        # Rule 2: Remaining cash after purchase must be >= cash_reserve_pct of total account
        violations.extend(
            self._check_cash_reserve(recommendation, portfolio, total_value)
        )

        # Rule 3: Distinct open positions must not exceed max_positions
        violations.extend(
            self._check_max_positions(recommendation, portfolio)
        )

        # Rule 4: Fee ratio must not exceed max_fee_ratio_pct of position value
        violations.extend(
            self._check_fee_ratio(recommendation)
        )

        approved = len(violations) == 0

        if not approved:
            self._log_violations(recommendation, portfolio, violations)

        return RiskResult(
            approved=approved,
            violations=violations,
            ticker=recommendation.ticker,
            recommendation_value_gbp=position_value,
            portfolio_value_gbp=total_value,
        )

    def _check_max_position(
        self, position_value: float, total_value: float
    ) -> list[RiskViolation]:
        """Check if position value exceeds max allowed percentage of account."""
        if total_value == 0:
            # If total account value is 0, any position > 0 violates
            if position_value > 0:
                return [
                    RiskViolation(
                        rule="max_position_pct",
                        description=(
                            f"Position value £{position_value:.2f} exceeds "
                            f"{self._max_position_pct}% of total account value £{total_value:.2f} "
                            f"(max allowed: £0.00)"
                        ),
                        computed_value=100.0,
                        threshold=self._max_position_pct,
                    )
                ]
            return []

        position_pct = (position_value / total_value) * 100
        max_allowed = (self._max_position_pct / 100) * total_value

        if position_pct > self._max_position_pct:
            return [
                RiskViolation(
                    rule="max_position_pct",
                    description=(
                        f"Position value £{position_value:.2f} is "
                        f"{position_pct:.1f}% of total account value £{total_value:.2f} "
                        f"(max allowed: {self._max_position_pct}% = £{max_allowed:.2f})"
                    ),
                    computed_value=position_pct,
                    threshold=self._max_position_pct,
                )
            ]
        return []

    def _check_cash_reserve(
        self,
        recommendation: DraftRecommendation,
        portfolio: Portfolio,
        total_value: float,
    ) -> list[RiskViolation]:
        """Check if remaining cash after purchase meets minimum reserve."""
        purchase_cost = recommendation.suggested_allocation_gbp + recommendation.estimated_fees
        remaining_cash = portfolio.available_cash - purchase_cost
        min_required_cash = (self._cash_reserve_pct / 100) * total_value

        if remaining_cash < min_required_cash:
            remaining_pct = (remaining_cash / total_value * 100) if total_value > 0 else 0.0
            return [
                RiskViolation(
                    rule="cash_reserve_pct",
                    description=(
                        f"Remaining cash £{remaining_cash:.2f} after purchase "
                        f"({remaining_pct:.1f}% of account) would be below "
                        f"required {self._cash_reserve_pct}% reserve "
                        f"(min £{min_required_cash:.2f})"
                    ),
                    computed_value=remaining_pct,
                    threshold=self._cash_reserve_pct,
                )
            ]
        return []

    def _check_max_positions(
        self,
        recommendation: DraftRecommendation,
        portfolio: Portfolio,
    ) -> list[RiskViolation]:
        """Check if adding this position would exceed max allowed positions."""
        # Count distinct tickers currently held
        current_tickers = {pos.ticker for pos in portfolio.positions}

        # If buying a new ticker (not already held), count would increase
        if recommendation.ticker not in current_tickers:
            new_position_count = len(current_tickers) + 1
        else:
            new_position_count = len(current_tickers)

        if new_position_count > self._max_positions:
            return [
                RiskViolation(
                    rule="max_positions",
                    description=(
                        f"Adding {recommendation.ticker} would result in "
                        f"{new_position_count} open positions "
                        f"(max allowed: {self._max_positions})"
                    ),
                    computed_value=float(new_position_count),
                    threshold=float(self._max_positions),
                )
            ]
        return []

    def _check_fee_ratio(
        self, recommendation: DraftRecommendation
    ) -> list[RiskViolation]:
        """Check if fee ratio exceeds max allowed percentage of position value."""
        position_value = recommendation.suggested_allocation_gbp

        if position_value == 0:
            # No position value means fee ratio is undefined; skip check
            return []

        fee_ratio_pct = (recommendation.estimated_fees / position_value) * 100

        if fee_ratio_pct > self._max_fee_ratio_pct:
            return [
                RiskViolation(
                    rule="max_fee_ratio_pct",
                    description=(
                        f"Fee £{recommendation.estimated_fees:.2f} is "
                        f"{fee_ratio_pct:.2f}% of position value £{position_value:.2f} "
                        f"(max allowed: {self._max_fee_ratio_pct}%)"
                    ),
                    computed_value=fee_ratio_pct,
                    threshold=self._max_fee_ratio_pct,
                )
            ]
        return []

    def _log_violations(
        self,
        recommendation: DraftRecommendation,
        portfolio: Portfolio,
        violations: list[RiskViolation],
    ) -> None:
        """Log all violations for a rejected recommendation."""
        violation_summary = "; ".join(
            f"[{v.rule}] {v.description}" for v in violations
        )
        logger.warning(
            "Risk rejection for %s (action=%s, value=£%.2f): %s",
            recommendation.ticker,
            recommendation.action.value,
            recommendation.suggested_allocation_gbp,
            violation_summary,
        )
