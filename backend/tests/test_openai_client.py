"""Unit tests for the OpenAI client service."""

from unittest.mock import MagicMock, patch

import pytest

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals
from src.services.openai_client import (
    OpenAIClient,
    PriceHistorySummary,
    ThesisResult,
    _build_prompt,
    _extract_quantitative_data,
    _generate_template_thesis,
    _parse_ai_response,
)


@pytest.fixture
def sample_analysis() -> AnalysisResult:
    """Create a sample AnalysisResult for testing."""
    return AnalysisResult(
        ticker="AAPL",
        quality_score=75,
        valuation_score=60,
        trend_score=68,
        risk_score=72,
        upside_estimate=85.5,
        sub_scores=SubScores(
            quality=75, valuation=60, trend=68, risk=72, upside=86
        ),
        conviction_score=70,
        skipped_assessments=[],
    )


@pytest.fixture
def sample_fundamentals() -> Fundamentals:
    """Create sample Fundamentals for testing."""
    return Fundamentals(
        ticker="AAPL",
        pe_ratio=28.5,
        ps_ratio=7.2,
        dividend_yield=0.005,
        market_cap=2800000000000.0,
        market_cap_currency="USD",
        revenue_growth_3y=0.08,
        net_profit_margin=0.25,
        return_on_equity=0.45,
        pe_5y_avg=25.0,
        ps_5y_avg=6.5,
        sector="Technology",
    )


@pytest.fixture
def sample_price_summary() -> PriceHistorySummary:
    """Create a sample PriceHistorySummary for testing."""
    return PriceHistorySummary(
        current_price=185.50,
        ma50=180.25,
        ma200=170.10,
        rsi=58.3,
        volume=52_000_000,
    )


@pytest.fixture
def minimal_analysis() -> AnalysisResult:
    """Create an AnalysisResult with minimal data (many fields skipped)."""
    return AnalysisResult(
        ticker="UNKNOWN",
        quality_score=None,
        valuation_score=None,
        trend_score=40,
        risk_score=None,
        upside_estimate=None,
        sub_scores=SubScores(
            quality=None, valuation=None, trend=40, risk=None, upside=None
        ),
        conviction_score=40,
        skipped_assessments=["quality", "valuation", "risk", "upside"],
    )


@pytest.fixture
def minimal_fundamentals() -> Fundamentals:
    """Create Fundamentals with minimal data."""
    return Fundamentals(ticker="UNKNOWN")


