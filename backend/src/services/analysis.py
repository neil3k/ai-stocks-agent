"""Abstract interface and concrete implementation for the Analysis Engine."""

from abc import ABC, abstractmethod
from typing import Optional

import numpy as np
import pandas as pd

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, PriceHistory


class AnalysisEngine(ABC):
    """Computes sub-scores and overall conviction score from market data.

    Sub-scores: quality, valuation, trend, risk, upside (each 1-100).
    Conviction Score: weighted combination of available sub-scores (1-100).
    """

    @abstractmethod
    def analyse(
        self, ticker: str, price_history: PriceHistory, fundamentals: Fundamentals
    ) -> AnalysisResult:
        """Run full analysis on a ticker.

        Computes quality, valuation, trend, risk, and upside sub-scores.
        Produces a weighted Conviction Score from all available sub-scores.
        Skips assessments where required data is unavailable.

        Args:
            ticker: Standard ticker symbol.
            price_history: Historical OHLCV data.
            fundamentals: Fundamental data (P/E, dividend yield, etc).

        Returns:
            AnalysisResult with sub-scores, ConvictionScore, and skipped list.
        """
        ...


def _clamp(value: float, low: int = 1, high: int = 100) -> int:
    """Clamp a value to [low, high] and round to int."""
    return int(max(low, min(high, round(value))))


