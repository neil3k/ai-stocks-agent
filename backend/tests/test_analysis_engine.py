"""Unit tests for the DefaultAnalysisEngine implementation."""

from datetime import date, datetime, timezone

import pytest

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.analysis import DefaultAnalysisEngine, _clamp


# --- Test Fixtures ---


def _make_fundamentals(**kwargs) -> Fundamentals:
    """Create a Fundamentals instance with defaults overridden by kwargs."""
    defaults = {
        "ticker": "AAPL",
        "pe_ratio": None,
        "ps_ratio": None,
        "dividend_yield": None,
        "market_cap": None,
        "market_cap_currency": None,
        "revenue_growth_3y": None,
        "net_profit_margin": None,
        "return_on_equity": None,
        "pe_5y_avg": None,
        "ps_5y_avg": None,
        "sector": None,
    }
    defaults.update(kwargs)
    return Fundamentals(**defaults)


def _make_price_history(
    ticker: str = "AAPL",
    num_bars: int = 250,
    start_price: float = 100.0,
    trend: float = 0.001,
) -> PriceHistory:
    """Create synthetic price history with a configurable trend."""
    bars = []
    price = start_price
    for i in range(num_bars):
        price = price * (1 + trend)
        bars.append(
            OHLCVBar(
                date=date(2020, 1, 1),  # Dates don't affect calculations
                open=price * 0.99,
                high=price * 1.02,
                low=price * 0.98,
                close=price,
                volume=1000000,
            )
        )
    start = bars[0].date if bars else date(2020, 1, 1)
    end = bars[-1].date if bars else date(2020, 1, 1)
    return PriceHistory(ticker=ticker, bars=bars, start_date=start, end_date=end)


def _make_flat_price_history(
    ticker: str = "AAPL", num_bars: int = 250, price: float = 100.0
) -> PriceHistory:
    """Create flat price history (no trend)."""
    bars = [
        OHLCVBar(
            date=date(2020, 1, 1),
            open=price,
            high=price,
            low=price,
            close=price,
            volume=1000000,
        )
        for _ in range(num_bars)
    ]
    return PriceHistory(
        ticker=ticker, bars=bars, start_date=date(2020, 1, 1), end_date=date(2020, 1, 1)
    )


def _make_drawdown_price_history(
    ticker: str = "AAPL", peak: float = 200.0, trough: float = 100.0, num_bars: int = 300
) -> PriceHistory:
    """Create price history that rises to peak then falls to trough."""
    bars = []
    half = num_bars // 2
    # Rise to peak
    for i in range(half):
        price = 100.0 + (peak - 100.0) * (i / half)
        bars.append(
            OHLCVBar(
                date=date(2020, 1, 1),
                open=price,
                high=price,
                low=price,
                close=price,
                volume=1000000,
            )
        )
    # Fall to trough
    for i in range(num_bars - half):
        price = peak - (peak - trough) * (i / (num_bars - half))
        bars.append(
            OHLCVBar(
                date=date(2020, 1, 1),
                open=price,
                high=price,
                low=price,
                close=price,
                volume=1000000,
            )
        )
    return PriceHistory(
        ticker=ticker, bars=bars, start_date=date(2020, 1, 1), end_date=date(2020, 1, 1)
    )


# --- Tests for _clamp helper ---


class TestClamp:
    def test_clamp_within_range(self):
        assert _clamp(50) == 50

    def test_clamp_below_min(self):
        assert _clamp(-10) == 1

    def test_clamp_above_max(self):
        assert _clamp(150) == 100

    def test_clamp_at_boundaries(self):
        assert _clamp(1) == 1
        assert _clamp(100) == 100

    def test_clamp_rounds(self):
        assert _clamp(50.6) == 51
        assert _clamp(50.4) == 50


# --- Tests for Quality Sub-Score ---