class TestExtractQuantitativeData:
    """Tests for the _extract_quantitative_data helper."""

    def test_extracts_all_available_data(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        data = _extract_quantitative_data(sample_analysis, sample_fundamentals)

        assert data["ticker"] == "AAPL"
        assert data["conviction_score"] == 70
        assert data["quality_score"] == 75
        assert data["valuation_score"] == 60
        assert data["trend_score"] == 68
        assert data["risk_score"] == 72
        assert data["upside_estimate_pct"] == 85.5
        assert data["pe_ratio"] == 28.5
        assert data["ps_ratio"] == 7.2
        assert data["dividend_yield"] == 0.005
        assert data["market_cap"] == 2800000000000.0
        assert data["market_cap_currency"] == "USD"
        assert data["revenue_growth_3y"] == 0.08
        assert data["net_profit_margin"] == 0.25
        assert data["return_on_equity"] == 0.45
        assert data["pe_5y_avg"] == 25.0
        assert data["ps_5y_avg"] == 6.5
        assert data["sector"] == "Technology"

    def test_skips_none_values(
        self, minimal_analysis: AnalysisResult, minimal_fundamentals: Fundamentals
    ):
        data = _extract_quantitative_data(minimal_analysis, minimal_fundamentals)

        assert data["ticker"] == "UNKNOWN"
        assert data["conviction_score"] == 40
        assert data["trend_score"] == 40
        assert "quality_score" not in data
        assert "valuation_score" not in data
        assert "risk_score" not in data
        assert "pe_ratio" not in data
        assert "market_cap" not in data

    def test_includes_price_summary_data(
        self,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
        sample_price_summary: PriceHistorySummary,
    ):
        data = _extract_quantitative_data(
            sample_analysis, sample_fundamentals, sample_price_summary
        )

        assert data["current_price"] == 185.50
        assert data["ma50"] == 180.25
        assert data["ma200"] == 170.10
        assert data["rsi"] == 58.3
        assert data["volume"] == 52_000_000

    def test_handles_partial_price_summary(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        price_summary = PriceHistorySummary(current_price=100.0, ma50=95.0)
        data = _extract_quantitative_data(
            sample_analysis, sample_fundamentals, price_summary
        )

        assert data["current_price"] == 100.0
        assert data["ma50"] == 95.0
        assert "ma200" not in data
        assert "rsi" not in data
        assert "volume" not in data

    def test_no_price_summary_omits_price_fields(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        data = _extract_quantitative_data(sample_analysis, sample_fundamentals, None)

        assert "current_price" not in data
        assert "ma50" not in data
        assert "ma200" not in data
        assert "rsi" not in data
        assert "volume" not in data


class TestParseAiResponse:
    """Tests for the _parse_ai_response helper."""

    def test_parses_well_formatted_response(self):
        response = """THESIS:
This is a test thesis for AAPL. The stock has strong fundamentals with a P/E of 28.5.

RISKS:
- Valuation risk: P/E of 28.5 is above the 5-year average of 25.0
- Market risk: Technology sector may face headwinds
- Growth risk: Revenue growth of 8% may slow"""

        thesis, risks = _parse_ai_response(response)

        assert "test thesis for AAPL" in thesis
        assert len(risks) == 3
        assert "P/E of 28.5" in risks[0]

    def test_handles_missing_risks_section(self):
        response = "THESIS:\nThis is a thesis without risks section."

        thesis, risks = _parse_ai_response(response)

        assert "thesis without risks" in thesis
        assert len(risks) == 0

    def test_caps_risks_at_five(self):
        response = """THESIS:
Test thesis.

RISKS:
- Risk 1
- Risk 2
- Risk 3
- Risk 4
- Risk 5
- Risk 6
- Risk 7"""

        thesis, risks = _parse_ai_response(response)

        assert len(risks) == 5

    def test_handles_no_thesis_prefix(self):
        response = """Some text without the THESIS prefix.

RISKS:
- Risk one
- Risk two"""

        thesis, risks = _parse_ai_response(response)

        assert "Some text" in thesis
        assert len(risks) == 2


class TestGenerateTemplateThesis:
    """Tests for the template-based fallback thesis generation."""

    def test_generates_buy_thesis_for_high_conviction(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        thesis, risks = _generate_template_thesis(sample_analysis, sample_fundamentals)

        assert len(thesis) >= 100
        assert "AAPL" in thesis
        assert "70/100" in thesis
        assert "buy" in thesis.lower()
        assert len(risks) >= 2
        assert len(risks) <= 5

    def test_generates_hold_thesis_for_moderate_conviction(
        self, sample_fundamentals: Fundamentals
    ):
        analysis = AnalysisResult(
            ticker="MSFT",
            quality_score=55,
            valuation_score=50,
            trend_score=45,
            risk_score=55,
            upside_estimate=50.0,
            sub_scores=SubScores(
                quality=55, valuation=50, trend=45, risk=55, upside=50
            ),
            conviction_score=50,
            skipped_assessments=[],
        )
        thesis, risks = _generate_template_thesis(analysis, sample_fundamentals)

        assert "hold" in thesis.lower()
        assert len(risks) >= 2

    def test_generates_sell_thesis_for_low_conviction(
        self, sample_fundamentals: Fundamentals
    ):
        analysis = AnalysisResult(
            ticker="BAD",
            quality_score=20,
            valuation_score=25,
            trend_score=15,
            risk_score=30,
            upside_estimate=15.0,
            sub_scores=SubScores(
                quality=20, valuation=25, trend=15, risk=30, upside=15
            ),
            conviction_score=25,
            skipped_assessments=[],
        )
        thesis, risks = _generate_template_thesis(analysis, sample_fundamentals)

        assert "sell" in thesis.lower()
        assert len(risks) >= 2

    def test_handles_minimal_data(
        self, minimal_analysis: AnalysisResult, minimal_fundamentals: Fundamentals
    ):
        thesis, risks = _generate_template_thesis(
            minimal_analysis, minimal_fundamentals
        )

        assert len(thesis) >= 100
        assert "UNKNOWN" in thesis
        assert len(risks) >= 2
        assert len(risks) <= 5

    def test_includes_quantitative_values(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        thesis, risks = _generate_template_thesis(sample_analysis, sample_fundamentals)

        # Should include specific numeric values
        assert "75/100" in thesis  # quality score
        assert "28.5" in thesis or "28.50" in thesis  # P/E ratio

    def test_mentions_skipped_assessments(
        self, minimal_analysis: AnalysisResult, minimal_fundamentals: Fundamentals
    ):
        thesis, _ = _generate_template_thesis(
            minimal_analysis, minimal_fundamentals
        )
        assert "unavailable" in thesis.lower()
        assert "quality" in thesis.lower()

    def test_always_produces_at_least_two_risks(
        self, minimal_analysis: AnalysisResult, minimal_fundamentals: Fundamentals
    ):
        _, risks = _generate_template_thesis(
            minimal_analysis, minimal_fundamentals
        )
        assert len(risks) >= 2

    def test_includes_price_summary_in_thesis(
        self,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
        sample_price_summary: PriceHistorySummary,
    ):
        thesis, risks = _generate_template_thesis(
            sample_analysis, sample_fundamentals, sample_price_summary
        )

        # Should include price-related data
        assert "185.50" in thesis  # current_price
        assert "180.25" in thesis  # ma50
        assert "170.10" in thesis  # ma200
        assert "58.3" in thesis  # RSI
        assert "52,000,000" in thesis  # volume

    def test_identifies_overbought_rsi(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        price_summary = PriceHistorySummary(
            current_price=200.0, ma50=190.0, ma200=180.0, rsi=75.0
        )
        thesis, risks = _generate_template_thesis(
            sample_analysis, sample_fundamentals, price_summary
        )

        assert "overbought" in thesis.lower()
        # Should generate RSI-based risk
        any_rsi_risk = any("rsi" in r.lower() or "overbought" in r.lower() for r in risks)
        assert any_rsi_risk

    def test_identifies_price_below_ma200_risk(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        price_summary = PriceHistorySummary(
            current_price=150.0, ma50=155.0, ma200=170.0, rsi=45.0
        )
        thesis, risks = _generate_template_thesis(
            sample_analysis, sample_fundamentals, price_summary
        )

        # Should generate a trend risk about price below MA200
        any_ma200_risk = any("200-day" in r or "ma200" in r.lower() for r in risks)
        assert any_ma200_risk


class TestBuildPrompt:
    """Tests for the _build_prompt helper."""

    def test_includes_ticker(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        prompt = _build_prompt(sample_analysis, sample_fundamentals)
        assert "AAPL" in prompt

    def test_includes_conviction_score(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        prompt = _build_prompt(sample_analysis, sample_fundamentals)
        assert "70/100" in prompt

    def test_includes_fundamentals(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        prompt = _build_prompt(sample_analysis, sample_fundamentals)
        assert "28.5" in prompt or "28.50" in prompt  # P/E
        assert "Technology" in prompt  # sector

    def test_includes_price_summary(
        self,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
        sample_price_summary: PriceHistorySummary,
    ):
        prompt = _build_prompt(sample_analysis, sample_fundamentals, sample_price_summary)
        assert "185.50" in prompt  # current_price
        assert "180.25" in prompt  # MA50
        assert "170.10" in prompt  # MA200
        assert "58.3" in prompt  # RSI
        assert "52,000,000" in prompt  # volume

    def test_prompt_without_price_summary_omits_price_data(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        prompt = _build_prompt(sample_analysis, sample_fundamentals, None)
        assert "Current Price:" not in prompt
        assert "MA50" not in prompt
        assert "MA200" not in prompt


class TestOpenAIClient:
    """Tests for the OpenAIClient class."""

    def test_uses_template_when_no_api_key(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        """When no API key is provided, should use template fallback."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert isinstance(result, ThesisResult)
        assert result.ai_generated is False
        assert len(result.thesis) >= 100
        assert len(result.risks) >= 2
        assert len(result.risks) <= 5
        assert result.quantitative_data["ticker"] == "AAPL"

    def test_template_result_includes_quantitative_data(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        """Template fallback should include quantitative data."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert "pe_ratio" in result.quantitative_data
        assert result.quantitative_data["pe_ratio"] == 28.5
        assert "conviction_score" in result.quantitative_data

    def test_template_includes_price_summary_in_quantitative_data(
        self,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
        sample_price_summary: PriceHistorySummary,
    ):
        """Template fallback should include price summary in quantitative data."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(
            sample_analysis, sample_fundamentals, sample_price_summary
        )

        assert result.ai_generated is False
        assert result.quantitative_data["current_price"] == 185.50
        assert result.quantitative_data["ma50"] == 180.25
        assert result.quantitative_data["ma200"] == 170.10
        assert result.quantitative_data["rsi"] == 58.3
        assert result.quantitative_data["volume"] == 52_000_000

    @patch("src.services.openai_client.OpenAI")
    def test_successful_ai_generation(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
    ):
        """When API responds correctly, should return AI-generated result."""
        # Mock the OpenAI response
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = """THESIS:
Apple Inc presents a compelling buying opportunity. With a conviction score of 70/100, 
the analysis reveals strong business quality metrics. The quality score of 75/100 is 
supported by robust return on equity of 45.0% and a healthy net profit margin of 25.0%. 
Revenue growth of 8.0% over 3 years demonstrates consistent top-line expansion. 
The P/E ratio of 28.50 sits slightly above its 5-year average of 25.00, suggesting 
mild premium valuation, though justified by the quality metrics. Technical indicators 
with a trend score of 68/100 show positive momentum. The risk score of 72/100 indicates 
manageable downside based on historical drawdowns. The estimated 3-year upside of 85.5% 
further supports the bullish thesis. Our directional conclusion is to buy.

RISKS:
- Valuation premium: Current P/E of 28.50 exceeds the 5-year average of 25.00, suggesting limited margin of safety
- Growth deceleration: Revenue growth of 8.0% may slow given the large market cap of USD 2,800,000,000,000
- Sector concentration: Technology sector exposure increases correlation risk during tech selloffs"""

        mock_client.chat.completions.create.return_value = mock_response

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert result.ai_generated is True
        assert "Apple" in result.thesis
        assert len(result.risks) >= 2
        assert len(result.risks) <= 5

    @patch("src.services.openai_client.OpenAI")
    def test_successful_ai_generation_with_price_summary(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
        sample_price_summary: PriceHistorySummary,
    ):
        """When API responds with price data in context, includes it in quantitative_data."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = """THESIS:
Apple at 185.50 trades above both MA50 (180.25) and MA200 (170.10), confirming uptrend.
RSI at 58.3 shows balanced momentum. The P/E of 28.50 is above the 5-year average 
but justified by quality. Volume of 52M supports institutional interest. Buy.

RISKS:
- Valuation: P/E of 28.50 vs 5-year avg of 25.00 leaves limited margin of safety
- RSI momentum: At 58.3, approaching overbought territory with limited further upside"""

        mock_client.chat.completions.create.return_value = mock_response

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(
            sample_analysis, sample_fundamentals, sample_price_summary
        )

        assert result.ai_generated is True
        assert result.quantitative_data["current_price"] == 185.50
        assert result.quantitative_data["ma50"] == 180.25

    @patch("src.services.openai_client.OpenAI")
    def test_falls_back_on_api_error(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
    ):
        """When API raises an error, should fall back to template."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.chat.completions.create.side_effect = Exception(
            "API connection error"
        )

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert result.ai_generated is False
        assert len(result.thesis) >= 100
        assert len(result.risks) >= 2

    @patch("src.services.openai_client.OpenAI")
    def test_falls_back_on_timeout(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
    ):
        """When API times out, should fall back to template."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.chat.completions.create.side_effect = TimeoutError(
            "Request timed out after 30 seconds"
        )

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert result.ai_generated is False
        assert len(result.thesis) >= 100
        assert len(result.risks) >= 2

    @patch("src.services.openai_client.OpenAI")
    def test_falls_back_on_empty_response(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
    ):
        """When API returns empty content, should fall back to template."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = ""
        mock_client.chat.completions.create.return_value = mock_response

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert result.ai_generated is False

    @patch("src.services.openai_client.OpenAI")
    def test_falls_back_on_insufficient_risks(
        self,
        mock_openai_class,
        sample_analysis: AnalysisResult,
        sample_fundamentals: Fundamentals,
    ):
        """When AI response has fewer than 2 risks, should fall back to template."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = """THESIS:
Some thesis without proper risks section.

RISKS:
- Only one risk here"""
        mock_client.chat.completions.create.return_value = mock_response

        client = OpenAIClient(api_key="test-key")
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        # Should fall back because only 1 risk
        assert result.ai_generated is False
        assert len(result.risks) >= 2

    def test_thesis_result_dataclass(self):
        """ThesisResult dataclass should work correctly."""
        result = ThesisResult(
            thesis="Test thesis",
            risks=["Risk 1", "Risk 2"],
            ai_generated=True,
            quantitative_data={"ticker": "TEST", "pe_ratio": 15.0},
        )

        assert result.thesis == "Test thesis"
        assert result.risks == ["Risk 1", "Risk 2"]
        assert result.ai_generated is True
        assert result.quantitative_data["ticker"] == "TEST"

    def test_price_history_summary_dataclass(self):
        """PriceHistorySummary should work with all and partial fields."""
        full = PriceHistorySummary(
            current_price=100.0, ma50=95.0, ma200=90.0, rsi=55.0, volume=1_000_000
        )
        assert full.current_price == 100.0
        assert full.ma50 == 95.0
        assert full.ma200 == 90.0
        assert full.rsi == 55.0
        assert full.volume == 1_000_000

        partial = PriceHistorySummary(current_price=50.0)
        assert partial.current_price == 50.0
        assert partial.ma50 is None
        assert partial.ma200 is None
        assert partial.rsi is None
        assert partial.volume is None

    def test_timeout_configuration(self):
        """Client should use the configured timeout."""
        client = OpenAIClient(api_key=None, timeout=15)
        assert client._timeout == 15

    def test_default_timeout_is_30_seconds(self):
        """Default timeout should be 30 seconds."""
        client = OpenAIClient(api_key=None)
        assert client._timeout == 30

    def test_default_model(self):
        """Default model should be gpt-4o-mini."""
        client = OpenAIClient(api_key=None)
        assert client._model == "gpt-4o-mini"

    def test_fallback_indicates_non_ai(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        """Fallback output should clearly indicate non-AI generation via ai_generated=False."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        # The ai_generated field should be False for template output
        assert result.ai_generated is False
        # This allows the caller to inform the user it's a non-AI output

    def test_thesis_word_count_within_bounds(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        """Template thesis should be between 100 and 500 words."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        word_count = len(result.thesis.split())
        assert word_count >= 100, f"Thesis too short: {word_count} words"
        assert word_count <= 500, f"Thesis too long: {word_count} words"

    def test_risks_count_within_bounds(
        self, sample_analysis: AnalysisResult, sample_fundamentals: Fundamentals
    ):
        """Template should produce 2-5 risks."""
        client = OpenAIClient(api_key=None)
        result = client.generate_thesis(sample_analysis, sample_fundamentals)

        assert len(result.risks) >= 2
        assert len(result.risks) <= 5