class DefaultAnalysisEngine(AnalysisEngine):
    """Concrete implementation of the AnalysisEngine.

    Computes quality, valuation, trend, risk, and upside sub-scores,
    then produces a weighted Conviction Score. Skips assessments when
    required data fields are unavailable.

    Weights (when all scores available):
        quality: 25%, valuation: 25%, trend: 20%, risk: 20%, upside: 10%
    """

    # Default weights for each assessment component
    WEIGHTS = {
        "quality": 0.25,
        "valuation": 0.25,
        "trend": 0.20,
        "risk": 0.20,
        "upside": 0.10,
    }

    def analyse(
        self, ticker: str, price_history: PriceHistory, fundamentals: Fundamentals
    ) -> AnalysisResult:
        """Run full analysis on a ticker."""
        skipped: list[str] = []
        scores: dict[str, int] = {}

        # Compute each sub-score, tracking skipped assessments
        quality = self._compute_quality(fundamentals)
        if quality is None:
            skipped.append("quality")
        else:
            scores["quality"] = quality

        valuation = self._compute_valuation(fundamentals)
        if valuation is None:
            skipped.append("valuation")
        else:
            scores["valuation"] = valuation

        trend = self._compute_trend(price_history)
        if trend is None:
            skipped.append("trend")
        else:
            scores["trend"] = trend

        risk = self._compute_risk(price_history)
        if risk is None:
            skipped.append("risk")
        else:
            scores["risk"] = risk

        # Upside estimate depends on quality and valuation
        upside_estimate = self._compute_upside_estimate(quality, valuation)
        upside_score: Optional[int] = None
        if upside_estimate is not None:
            # Normalize upside estimate to 1-100 score
            # 0% return -> 1, 100%+ return -> 100
            upside_score = _clamp(upside_estimate)
            scores["upside"] = upside_score
        else:
            skipped.append("upside")

        # Compute weighted conviction score from available scores
        conviction = self._compute_conviction(scores)

        sub_scores = SubScores(
            quality=scores.get("quality"),
            valuation=scores.get("valuation"),
            trend=scores.get("trend"),
            risk=scores.get("risk"),
            upside=upside_score,
        )

        return AnalysisResult(
            ticker=ticker,
            quality_score=scores.get("quality"),
            valuation_score=scores.get("valuation"),
            trend_score=scores.get("trend"),
            risk_score=scores.get("risk"),
            upside_estimate=upside_estimate,
            sub_scores=sub_scores,
            conviction_score=conviction,
            skipped_assessments=skipped,
        )

    def _compute_quality(self, fundamentals: Fundamentals) -> Optional[int]:
        """Compute quality sub-score (1-100) from revenue growth, profit margin, ROE.

        Each metric is normalized from its expected range (0-30%) to 1-100.
        The final quality score is the average of available metric scores.
        Returns None if no quality metrics are available.
        """
        metric_scores: list[float] = []

        if fundamentals.revenue_growth_3y is not None:
            # Normalize: 0% -> 1, 30%+ -> 100
            normalized = (fundamentals.revenue_growth_3y / 0.30) * 99 + 1
            metric_scores.append(max(1.0, min(100.0, normalized)))

        if fundamentals.net_profit_margin is not None:
            # Normalize: 0% -> 1, 30%+ -> 100
            normalized = (fundamentals.net_profit_margin / 0.30) * 99 + 1
            metric_scores.append(max(1.0, min(100.0, normalized)))

        if fundamentals.return_on_equity is not None:
            # Normalize: 0% -> 1, 30%+ -> 100
            normalized = (fundamentals.return_on_equity / 0.30) * 99 + 1
            metric_scores.append(max(1.0, min(100.0, normalized)))

        if not metric_scores:
            return None

        return _clamp(sum(metric_scores) / len(metric_scores))

    def _compute_valuation(self, fundamentals: Fundamentals) -> Optional[int]:
        """Compute valuation sub-score (1-100) comparing P/E and P/S to historical averages.

        Lower P/E relative to historical = higher score.
        Uses a 0-50 P/E range for normalization when no historical data available.
        Returns None if no valuation data is available.
        """
        valuation_scores: list[float] = []

        if fundamentals.pe_ratio is not None:
            if fundamentals.pe_5y_avg is not None and fundamentals.pe_5y_avg > 0:
                # Compare current P/E to 5-year average
                # Ratio < 1 means undervalued (higher score)
                ratio = fundamentals.pe_ratio / fundamentals.pe_5y_avg
                # ratio 0.5 -> 100, ratio 1.0 -> 50, ratio 2.0 -> 1
                score = max(1.0, min(100.0, 100.0 - (ratio - 0.5) * (99.0 / 1.5)))
            else:
                # No historical average, use absolute P/E range (0-50)
                # P/E of 0 -> 100, P/E of 50 -> 1
                pe = max(0.0, min(50.0, fundamentals.pe_ratio))
                score = 100.0 - (pe / 50.0) * 99.0
            valuation_scores.append(score)

        if fundamentals.ps_ratio is not None:
            if fundamentals.ps_5y_avg is not None and fundamentals.ps_5y_avg > 0:
                ratio = fundamentals.ps_ratio / fundamentals.ps_5y_avg
                score = max(1.0, min(100.0, 100.0 - (ratio - 0.5) * (99.0 / 1.5)))
            else:
                # No historical, use absolute P/S range (0-20)
                ps = max(0.0, min(20.0, fundamentals.ps_ratio))
                score = 100.0 - (ps / 20.0) * 99.0
            valuation_scores.append(score)

        if not valuation_scores:
            return None

        return _clamp(sum(valuation_scores) / len(valuation_scores))

    def _compute_trend(self, price_history: PriceHistory) -> Optional[int]:
        """Compute trend sub-score (1-100) from MA50, MA200, and RSI(14).

        - Price above MA200: +30 points
        - Price above MA50: +30 points
        - RSI between 30-70: +40 points (optimal), outside range: scaled down

        Returns None if price history has insufficient data (< 14 bars).
        """
        if not price_history.bars or len(price_history.bars) < 14:
            return None

        closes = pd.Series([bar.close for bar in price_history.bars])

        # Current price is the last close
        current_price = closes.iloc[-1]

        score = 0.0

        # MA200 component (+30 if price above)
        if len(closes) >= 200:
            ma200 = closes.iloc[-200:].mean()
            if current_price > ma200:
                score += 30.0
        # If not enough data for MA200, skip that component but don't fail

        # MA50 component (+30 if price above)
        if len(closes) >= 50:
            ma50 = closes.iloc[-50:].mean()
            if current_price > ma50:
                score += 30.0

        # RSI(14) component (+40 for optimal range 30-70)
        rsi = self._calculate_rsi(closes, period=14)
        if rsi is not None:
            if 30 <= rsi <= 70:
                score += 40.0
            elif rsi < 30:
                # Oversold - some points but not full (could be distressed)
                score += 40.0 * (rsi / 30.0)
            else:
                # Overbought (rsi > 70) - fewer points
                score += 40.0 * max(0.0, (100.0 - rsi) / 30.0)

        # Ensure at least 1
        return _clamp(score + 1)  # +1 ensures minimum when all components are 0

    def _calculate_rsi(self, closes: pd.Series, period: int = 14) -> Optional[float]:
        """Calculate RSI(14) from a series of closing prices."""
        if len(closes) < period + 1:
            return None

        deltas = closes.diff()
        gains = deltas.clip(lower=0)
        losses = (-deltas.clip(upper=0))

        avg_gain = gains.iloc[-period:].mean()
        avg_loss = losses.iloc[-period:].mean()

        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))

    def _compute_risk(self, price_history: PriceHistory) -> Optional[int]:
        """Compute risk sub-score (1-100) from maximum drawdown over trailing 5 years.

        Lower max drawdown = higher score.
        0% drawdown -> 100, 50%+ drawdown -> 1.

        Returns None if price history has insufficient data (< 2 bars).
        """
        if not price_history.bars or len(price_history.bars) < 2:
            return None

        # Use up to 5 years of data (approx 252 trading days/year = 1260 bars)
        max_bars = 1260
        closes = [bar.close for bar in price_history.bars[-max_bars:]]

        # Compute maximum drawdown
        peak = closes[0]
        max_drawdown = 0.0
        for price in closes:
            if price > peak:
                peak = price
            drawdown = (peak - price) / peak if peak > 0 else 0.0
            if drawdown > max_drawdown:
                max_drawdown = drawdown

        # Normalize: 0% drawdown -> 100, 50%+ drawdown -> 1
        # Linear mapping: score = 100 - (drawdown / 0.5) * 99
        score = 100.0 - (max_drawdown / 0.50) * 99.0
        return _clamp(score)

    def _compute_upside_estimate(
        self, quality_score: Optional[int], valuation_score: Optional[int]
    ) -> Optional[float]:
        """Compute 3-year upside estimate (% return) from quality and valuation.

        Combines quality and valuation signals:
        - High quality + undervalued = high upside
        - Low quality or overvalued = low upside

        Returns None if both quality and valuation are unavailable.
        """
        if quality_score is None and valuation_score is None:
            return None

        # Use available scores, default to 50 (neutral) if one is missing
        q = quality_score if quality_score is not None else 50
        v = valuation_score if valuation_score is not None else 50

        # Map combined score to a 3-year return estimate
        # Combined 100 -> ~150% return, combined 1 -> ~0% return
        combined = (q + v) / 2.0
        # Scale to 0-150% range
        upside_pct = (combined / 100.0) * 150.0

        return round(upside_pct, 2)

    def _compute_conviction(self, scores: dict[str, int]) -> int:
        """Compute weighted Conviction Score from available sub-scores.

        Redistributes weights of skipped assessments proportionally
        among available scores.

        Returns 1 if no scores are available (minimum valid value).
        """
        if not scores:
            return 1

        # Calculate total weight of available scores
        total_weight = sum(self.WEIGHTS[k] for k in scores)

        if total_weight == 0:
            return 1

        # Weighted average with redistributed weights
        weighted_sum = sum(
            scores[k] * (self.WEIGHTS[k] / total_weight) for k in scores
        )

        return _clamp(weighted_sum)