class TestQualityScore:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_all_metrics_high(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.30,
            net_profit_margin=0.30,
            return_on_equity=0.30,
        )
        score = self.engine._compute_quality(fundamentals)
        assert score == 100

    def test_all_metrics_zero(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.0,
            net_profit_margin=0.0,
            return_on_equity=0.0,
        )
        score = self.engine._compute_quality(fundamentals)
        assert score == 1

    def test_mixed_metrics(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.15,  # 50%
            net_profit_margin=0.15,  # 50%
            return_on_equity=0.15,   # 50%
        )
        score = self.engine._compute_quality(fundamentals)
        assert 45 <= score <= 55  # Should be around 50

    def test_partial_metrics_available(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.20,
            net_profit_margin=None,
            return_on_equity=None,
        )
        score = self.engine._compute_quality(fundamentals)
        assert score is not None
        assert 1 <= score <= 100

    def test_no_metrics_returns_none(self):
        fundamentals = _make_fundamentals()
        score = self.engine._compute_quality(fundamentals)
        assert score is None

    def test_score_bounds(self):
        # Very high values should still cap at 100
        fundamentals = _make_fundamentals(
            revenue_growth_3y=1.0,
            net_profit_margin=1.0,
            return_on_equity=1.0,
        )
        score = self.engine._compute_quality(fundamentals)
        assert score == 100

    def test_negative_growth_gives_low_score(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=-0.10,
            net_profit_margin=0.05,
            return_on_equity=0.05,
        )
        score = self.engine._compute_quality(fundamentals)
        assert score is not None
        assert 1 <= score <= 100


# --- Tests for Valuation Sub-Score ---


class TestValuationScore:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_undervalued_pe_with_history(self):
        # Current P/E well below 5-year average
        fundamentals = _make_fundamentals(pe_ratio=10.0, pe_5y_avg=20.0)
        score = self.engine._compute_valuation(fundamentals)
        assert score is not None
        assert score > 70  # Should be high score for undervalued

    def test_overvalued_pe_with_history(self):
        # Current P/E well above 5-year average
        fundamentals = _make_fundamentals(pe_ratio=40.0, pe_5y_avg=20.0)
        score = self.engine._compute_valuation(fundamentals)
        assert score is not None
        assert score < 30  # Should be low score for overvalued

    def test_pe_no_history_low_pe(self):
        # Low P/E without historical data -> higher score
        fundamentals = _make_fundamentals(pe_ratio=5.0)
        score = self.engine._compute_valuation(fundamentals)
        assert score is not None
        assert score > 80

    def test_pe_no_history_high_pe(self):
        # High P/E without historical data -> lower score
        fundamentals = _make_fundamentals(pe_ratio=45.0)
        score = self.engine._compute_valuation(fundamentals)
        assert score is not None
        assert score < 20

    def test_both_pe_and_ps(self):
        fundamentals = _make_fundamentals(
            pe_ratio=15.0, pe_5y_avg=20.0,
            ps_ratio=3.0, ps_5y_avg=5.0,
        )
        score = self.engine._compute_valuation(fundamentals)
        assert score is not None
        assert 1 <= score <= 100

    def test_no_valuation_data_returns_none(self):
        fundamentals = _make_fundamentals()
        score = self.engine._compute_valuation(fundamentals)
        assert score is None

    def test_score_always_in_bounds(self):
        # Edge case: extremely high P/E
        fundamentals = _make_fundamentals(pe_ratio=100.0, pe_5y_avg=10.0)
        score = self.engine._compute_valuation(fundamentals)
        assert 1 <= score <= 100


# --- Tests for Trend Sub-Score ---


class TestTrendScore:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_strong_uptrend(self):
        # Price trending up with 300 bars (above MA50 and MA200)
        price_history = _make_price_history(num_bars=300, trend=0.002)
        score = self.engine._compute_trend(price_history)
        assert score is not None
        assert score >= 60  # Should get MA50 + MA200 + RSI points

    def test_flat_market(self):
        # Flat prices - above MA50 and MA200 (since they equal price)
        price_history = _make_flat_price_history(num_bars=300)
        score = self.engine._compute_trend(price_history)
        assert score is not None
        assert 1 <= score <= 100

    def test_insufficient_data_returns_none(self):
        # Less than 14 bars
        price_history = _make_price_history(num_bars=10)
        score = self.engine._compute_trend(price_history)
        assert score is None

    def test_empty_bars_returns_none(self):
        price_history = PriceHistory(
            ticker="AAPL", bars=[], start_date=date(2020, 1, 1), end_date=date(2020, 1, 1)
        )
        score = self.engine._compute_trend(price_history)
        assert score is None

    def test_enough_for_rsi_not_ma(self):
        # 50 bars: enough for RSI and MA50, but not MA200
        price_history = _make_price_history(num_bars=50, trend=0.001)
        score = self.engine._compute_trend(price_history)
        assert score is not None
        assert 1 <= score <= 100

    def test_score_bounded(self):
        # Even in best case, should not exceed 100
        price_history = _make_price_history(num_bars=300, trend=0.005)
        score = self.engine._compute_trend(price_history)
        assert 1 <= score <= 100


