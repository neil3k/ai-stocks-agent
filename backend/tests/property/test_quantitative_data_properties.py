# Feature: ai-stock-trading-agent, Property 18: Quantitative data inclusion in recommendations
"""Property-based tests for quantitative data inclusion in recommendations.

**Validates: Requirements 9.4**

Property 18: Quantitative data inclusion in recommendations
- For ANY generated recommendation (whether AI-generated or template-based), the output
  SHALL include the quantitative data values (price, volume, P/E ratio, moving averages,
  and other consumed metrics) alongside the narrative thesis.
- Specifically: if a metric is present in the input (non-None), it must appear in the
  quantitative_data output dict.
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals
from src.services.openai_client import (
    OpenAIClient,
    PriceHistorySummary,
    ThesisResult,
    _extract_quantitative_data,
)


# --- Hypothesis Strategies ---

# Strategy for ticker symbols
ticker_st = st.from_regex(r"[A-Z]{1,5}(\.[A-Z])?", fullmatch=True)

# Strategy for sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Strategy for conviction score (always present, 1-100)
conviction_score_st = st.integers(min_value=1, max_value=100)

# Strategy for optional upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=-50.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional positive floats (P/E, P/S, etc.)
optional_positive_float_st = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional ratio/percentage values (dividend yield, margins)
optional_ratio_st = st.one_of(
    st.none(),
    st.floats(min_value=-1.0, max_value=5.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional market cap
optional_market_cap_st = st.one_of(
    st.none(),
    st.floats(min_value=1e6, max_value=1e13, allow_nan=False, allow_infinity=False),
)

# Strategy for optional sector string
optional_sector_st = st.one_of(st.none(), st.sampled_from(["Technology", "Healthcare", "Financial", "Energy", "Consumer"]))

# Strategy for optional currency
optional_currency_st = st.one_of(st.none(), st.sampled_from(["USD", "GBP"]))

# Strategy for optional price
optional_price_st = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=50000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional volume
optional_volume_st = st.one_of(st.none(), st.integers(min_value=1, max_value=1_000_000_000))

# Strategy for optional RSI
optional_rsi_st = st.one_of(
    st.none(),
    st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
)

# Strategy for skipped assessments
skipped_assessments_st = st.lists(
    st.sampled_from(["quality", "valuation", "trend", "risk", "upside"]),
    max_size=5,
    unique=True,
)


@st.composite
def analysis_result_st(draw):
    """Generate an AnalysisResult with random sub-scores."""
    ticker = draw(ticker_st)
    quality = draw(optional_score_st)
    valuation = draw(optional_score_st)
    trend = draw(optional_score_st)
    risk = draw(optional_score_st)
    upside_est = draw(optional_upside_st)
    conviction = draw(conviction_score_st)
    skipped = draw(skipped_assessments_st)

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality,
        valuation_score=valuation,
        trend_score=trend,
        risk_score=risk,
        upside_estimate=upside_est,
        sub_scores=SubScores(
            quality=quality,
            valuation=valuation,
            trend=trend,
            risk=risk,
        ),
        conviction_score=conviction,
        skipped_assessments=skipped,
    )


@st.composite
def fundamentals_st(draw):
    """Generate Fundamentals with random optional fields."""
    ticker = draw(ticker_st)
    pe = draw(optional_positive_float_st)
    ps = draw(optional_positive_float_st)
    div_yield = draw(optional_ratio_st)
    mkt_cap = draw(optional_market_cap_st)
    mkt_cap_currency = draw(optional_currency_st) if mkt_cap is not None else None
    rev_growth = draw(optional_ratio_st)
    margin = draw(optional_ratio_st)
    roe = draw(optional_ratio_st)
    pe_5y = draw(optional_positive_float_st)
    ps_5y = draw(optional_positive_float_st)
    sector = draw(optional_sector_st)

    return Fundamentals(
        ticker=ticker,
        pe_ratio=pe,
        ps_ratio=ps,
        dividend_yield=div_yield,
        market_cap=mkt_cap,
        market_cap_currency=mkt_cap_currency,
        revenue_growth_3y=rev_growth,
        net_profit_margin=margin,
        return_on_equity=roe,
        pe_5y_avg=pe_5y,
        ps_5y_avg=ps_5y,
        sector=sector,
    )


@st.composite
def price_summary_st(draw):
    """Generate an optional PriceHistorySummary."""
    use_summary = draw(st.booleans())
    if not use_summary:
        return None

    current_price = draw(
        st.floats(min_value=0.01, max_value=50000.0, allow_nan=False, allow_infinity=False)
    )
    ma50 = draw(optional_price_st)
    ma200 = draw(optional_price_st)
    rsi = draw(optional_rsi_st)
    volume = draw(optional_volume_st)

    return PriceHistorySummary(
        current_price=current_price,
        ma50=ma50,
        ma200=ma200,
        rsi=rsi,
        volume=volume,
    )


# --- Property Tests ---


class TestQuantitativeDataInclusionProperties:
    """Property 18: Quantitative data inclusion in recommendations.

    **Validates: Requirements 9.4**
    """

    @given(
        analysis=analysis_result_st(),
        fundamentals=fundamentals_st(),
        price_summary=price_summary_st(),
    )
    @settings(max_examples=100)
    def test_non_none_analysis_metrics_appear_in_quantitative_data(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: PriceHistorySummary | None,
    ):
        """For ANY input where an analysis metric is non-None, it SHALL appear in quantitative_data.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals, price_summary)

        # Ticker and conviction are always present
        assert "ticker" in data, "ticker must always be in quantitative_data"
        assert data["ticker"] == analysis.ticker
        assert "conviction_score" in data, "conviction_score must always be in quantitative_data"
        assert data["conviction_score"] == analysis.conviction_score

        # Analysis sub-scores: if non-None in input, must be in output
        if analysis.quality_score is not None:
            assert "quality_score" in data, (
                f"quality_score={analysis.quality_score} present in input but missing from quantitative_data"
            )
            assert data["quality_score"] == analysis.quality_score

        if analysis.valuation_score is not None:
            assert "valuation_score" in data, (
                f"valuation_score={analysis.valuation_score} present in input but missing from quantitative_data"
            )
            assert data["valuation_score"] == analysis.valuation_score

        if analysis.trend_score is not None:
            assert "trend_score" in data, (
                f"trend_score={analysis.trend_score} present in input but missing from quantitative_data"
            )
            assert data["trend_score"] == analysis.trend_score

        if analysis.risk_score is not None:
            assert "risk_score" in data, (
                f"risk_score={analysis.risk_score} present in input but missing from quantitative_data"
            )
            assert data["risk_score"] == analysis.risk_score

        if analysis.upside_estimate is not None:
            assert "upside_estimate_pct" in data, (
                f"upside_estimate={analysis.upside_estimate} present in input but missing from quantitative_data"
            )
            assert data["upside_estimate_pct"] == analysis.upside_estimate

    @given(
        analysis=analysis_result_st(),
        fundamentals=fundamentals_st(),
        price_summary=price_summary_st(),
    )
    @settings(max_examples=100)
    def test_non_none_fundamentals_appear_in_quantitative_data(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: PriceHistorySummary | None,
    ):
        """For ANY input where a fundamental metric is non-None, it SHALL appear in quantitative_data.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals, price_summary)

        if fundamentals.pe_ratio is not None:
            assert "pe_ratio" in data, (
                f"pe_ratio={fundamentals.pe_ratio} present in input but missing from quantitative_data"
            )
            assert data["pe_ratio"] == fundamentals.pe_ratio

        if fundamentals.ps_ratio is not None:
            assert "ps_ratio" in data, (
                f"ps_ratio={fundamentals.ps_ratio} present in input but missing from quantitative_data"
            )
            assert data["ps_ratio"] == fundamentals.ps_ratio

        if fundamentals.dividend_yield is not None:
            assert "dividend_yield" in data, (
                f"dividend_yield={fundamentals.dividend_yield} present in input but missing from quantitative_data"
            )
            assert data["dividend_yield"] == fundamentals.dividend_yield

        if fundamentals.market_cap is not None:
            assert "market_cap" in data, (
                f"market_cap={fundamentals.market_cap} present in input but missing from quantitative_data"
            )
            assert data["market_cap"] == fundamentals.market_cap

        if fundamentals.revenue_growth_3y is not None:
            assert "revenue_growth_3y" in data, (
                f"revenue_growth_3y={fundamentals.revenue_growth_3y} present in input but missing from quantitative_data"
            )
            assert data["revenue_growth_3y"] == fundamentals.revenue_growth_3y

        if fundamentals.net_profit_margin is not None:
            assert "net_profit_margin" in data, (
                f"net_profit_margin={fundamentals.net_profit_margin} present in input but missing from quantitative_data"
            )
            assert data["net_profit_margin"] == fundamentals.net_profit_margin

        if fundamentals.return_on_equity is not None:
            assert "return_on_equity" in data, (
                f"return_on_equity={fundamentals.return_on_equity} present in input but missing from quantitative_data"
            )
            assert data["return_on_equity"] == fundamentals.return_on_equity

        if fundamentals.pe_5y_avg is not None:
            assert "pe_5y_avg" in data, (
                f"pe_5y_avg={fundamentals.pe_5y_avg} present in input but missing from quantitative_data"
            )
            assert data["pe_5y_avg"] == fundamentals.pe_5y_avg

        if fundamentals.ps_5y_avg is not None:
            assert "ps_5y_avg" in data, (
                f"ps_5y_avg={fundamentals.ps_5y_avg} present in input but missing from quantitative_data"
            )
            assert data["ps_5y_avg"] == fundamentals.ps_5y_avg

        if fundamentals.sector is not None:
            assert "sector" in data, (
                f"sector={fundamentals.sector} present in input but missing from quantitative_data"
            )
            assert data["sector"] == fundamentals.sector

    @given(
        analysis=analysis_result_st(),
        fundamentals=fundamentals_st(),
        price_summary=price_summary_st(),
    )
    @settings(max_examples=100)
    def test_non_none_price_metrics_appear_in_quantitative_data(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: PriceHistorySummary | None,
    ):
        """For ANY input where a price metric is non-None, it SHALL appear in quantitative_data.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals, price_summary)

        if price_summary is not None:
            # current_price is always present when price_summary is provided
            assert "current_price" in data, (
                f"current_price={price_summary.current_price} present in input but missing from quantitative_data"
            )
            assert data["current_price"] == price_summary.current_price

            if price_summary.ma50 is not None:
                assert "ma50" in data, (
                    f"ma50={price_summary.ma50} present in input but missing from quantitative_data"
                )
                assert data["ma50"] == price_summary.ma50

            if price_summary.ma200 is not None:
                assert "ma200" in data, (
                    f"ma200={price_summary.ma200} present in input but missing from quantitative_data"
                )
                assert data["ma200"] == price_summary.ma200

            if price_summary.rsi is not None:
                assert "rsi" in data, (
                    f"rsi={price_summary.rsi} present in input but missing from quantitative_data"
                )
                assert data["rsi"] == price_summary.rsi

            if price_summary.volume is not None:
                assert "volume" in data, (
                    f"volume={price_summary.volume} present in input but missing from quantitative_data"
                )
                assert data["volume"] == price_summary.volume

    @given(
        analysis=analysis_result_st(),
        fundamentals=fundamentals_st(),
        price_summary=price_summary_st(),
    )
    @settings(max_examples=100)
    def test_template_fallback_includes_quantitative_data(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: PriceHistorySummary | None,
    ):
        """For ANY template-based (non-AI) output, quantitative_data SHALL be non-empty and include consumed metrics.

        **Validates: Requirements 9.4**

        When OpenAI is unavailable (api_key=None), the client falls back to template output.
        The quantitative_data dict must still contain all non-None input metrics.
        """
        # Create client without API key to force template fallback
        client = OpenAIClient(api_key=None)
        result: ThesisResult = client.generate_thesis(analysis, fundamentals, price_summary)

        # Template-based output should be flagged as non-AI
        assert result.ai_generated is False, "Template fallback should set ai_generated=False"

        # quantitative_data must be non-empty (ticker and conviction always present)
        assert result.quantitative_data, "quantitative_data must not be empty"
        assert "ticker" in result.quantitative_data
        assert "conviction_score" in result.quantitative_data

        # Verify all non-None input metrics appear in quantitative_data
        if analysis.quality_score is not None:
            assert "quality_score" in result.quantitative_data
        if analysis.valuation_score is not None:
            assert "valuation_score" in result.quantitative_data
        if analysis.trend_score is not None:
            assert "trend_score" in result.quantitative_data
        if analysis.risk_score is not None:
            assert "risk_score" in result.quantitative_data
        if analysis.upside_estimate is not None:
            assert "upside_estimate_pct" in result.quantitative_data

        if fundamentals.pe_ratio is not None:
            assert "pe_ratio" in result.quantitative_data
        if fundamentals.market_cap is not None:
            assert "market_cap" in result.quantitative_data

        if price_summary is not None:
            assert "current_price" in result.quantitative_data
            if price_summary.ma50 is not None:
                assert "ma50" in result.quantitative_data
            if price_summary.ma200 is not None:
                assert "ma200" in result.quantitative_data
            if price_summary.rsi is not None:
                assert "rsi" in result.quantitative_data
            if price_summary.volume is not None:
                assert "volume" in result.quantitative_data
