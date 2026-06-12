"""Concrete RecommendationGenerator implementation.

Orchestrates: MarketDataService → AnalysisEngine → RiskEngine → OpenAIClient
to produce complete, validated trade recommendations.

Requirements: 4.1, 4.2, 4.3, 4.4, 4.5
"""

import logging
import uuid
from typing import Optional

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals, PriceHistory
from src.models.portfolio import Portfolio
from src.models.recommendation import (
    Action,
    DraftRecommendation,
    Recommendation,
    RecommendationStatus,
)
from src.models.risk import RiskResult
from src.services.analysis import AnalysisEngine
from src.services.market_data import MarketDataService
from src.services.openai_client import OpenAIClient, PriceHistorySummary, ThesisResult
from src.services.recommendation import RecommendationGenerator
from src.services.risk import RiskEngine

logger = logging.getLogger(__name__)

# Minimum conviction threshold for Buy/Hold/Sell (below this → WAIT)
_DEFAULT_MIN_CONVICTION = 60

# Minimum holding period for Buy recommendations (months)
_MIN_HOLDING_PERIOD_BUY = 12

# Maximum decimal places for quantity
_QUANTITY_DECIMAL_PLACES = 4


class DefaultRecommendationGenerator(RecommendationGenerator):
    """Orchestrates the full recommendation pipeline.

    Pipeline: MarketDataService → AnalysisEngine → RiskEngine → OpenAIClient

    When conviction < 60 for all assessed tickers, produces WAIT_IN_CASH
    with allocation £0.00. Otherwise generates a complete recommendation
    with thesis, risks, and allocation details.

    Args:
        market_data_service: Service to fetch price and fundamental data.
        analysis_engine: Engine to compute sub-scores and conviction.
        risk_engine: Engine to validate position sizing rules.
        openai_client: Client to generate AI thesis and risks.
        min_conviction: Minimum conviction score to proceed (default 60).
        user_id: Default user ID for generated recommendations.
    """

    def __init__(
        self,
        market_data_service: MarketDataService,
        analysis_engine: AnalysisEngine,
        risk_engine: RiskEngine,
        openai_client: OpenAIClient,
        min_conviction: int = _DEFAULT_MIN_CONVICTION,
        user_id: str = "default_user",
    ) -> None:
        self._market_data_service = market_data_service
        self._analysis_engine = analysis_engine
        self._risk_engine = risk_engine
        self._openai_client = openai_client
        self._min_conviction = min_conviction
        self._user_id = user_id

    def generate_recommendations(
        self, watchlist: list[str], portfolio: Portfolio
    ) -> list[Recommendation]:
        """Orchestrate full pipeline for a watchlist of tickers.

        For each ticker in the watchlist:
        1. Fetch market data (price history + fundamentals) via MarketDataService
        2. Run analysis via AnalysisEngine to get sub-scores and ConvictionScore
        3. If ConvictionScore >= threshold: validate with RiskEngine
        4. If RiskEngine approves: generate thesis/risks via OpenAIClient
        5. Calculate allocation and quantity
        6. Set holding period to minimum 12 months for Buy

        If no opportunities score >= threshold, produces a single WAIT_IN_CASH
        recommendation with action="WAIT_IN_CASH" and allocation=£0.00.

        Args:
            watchlist: List of standard ticker symbols to analyse.
            portfolio: Current portfolio state for allocation and risk calculations.

        Returns:
            List of generated Recommendation objects (may contain a single
            WAIT_IN_CASH if no opportunities meet the threshold).
        """
        if not watchlist:
            return [self._generate_global_wait_recommendation(portfolio)]

        recommendations: list[Recommendation] = []
        analyses: list[tuple[str, AnalysisResult, PriceHistory, Fundamentals]] = []

        # Phase 1: Fetch market data and run analysis for all tickers
        for ticker in watchlist:
            try:
                price_history = self._market_data_service.fetch_price_history(
                    ticker, years=3
                )
                fundamentals = self._market_data_service.fetch_fundamentals(ticker)
                analysis = self._analysis_engine.analyse(
                    ticker, price_history, fundamentals
                )
                analyses.append((ticker, analysis, price_history, fundamentals))
                logger.info(
                    "Analysis complete for %s: ConvictionScore=%d",
                    ticker,
                    analysis.conviction_score,
                )
            except Exception as e:
                logger.warning(
                    "Failed to analyse ticker %s: %s. Skipping.", ticker, str(e)
                )
                continue

        # Phase 2: Check if any opportunities meet the conviction threshold
        qualifying = [
            (ticker, analysis, ph, fund)
            for ticker, analysis, ph, fund in analyses
            if analysis.conviction_score >= self._min_conviction
        ]

        if not qualifying:
            # All scores < threshold → produce single WAIT_IN_CASH
            logger.info(
                "No tickers met conviction threshold of %d. Generating WAIT_IN_CASH.",
                self._min_conviction,
            )
            return [self._generate_global_wait_recommendation(portfolio)]

        # Phase 3: For qualifying tickers, run through risk engine and generate
        for ticker, analysis, price_history, fundamentals in qualifying:
            try:
                recommendation = self._generate_for_ticker(
                    ticker, analysis, price_history, fundamentals, portfolio
                )
                recommendations.append(recommendation)
            except Exception as e:
                logger.error(
                    "Failed to generate recommendation for %s: %s", ticker, str(e)
                )
                continue

        # If all qualifying tickers were rejected by risk/errors, produce WAIT
        if not recommendations:
            return [self._generate_global_wait_recommendation(portfolio)]

        return recommendations

    def _generate_for_ticker(
        self,
        ticker: str,
        analysis: AnalysisResult,
        price_history: PriceHistory,
        fundamentals: Fundamentals,
        portfolio: Portfolio,
    ) -> Recommendation:
        """Generate a full recommendation for a single qualifying ticker.

        Runs risk validation, generates AI thesis, calculates allocation/quantity.
        """
        # Get current price from price history
        current_price = (
            price_history.bars[-1].close if price_history.bars else 1.0
        )

        # Determine allocation based on conviction and available balance
        allocation = self._calculate_allocation(
            analysis.conviction_score, portfolio, current_price
        )

        # Calculate quantity from allocation and current price (4 decimal places)
        quantity = self._calculate_quantity(allocation, current_price)

        # Determine action and holding period
        action = self._determine_action(analysis)
        holding_period = self._determine_holding_period(action)

        # Build draft recommendation for risk validation
        draft = DraftRecommendation(
            ticker=ticker,
            action=action,
            conviction_score=analysis.conviction_score,
            suggested_allocation_gbp=allocation,
            quantity=quantity,
            holding_period_months=holding_period,
            estimated_fees=0.0,
        )

        # Validate against risk rules
        risk_result = self._risk_engine.validate(draft, portfolio)

        if not risk_result.approved:
            logger.warning(
                "Recommendation for %s rejected by risk engine: %s",
                ticker,
                [v.description for v in risk_result.violations],
            )
            return self._generate_wait_recommendation(
                ticker, analysis, portfolio, risk_violations=risk_result
            )

        # Build price summary for enhanced thesis generation
        price_summary = self._build_price_summary(price_history)

        # Generate thesis and risks via OpenAI (with fallback)
        thesis_result = self._openai_client.generate_thesis(
            analysis, fundamentals, price_summary
        )

        # Get company name
        company_name = self._get_company_name(ticker, fundamentals)

        # Ensure thesis is within 500 chars
        thesis_text = thesis_result.thesis[:500]

        # Ensure risks are 2-5
        risks = self._normalize_risks(thesis_result.risks)

        # Build sub_scores dict
        sub_scores = self._build_sub_scores_dict(analysis)

        return Recommendation(
            recommendation_id=str(uuid.uuid4()),
            user_id=self._user_id,
            ticker=ticker,
            company_name=company_name,
            action=action,
            conviction_score=analysis.conviction_score,
            suggested_allocation_gbp=allocation,
            quantity=quantity,
            holding_period_months=holding_period,
            thesis=thesis_text,
            risks=risks,
            sub_scores=sub_scores,
            status=RecommendationStatus.PENDING,
            ai_generated=thesis_result.ai_generated,
        )

    def _generate_global_wait_recommendation(
        self, portfolio: Portfolio
    ) -> Recommendation:
        """Produce a WAIT_IN_CASH recommendation when no opportunities qualify.

        action="WAIT_IN_CASH" (mapped to WAIT), allocation=£0.00.
        """
        thesis = (
            "WAIT IN CASH: No investment opportunities met the minimum "
            f"conviction threshold of {self._min_conviction}/100. "
            "Capital preservation is prioritised. No action recommended."
        )[:500]
        risks = [
            f"All assessed opportunities scored below conviction threshold of {self._min_conviction}",
            "Market conditions may not favour deployment of capital at this time",
        ]
        risks = self._normalize_risks(risks)

        return Recommendation(
            recommendation_id=str(uuid.uuid4()),
            user_id=self._user_id,
            ticker="CASH",
            company_name="CASH",
            action=Action.WAIT,
            conviction_score=0,
            suggested_allocation_gbp=0.00,
            quantity=0.0,
            holding_period_months=1,
            thesis=thesis,
            risks=risks,
            sub_scores={},
            status=RecommendationStatus.PENDING,
            ai_generated=False,
        )

    def _build_price_summary(self, price_history: PriceHistory) -> PriceHistorySummary:
        """Build a PriceHistorySummary from price history for thesis generation."""
        if not price_history.bars:
            return PriceHistorySummary(current_price=0.0)

        closes = [bar.close for bar in price_history.bars]
        current_price = closes[-1]

        ma50: Optional[float] = None
        if len(closes) >= 50:
            ma50 = sum(closes[-50:]) / 50

        ma200: Optional[float] = None
        if len(closes) >= 200:
            ma200 = sum(closes[-200:]) / 200

        rsi: Optional[float] = None
        if len(closes) >= 15:
            rsi = self._calculate_rsi(closes)

        volume: Optional[int] = None
        if price_history.bars[-1].volume > 0:
            volume = price_history.bars[-1].volume

        return PriceHistorySummary(
            current_price=current_price,
            ma50=ma50,
            ma200=ma200,
            rsi=rsi,
            volume=volume,
        )

    def _calculate_rsi(self, closes: list[float], period: int = 14) -> Optional[float]:
        """Calculate RSI(14) from closing prices."""
        if len(closes) < period + 1:
            return None

        deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
        recent_deltas = deltas[-period:]

        gains = [d for d in recent_deltas if d > 0]
        losses = [-d for d in recent_deltas if d < 0]

        avg_gain = sum(gains) / period if gains else 0.0
        avg_loss = sum(losses) / period if losses else 0.0

        if avg_loss == 0:
            return 100.0

        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))

    def generate(
        self, ticker: str, analysis: AnalysisResult, portfolio: Portfolio
    ) -> Recommendation:
        """Generate a full recommendation with thesis, risks, and allocation.

        If the conviction score is below the threshold, produces a WAIT
        recommendation with £0.00 allocation. Otherwise, determines allocation,
        validates against risk rules, generates thesis via OpenAI, and returns
        a complete Recommendation.

        Args:
            ticker: Standard ticker symbol.
            analysis: Completed analysis result with sub-scores.
            portfolio: Current portfolio state for allocation calculation.

        Returns:
            Complete Recommendation with all required fields.
        """
        # Check if conviction is below threshold → WAIT_IN_CASH
        if analysis.conviction_score < self._min_conviction:
            return self._generate_wait_recommendation(ticker, analysis, portfolio)

        # Fetch current price for quantity calculation
        current_price = self._get_current_price(ticker)

        # Determine allocation based on conviction and available balance
        allocation = self._calculate_allocation(
            analysis.conviction_score, portfolio, current_price
        )

        # Calculate quantity from allocation and current price
        quantity = self._calculate_quantity(allocation, current_price)

        # Determine action and holding period
        action = self._determine_action(analysis)
        holding_period = self._determine_holding_period(action)

        # Build draft recommendation for risk validation
        draft = DraftRecommendation(
            ticker=ticker,
            action=action,
            conviction_score=analysis.conviction_score,
            suggested_allocation_gbp=allocation,
            quantity=quantity,
            holding_period_months=holding_period,
            estimated_fees=0.0,
        )

        # Validate against risk rules
        risk_result = self._risk_engine.validate(draft, portfolio)

        if not risk_result.approved:
            # If risk-rejected, still produce recommendation but as WAIT
            logger.warning(
                "Recommendation for %s rejected by risk engine: %s",
                ticker,
                [v.description for v in risk_result.violations],
            )
            return self._generate_wait_recommendation(
                ticker, analysis, portfolio, risk_violations=risk_result
            )

        # Fetch fundamentals for thesis generation
        fundamentals = self._get_fundamentals(ticker)

        # Generate thesis and risks via OpenAI (with fallback)
        thesis_result = self._openai_client.generate_thesis(analysis, fundamentals)

        # Get company name from fundamentals or ticker
        company_name = self._get_company_name(ticker, fundamentals)

        # Ensure thesis is within 500 chars
        thesis_text = thesis_result.thesis[:500]

        # Ensure risks are 2-5
        risks = self._normalize_risks(thesis_result.risks)

        # Build sub_scores dict for the recommendation
        sub_scores = self._build_sub_scores_dict(analysis)

        return Recommendation(
            recommendation_id=str(uuid.uuid4()),
            user_id=self._user_id,
            ticker=ticker,
            company_name=company_name,
            action=action,
            conviction_score=analysis.conviction_score,
            suggested_allocation_gbp=allocation,
            quantity=quantity,
            holding_period_months=holding_period,
            thesis=thesis_text,
            risks=risks,
            sub_scores=sub_scores,
            status=RecommendationStatus.PENDING,
            ai_generated=thesis_result.ai_generated,
        )

    def _generate_wait_recommendation(
        self,
        ticker: str,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        risk_violations: Optional[RiskResult] = None,
    ) -> Recommendation:
        """Generate a WAIT_IN_CASH recommendation with £0.00 allocation.

        Used when conviction < threshold or risk engine rejects.
        """
        sub_scores = self._build_sub_scores_dict(analysis)

        # Build minimal thesis for WAIT
        if risk_violations and not risk_violations.approved:
            violations_text = "; ".join(
                v.description for v in risk_violations.violations
            )
            thesis = (
                f"WAIT IN CASH: Risk rules violated for {ticker}. "
                f"Violations: {violations_text}"
            )[:500]
            risks = [v.description[:100] for v in risk_violations.violations[:5]]
        else:
            thesis = (
                f"WAIT IN CASH: Conviction score {analysis.conviction_score}/100 "
                f"is below the minimum threshold of {self._min_conviction}. "
                f"No action recommended at this time."
            )[:500]
            risks = [
                f"Low conviction: score {analysis.conviction_score} below threshold {self._min_conviction}",
                "Insufficient confidence for capital deployment",
            ]

        # Ensure at least 2 risks, max 5
        risks = self._normalize_risks(risks)

        violation_dicts = []
        if risk_violations and risk_violations.violations:
            violation_dicts = [
                {
                    "rule": v.rule,
                    "description": v.description,
                    "computed_value": v.computed_value,
                    "threshold": v.threshold,
                }
                for v in risk_violations.violations
            ]

        return Recommendation(
            recommendation_id=str(uuid.uuid4()),
            user_id=self._user_id,
            ticker=ticker,
            company_name=ticker,
            action=Action.WAIT,
            conviction_score=analysis.conviction_score,
            suggested_allocation_gbp=0.00,
            quantity=0.0,
            holding_period_months=1,
            thesis=thesis,
            risks=risks,
            sub_scores=sub_scores,
            status=RecommendationStatus.PENDING,
            ai_generated=False,
            risk_violations=violation_dicts,
        )

    def _get_current_price(self, ticker: str) -> float:
        """Get the current price for a ticker from market data service.

        Uses the last close from price history as the current price.
        Returns a default of 1.0 if data cannot be fetched (to avoid division by zero).
        """
        try:
            price_history = self._market_data_service.fetch_price_history(
                ticker, years=1
            )
            if price_history.bars:
                return price_history.bars[-1].close
        except Exception as e:
            logger.warning(
                "Could not fetch current price for %s: %s. Using fallback.",
                ticker,
                str(e),
            )
        return 1.0

    def _get_fundamentals(self, ticker: str) -> Fundamentals:
        """Fetch fundamentals for thesis generation, with fallback to empty."""
        try:
            return self._market_data_service.fetch_fundamentals(ticker)
        except Exception as e:
            logger.warning(
                "Could not fetch fundamentals for %s: %s. Using empty fundamentals.",
                ticker,
                str(e),
            )
            return Fundamentals(ticker=ticker)

    def _calculate_allocation(
        self, conviction_score: int, portfolio: Portfolio, current_price: float
    ) -> float:
        """Calculate suggested allocation in GBP based on conviction and available balance.

        Uses conviction score to scale allocation between min (£0.01) and
        available balance. Higher conviction → larger allocation, up to
        50% of total value (which the risk engine will also enforce).

        Returns a value between £0.01 and available_cash.
        """
        available = portfolio.available_cash
        if available <= 0.01:
            return 0.01

        # Scale allocation: conviction 60 → 10% of available, 100 → 50% of available
        # Linear scaling from min_conviction to 100
        score_range = 100 - self._min_conviction
        if score_range <= 0:
            score_range = 1

        # Normalise conviction to 0-1 range above threshold
        normalised = (conviction_score - self._min_conviction) / score_range

        # Scale allocation between 10% and 50% of available cash
        allocation_pct = 0.10 + normalised * 0.40
        allocation = available * allocation_pct

        # Clamp between £0.01 and available balance
        allocation = max(0.01, min(allocation, available))

        # Round to 2 decimal places (GBP)
        return round(allocation, 2)

    def _calculate_quantity(self, allocation: float, current_price: float) -> float:
        """Calculate share quantity from allocation and current price.

        quantity = allocation / current_price, rounded to 4 decimal places.
        """
        if current_price <= 0:
            return 0.0

        quantity = allocation / current_price
        return round(quantity, _QUANTITY_DECIMAL_PLACES)

    def _determine_action(self, analysis: AnalysisResult) -> Action:
        """Determine the recommendation action based on analysis scores.

        - conviction >= 70: BUY
        - conviction >= 60: HOLD (meets threshold but not strong buy)
        - conviction < 60: WAIT (handled earlier, but as safety)
        """
        if analysis.conviction_score >= 70:
            return Action.BUY
        elif analysis.conviction_score >= self._min_conviction:
            return Action.HOLD
        return Action.WAIT

    def _determine_holding_period(self, action: Action) -> int:
        """Determine the expected holding period in months.

        Buy recommendations require minimum 12 months.
        Hold recommendations: 6 months.
        Wait/Sell: 1 month.
        """
        if action == Action.BUY:
            return _MIN_HOLDING_PERIOD_BUY
        elif action == Action.HOLD:
            return 6
        return 1

    def _get_company_name(self, ticker: str, fundamentals: Fundamentals) -> str:
        """Get company name from fundamentals or use ticker as fallback."""
        # Fundamentals model doesn't have a company_name field,
        # so we use the ticker as the company name
        return ticker

    def _normalize_risks(self, risks: list[str]) -> list[str]:
        """Ensure risks list has 2-5 items."""
        if len(risks) < 2:
            # Pad with generic risks
            while len(risks) < 2:
                risks.append(
                    "General market risk: broader market conditions may affect returns"
                )
        # Cap at 5
        return risks[:5]

    def _build_sub_scores_dict(self, analysis: AnalysisResult) -> dict[str, Optional[int]]:
        """Build sub_scores dict from AnalysisResult for the Recommendation."""
        return {
            "quality": analysis.quality_score,
            "valuation": analysis.valuation_score,
            "trend": analysis.trend_score,
            "risk": analysis.risk_score,
            "upside": (
                int(round(analysis.upside_estimate))
                if analysis.upside_estimate is not None
                else None
            ),
        }