# --- Tests for Risk Sub-Score ---


class TestRiskScore:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_no_drawdown_high_score(self):
        # Monotonically increasing prices -> 0% drawdown -> score 100
        price_history = _make_price_history(num_bars=300, trend=0.001)
        score = self.engine._compute_risk(price_history)
        assert score == 100

    def test_large_drawdown_low_score(self):
        # 50% drawdown -> score 1
        price_history = _make_drawdown_price_history(peak=200.0, trough=100.0)
        score = self.engine._compute_risk(price_history)
        assert score is not None
        assert score <= 5  # Should be very low

    def test_moderate_drawdown(self):
        # 25% drawdown -> mid-range score
        price_history = _make_drawdown_price_history(peak=200.0, trough=150.0)
        score = self.engine._compute_risk(price_history)
        assert score is not None
        assert 40 <= score <= 60

    def test_insufficient_data_returns_none(self):
        price_history = _make_price_history(num_bars=1)
        score = self.engine._compute_risk(price_history)
        assert score is None

    def test_empty_bars_returns_none(self):
        price_history = PriceHistory(
            ticker="AAPL", bars=[], start_date=date(2020, 1, 1), end_date=date(2020, 1, 1)
        )
        score = self.engine._compute_risk(price_history)
        assert score is None

    def test_score_always_bounded(self):
        # Even extreme drawdown should give 1, not 0
        price_history = _make_drawdown_price_history(peak=200.0, trough=10.0)
        score = self.engine._compute_risk(price_history)
        assert score is not None
        assert 1 <= score <= 100


# --- Tests for Upside Estimate ---


class TestUpsideEstimate:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_high_quality_and_valuation(self):
        upside = self.engine._compute_upside_estimate(90, 90)
        assert upside is not None
        assert upside > 100.0  # High quality + undervalued = high upside

    def test_low_quality_and_valuation(self):
        upside = self.engine._compute_upside_estimate(10, 10)
        assert upside is not None
        assert upside < 30.0

    def test_both_none_returns_none(self):
        upside = self.engine._compute_upside_estimate(None, None)
        assert upside is None

    def test_quality_only(self):
        # When valuation missing, uses 50 as default
        upside = self.engine._compute_upside_estimate(80, None)
        assert upside is not None
        assert upside > 0

    def test_valuation_only(self):
        # When quality missing, uses 50 as default
        upside = self.engine._compute_upside_estimate(None, 80)
        assert upside is not None
        assert upside > 0


# --- Tests for Conviction Score ---


class TestConvictionScore:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_all_scores_equal(self):
        scores = {"quality": 50, "valuation": 50, "trend": 50, "risk": 50, "upside": 50}
        conviction = self.engine._compute_conviction(scores)
        assert conviction == 50

    def test_all_scores_max(self):
        scores = {"quality": 100, "valuation": 100, "trend": 100, "risk": 100, "upside": 100}
        conviction = self.engine._compute_conviction(scores)
        assert conviction == 100

    def test_all_scores_min(self):
        scores = {"quality": 1, "valuation": 1, "trend": 1, "risk": 1, "upside": 1}
        conviction = self.engine._compute_conviction(scores)
        assert conviction == 1

    def test_empty_scores(self):
        conviction = self.engine._compute_conviction({})
        assert conviction == 1

    def test_partial_scores_redistributes_weights(self):
        # Only quality and valuation available (25% + 25% = 50%, redistributed to 100%)
        scores = {"quality": 80, "valuation": 60}
        conviction = self.engine._compute_conviction(scores)
        # Weighted average: (80*0.25 + 60*0.25) / (0.25+0.25) = 70
        assert conviction == 70

    def test_single_score(self):
        scores = {"quality": 75}
        conviction = self.engine._compute_conviction(scores)
        assert conviction == 75

    def test_weights_sum_correctly(self):
        # Verify specific weight distribution
        scores = {"quality": 100, "valuation": 0, "trend": 0, "risk": 0, "upside": 0}
        # quality=100*0.25, valuation=0*0.25, trend=0*0.20, risk=0*0.20, upside=0*0.10 = 25
        conviction = self.engine._compute_conviction(scores)
        assert conviction == 25

    def test_conviction_always_bounded(self):
        scores = {"quality": 1, "valuation": 1}
        conviction = self.engine._compute_conviction(scores)
        assert 1 <= conviction <= 100


