"""Property-based tests for quantitative data inclusion in recommendations.

# Feature: ai-stock-trading-agent, Property 18: Quantitative data inclusion in recommendations

**Validates: Requirements 9.4**

Property 18: Quantitative data inclusion in recommendations
- For ANY generated recommendation (whether AI-generated or template-based),
  the output SHALL include the quantitative data values (price, volume, P/E ratio,
  moving averages, and other consumed metrics) alongside the narrative thesis.
- Ticker and conviction_score SHALL ALWAYS be present in quantitative_data.
- For ANY non-None field in AnalysisResult or Fundamentals, the quantitative_data
  dict SHALL include that field.
"""

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals
from src.services.openai_client import _extract_quantitative_data, OpenAIClient, ThesisResult


# --- Hypothesis Strategies ---

# Strategy for ticker symbols
ticker_st = st.sampled_from([
    "AAPL", "MSFT", "GOOGL", "AMZN", "VWRL.L", "HSBA.L", "TSLA", "META",
])

# Strategy for optional sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Strategy for conviction score (always present, 1-100)
conviction_score_st = st.integers(min_value=1, max_value=100)

# Strategy for optional upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=-50.0, max_value=500.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional positive floats (P/E, P/S ratios, etc.)
optional_positive_float_st = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=1000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional decimal fractions (yields, margins, growth rates)
optional_fraction_st = st.one_of(
    st.none(),
    st.floats(min_value=-1.0, max_value=5.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional market cap
optional_market_cap_st = st.one_of(
    st.none(),
    st.floats(min_value=1e6, max_value=5e12, allow_nan=False, allow_infinity=False),
)

# Strategy for optional market cap currency
optional_currency_st = st.one_of(st.none(), st.sampled_from(["USD", "GBP"]))

# Strategy for optional sector
optional_sector_st = st.one_of(
    st.none(),
    st.sampled_from([
        "Technology", "Healthcare", "Financials", "Consumer Discretionary",
        "Energy", "Industrials", "Global Equity",
    ]),
)

# Strategy for skipped assessments
skipped_assessments_st = st.lists(
    st.sampled_from(["quality", "valuation", "trend", "risk", "upside"]),
    min_size=0,
    max_size=3,
    unique=True,
)


# Composite strategy for AnalysisResult
@st.composite
def analysis_result_st(draw):
    """Generate arbitrary AnalysisResult instances."""
    ticker = draw(ticker_st)
    quality_score = draw(optional_score_st)
    valuation_score = draw(optional_score_st)
    trend_score = draw(optional_score_st)
    risk_score = draw(optional_score_st)
    upside_estimate = draw(optional_upside_st)
    conviction_score = draw(conviction_score_st)
    skipped = draw(skipped_assessments_st)

    sub_scores = SubScores(
        quality=quality_score,
        valuation=valuation_score,
        trend=trend_score,
        risk=risk_score,
        upside=None,
    )

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality_score,
        valuation_score=valuation_score,
        trend_score=trend_score,
        risk_score=risk_score,
        upside_estimate=upside_estimate,
        sub_scores=sub_scores,
        conviction_score=conviction_score,
        skipped_assessments=skipped,
    )


# Composite strategy for Fundamentals
@st.composite
def fundamentals_st(draw):
    """Generate arbitrary Fundamentals instances."""
    ticker = draw(ticker_st)
    pe_ratio = draw(optional_positive_float_st)
    ps_ratio = draw(optional_positive_float_st)
    dividend_yield = draw(optional_fraction_st)
    market_cap = draw(optional_market_cap_st)
    market_cap_currency = draw(optional_currency_st) if market_cap is not None else None
    revenue_growth_3y = draw(optional_fraction_st)
    net_profit_margin = draw(optional_fraction_st)
    return_on_equity = draw(optional_fraction_st)
    pe_5y_avg = draw(optional_positive_float_st)
    ps_5y_avg = draw(optional_positive_float_st)
    sector = draw(optional_sector_st)

    return Fundamentals(
        ticker=ticker,
        pe_ratio=pe_ratio,
        ps_ratio=ps_ratio,
        dividend_yield=dividend_yield,
        market_cap=market_cap,
        market_cap_currency=market_cap_currency,
        revenue_growth_3y=revenue_growth_3y,
        net_profit_margin=net_profit_margin,
        return_on_equity=return_on_equity,
        pe_5y_avg=pe_5y_avg,
        ps_5y_avg=ps_5y_avg,
        sector=sector,
    )


# --- Property Tests ---


class TestQuantitativeDataInclusion:
    """Property 18: Quantitative data inclusion in recommendations.

    **Validates: Requirements 9.4**
    """

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_ticker_always_present(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY analysis result and fundamentals, the quantitative_data dict
        SHALL ALWAYS include the ticker field.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals)

        assert "ticker" in data
        assert data["ticker"] == analysis.ticker

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_conviction_score_always_present(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY analysis result and fundamentals, the quantitative_data dict
        SHALL ALWAYS include the conviction_score field.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals)

        assert "conviction_score" in data
        assert data["conviction_score"] == analysis.conviction_score

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_non_none_analysis_fields_included(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY non-None field in AnalysisResult, the quantitative_data dict
        SHALL include that field's corresponding key.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals)

        # Map of AnalysisResult fields to expected quantitative_data keys
        analysis_field_mapping = {
            "quality_score": "quality_score",
            "valuation_score": "valuation_score",
            "trend_score": "trend_score",
            "risk_score": "risk_score",
            "upside_estimate": "upside_estimate_pct",
        }

        for field_name, data_key in analysis_field_mapping.items():
            value = getattr(analysis, field_name)
            if value is not None:
                assert data_key in data, (
                    f"Non-None field '{field_name}' (value={value}) should produce "
                    f"key '{data_key}' in quantitative_data, but it was missing"
                )
                assert data[data_key] == value

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_non_none_fundamentals_fields_included(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY non-None field in Fundamentals, the quantitative_data dict
        SHALL include that field's corresponding key.

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals)

        # Map of Fundamentals fields to expected quantitative_data keys
        fundamentals_field_mapping = {
            "pe_ratio": "pe_ratio",
            "ps_ratio": "ps_ratio",
            "dividend_yield": "dividend_yield",
            "market_cap": "market_cap",
            "revenue_growth_3y": "revenue_growth_3y",
            "net_profit_margin": "net_profit_margin",
            "return_on_equity": "return_on_equity",
            "pe_5y_avg": "pe_5y_avg",
            "ps_5y_avg": "ps_5y_avg",
            "sector": "sector",
        }

        for field_name, data_key in fundamentals_field_mapping.items():
            value = getattr(fundamentals, field_name)
            if value is not None:
                assert data_key in data, (
                    f"Non-None fundamentals field '{field_name}' (value={value}) should "
                    f"produce key '{data_key}' in quantitative_data, but it was missing"
                )
                assert data[data_key] == value

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_none_fields_excluded(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY field that is None in AnalysisResult or Fundamentals,
        the quantitative_data dict SHALL NOT include that field's key
        (keeping the output focused on available data only).

        **Validates: Requirements 9.4**
        """
        data = _extract_quantitative_data(analysis, fundamentals)

        # Check analysis fields - if None, the key should NOT be present
        analysis_field_mapping = {
            "quality_score": "quality_score",
            "valuation_score": "valuation_score",
            "trend_score": "trend_score",
            "risk_score": "risk_score",
            "upside_estimate": "upside_estimate_pct",
        }

        for field_name, data_key in analysis_field_mapping.items():
            value = getattr(analysis, field_name)
            if value is None:
                assert data_key not in data, (
                    f"None field '{field_name}' should NOT produce key '{data_key}' "
                    f"in quantitative_data, but it was present with value {data.get(data_key)}"
                )

        # Check fundamentals fields
        fundamentals_field_mapping = {
            "pe_ratio": "pe_ratio",
            "ps_ratio": "ps_ratio",
            "dividend_yield": "dividend_yield",
            "market_cap": "market_cap",
            "revenue_growth_3y": "revenue_growth_3y",
            "net_profit_margin": "net_profit_margin",
            "return_on_equity": "return_on_equity",
            "pe_5y_avg": "pe_5y_avg",
            "ps_5y_avg": "ps_5y_avg",
            "sector": "sector",
        }

        for field_name, data_key in fundamentals_field_mapping.items():
            value = getattr(fundamentals, field_name)
            if value is None:
                assert data_key not in data, (
                    f"None fundamentals field '{field_name}' should NOT produce key "
                    f"'{data_key}' in quantitative_data, but it was present"
                )

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_thesis_result_includes_quantitative_data(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """For ANY generated recommendation (template fallback, since no API key),
        the ThesisResult SHALL include quantitative_data with ticker and conviction_score.

        **Validates: Requirements 9.4**
        """
        # Use OpenAIClient without API key to trigger template fallback
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(analysis, fundamentals)

        assert isinstance(result, ThesisResult)
        assert isinstance(result.quantitative_data, dict)
        assert "ticker" in result.quantitative_data
        assert result.quantitative_data["ticker"] == analysis.ticker
        assert "conviction_score" in result.quantitative_data
        assert result.quantitative_data["conviction_score"] == analysis.conviction_score

        # The result should also have a thesis and risks
        assert result.thesis
        assert len(result.risks) >= 2
        # Template fallback should be flagged as non-AI
        assert result.ai_generated is False

    @given(analysis=analysis_result_st(), fundamentals=fundamentals_st())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_market_cap_currency_included_when_market_cap_present(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
    ):
        """When market_cap is non-None and market_cap_currency is non-None,
        the quantitative_data SHALL include both market_cap and market_cap_currency.

        **Validates: Requirements 9.4**
        """
        assume(fundamentals.market_cap is not None)
        assume(fundamentals.market_cap_currency is not None)

        data = _extract_quantitative_data(analysis, fundamentals)

        assert "market_cap" in data
        assert "market_cap_currency" in data
        assert data["market_cap"] == fundamentals.market_cap
        assert data["market_cap_currency"] == fundamentals.market_cap_currency