# --- Tests for Full analyse() Method ---


class TestAnalyseIntegration:
    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    def test_full_analysis_all_data(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.20,
            net_profit_margin=0.15,
            return_on_equity=0.18,
            pe_ratio=15.0,
            pe_5y_avg=20.0,
            ps_ratio=3.0,
            ps_5y_avg=5.0,
        )
        price_history = _make_price_history(num_bars=300, trend=0.001)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert isinstance(result, AnalysisResult)
        assert result.ticker == "AAPL"
        assert 1 <= result.conviction_score <= 100
        assert result.quality_score is not None
        assert result.valuation_score is not None
        assert result.trend_score is not None
        assert result.risk_score is not None
        assert result.upside_estimate is not None
        assert result.skipped_assessments == []
        assert result.timestamp is not None

    def test_analysis_skips_quality_when_no_fundamentals(self):
        fundamentals = _make_fundamentals(pe_ratio=15.0, pe_5y_avg=20.0)
        price_history = _make_price_history(num_bars=300, trend=0.001)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert "quality" in result.skipped_assessments
        assert result.quality_score is None
        # Upside depends on quality, but uses default 50 when quality missing
        # so upside might still be computed

    def test_analysis_skips_valuation_when_no_ratios(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.10, net_profit_margin=0.10, return_on_equity=0.10
        )
        price_history = _make_price_history(num_bars=300, trend=0.001)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert "valuation" in result.skipped_assessments
        assert result.valuation_score is None

    def test_analysis_skips_trend_with_insufficient_bars(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.10, pe_ratio=15.0
        )
        price_history = _make_price_history(num_bars=5)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert "trend" in result.skipped_assessments
        assert result.trend_score is None

    def test_analysis_skips_risk_with_insufficient_bars(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.10, pe_ratio=15.0
        )
        price_history = _make_price_history(num_bars=1)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert "risk" in result.skipped_assessments
        assert result.risk_score is None

    def test_analysis_all_skipped_minimal_data(self):
        fundamentals = _make_fundamentals()
        price_history = PriceHistory(
            ticker="AAPL", bars=[], start_date=date(2020, 1, 1), end_date=date(2020, 1, 1)
        )

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert "quality" in result.skipped_assessments
        assert "valuation" in result.skipped_assessments
        assert "trend" in result.skipped_assessments
        assert "risk" in result.skipped_assessments
        assert "upside" in result.skipped_assessments
        assert result.conviction_score == 1  # Minimum when all skipped

    def test_sub_scores_match_top_level_fields(self):
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.20,
            net_profit_margin=0.15,
            return_on_equity=0.18,
            pe_ratio=15.0,
            pe_5y_avg=20.0,
        )
        price_history = _make_price_history(num_bars=300, trend=0.001)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert result.quality_score == result.sub_scores.quality
        assert result.valuation_score == result.sub_scores.valuation
        assert result.trend_score == result.sub_scores.trend
        assert result.risk_score == result.sub_scores.risk

    def test_all_scores_in_valid_range(self):
        """All computed scores must be in [1, 100]."""
        fundamentals = _make_fundamentals(
            revenue_growth_3y=0.05,
            net_profit_margin=0.02,
            return_on_equity=0.08,
            pe_ratio=25.0,
            pe_5y_avg=18.0,
            ps_ratio=8.0,
            ps_5y_avg=6.0,
        )
        price_history = _make_price_history(num_bars=300, trend=-0.001)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        if result.quality_score is not None:
            assert 1 <= result.quality_score <= 100
        if result.valuation_score is not None:
            assert 1 <= result.valuation_score <= 100
        if result.trend_score is not None:
            assert 1 <= result.trend_score <= 100
        if result.risk_score is not None:
            assert 1 <= result.risk_score <= 100
        assert 1 <= result.conviction_score <= 100

    def test_timestamp_is_set(self):
        fundamentals = _make_fundamentals(revenue_growth_3y=0.10)
        price_history = _make_price_history(num_bars=50)

        result = self.engine.analyse("AAPL", price_history, fundamentals)

        assert result.timestamp is not None
        assert result.timestamp.tzinfo == timezone.utc
