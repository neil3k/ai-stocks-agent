"""Unit tests for the InstrumentClassifier service.

Tests classification of securities into allowed and prohibited categories,
market cap threshold enforcement, prohibited underlying detection, and
handling of unclassifiable securities.
"""

import pytest

from src.models.instrument import (
    ClassificationResult,
    InstrumentInfo,
    ProhibitedType,
    SecurityCategory,
)
from src.services.instrument_classifier import (
    InstrumentClassifier,
    UK_LARGE_CAP_THRESHOLD_GBP,
    US_LARGE_CAP_THRESHOLD_USD,
)


@pytest.fixture
def classifier():
    return InstrumentClassifier()


# --- Allowed Category Tests ---


class TestBroadMarketETF:
    """Tests for broad market ETF classification."""

    def test_known_us_etf_spy(self, classifier):
        instrument = InstrumentInfo(ticker="SPY")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF

    def test_known_uk_etf_vwrl(self, classifier):
        instrument = InstrumentInfo(ticker="VWRL.L")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF

    def test_known_us_etf_voo(self, classifier):
        instrument = InstrumentInfo(ticker="VOO")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF

    def test_etf_by_name_msci_world(self, classifier):
        instrument = InstrumentInfo(
            ticker="XYZZ",
            name="iShares MSCI World Index ETF",
            instrument_type="ETF",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF

    def test_etf_sp500_name(self, classifier):
        instrument = InstrumentInfo(
            ticker="CSPX.L",
            name="iShares Core S&P 500 UCITS ETF",
            instrument_type="ETF",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF

    def test_etf_ftse_100(self, classifier):
        instrument = InstrumentInfo(
            ticker="ISF.L",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.BROAD_MARKET_ETF


class TestLargeCapUS:
    """Tests for large-cap US stock classification (Requirement 7.3)."""

    def test_us_large_cap_at_threshold(self, classifier):
        instrument = InstrumentInfo(
            ticker="AAPL",
            market_cap=US_LARGE_CAP_THRESHOLD_USD,
            market_cap_currency="USD",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.LARGE_CAP_US

    def test_us_large_cap_above_threshold(self, classifier):
        instrument = InstrumentInfo(
            ticker="MSFT",
            market_cap=3_000_000_000_000,  # $3T
            market_cap_currency="USD",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.LARGE_CAP_US

    def test_us_below_threshold_not_large_cap(self, classifier):
        instrument = InstrumentInfo(
            ticker="SMALL",
            market_cap=9_999_999_999,  # Just below $10B
            market_cap_currency="USD",
        )
        result = classifier.classify(instrument)
        # Should not be classified as large-cap US
        assert result.category != SecurityCategory.LARGE_CAP_US


class TestLargeCapUK:
    """Tests for large-cap UK stock classification (Requirement 7.3)."""

    def test_uk_large_cap_at_threshold(self, classifier):
        instrument = InstrumentInfo(
            ticker="HSBA.L",
            market_cap=UK_LARGE_CAP_THRESHOLD_GBP,
            market_cap_currency="GBP",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.LARGE_CAP_UK

    def test_uk_large_cap_above_threshold(self, classifier):
        instrument = InstrumentInfo(
            ticker="SHEL.L",
            market_cap=150_000_000_000,  # £150B
            market_cap_currency="GBP",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.LARGE_CAP_UK

    def test_uk_below_threshold_not_large_cap(self, classifier):
        instrument = InstrumentInfo(
            ticker="SMALL.L",
            market_cap=9_999_999_999,  # Just below £10B
            market_cap_currency="GBP",
        )
        result = classifier.classify(instrument)
        assert result.category != SecurityCategory.LARGE_CAP_UK


class TestHighQualityGrowth:
    """Tests for high-quality growth stock classification.

    Note: Large-cap classification takes priority over high-quality growth.
    A large-cap stock with growth attributes is classified as large-cap.
    High-quality growth classification applies when market cap data is absent
    but growth metrics are present, or when no other category matches first.
    """

    def test_high_quality_growth_stock_with_large_cap_is_large_cap(self, classifier):
        """A stock meeting large-cap threshold is classified as large-cap first."""
        instrument = InstrumentInfo(
            ticker="NVDA",
            market_cap=1_500_000_000_000,
            market_cap_currency="USD",
            revenue_growth_3y=0.50,
            return_on_equity=0.40,
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        # Large-cap classification takes priority
        assert result.category == SecurityCategory.LARGE_CAP_US

    def test_high_quality_growth_without_market_cap(self, classifier):
        """Growth stock without market cap data uses growth classification."""
        instrument = InstrumentInfo(
            ticker="GROW",
            revenue_growth_3y=0.30,
            return_on_equity=0.25,
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.HIGH_QUALITY_GROWTH

    def test_growth_requires_both_metrics(self, classifier):
        """Growth classification requires revenue growth AND ROE."""
        instrument = InstrumentInfo(
            ticker="GROW",
            market_cap=50_000_000_000,
            market_cap_currency="USD",
            revenue_growth_3y=0.30,
            return_on_equity=None,  # Missing ROE
        )
        result = classifier.classify(instrument)
        # Should not be classified as high-quality growth without both metrics
        assert result.category != SecurityCategory.HIGH_QUALITY_GROWTH


class TestDividendStock:
    """Tests for dividend stock classification.

    Note: Large-cap classification takes priority over dividend.
    A large-cap stock with dividends is classified as large-cap.
    Dividend classification applies when no higher priority matches.
    """

    def test_dividend_stock_with_large_cap_is_large_cap(self, classifier):
        """A stock meeting large-cap threshold is classified as large-cap first."""
        instrument = InstrumentInfo(
            ticker="JNJ",
            market_cap=400_000_000_000,
            market_cap_currency="USD",
            dividend_yield=0.03,
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        # Large-cap classification takes priority
        assert result.category == SecurityCategory.LARGE_CAP_US

    def test_dividend_stock_without_market_cap(self, classifier):
        """Dividend stock without market cap data uses dividend classification."""
        instrument = InstrumentInfo(
            ticker="DIVY",
            dividend_yield=0.04,  # 4%
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.DIVIDEND

    def test_uk_large_cap_with_dividend_is_large_cap(self, classifier):
        """UK large-cap with dividend is classified as large-cap UK first."""
        instrument = InstrumentInfo(
            ticker="BP.L",
            market_cap=80_000_000_000,
            market_cap_currency="GBP",
            dividend_yield=0.045,
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.LARGE_CAP_UK

    def test_low_dividend_not_classified(self, classifier):
        """Dividend yield below 2% doesn't qualify as dividend stock."""
        instrument = InstrumentInfo(
            ticker="LOW",
            dividend_yield=0.005,  # 0.5%
        )
        result = classifier.classify(instrument)
        assert result.category != SecurityCategory.DIVIDEND


class TestCash:
    """Tests for cash classification."""

    def test_cash_ticker(self, classifier):
        instrument = InstrumentInfo(ticker="CASH")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.CASH

    def test_gbp_ticker(self, classifier):
        instrument = InstrumentInfo(ticker="GBP")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.CASH

    def test_cash_instrument_type(self, classifier):
        instrument = InstrumentInfo(ticker="MMKT", instrument_type="cash")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.CASH

    def test_money_market_fund(self, classifier):
        instrument = InstrumentInfo(
            ticker="MMKT",
            name="Vanguard Money Market Fund",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category == SecurityCategory.CASH


# --- Prohibited Category Tests ---


class TestProhibitedInstrumentTypes:
    """Tests for prohibited instrument type detection (Requirement 7.2)."""

    def test_cfd_instrument(self, classifier):
        instrument = InstrumentInfo(
            ticker="AAPL_CFD", instrument_type="CFD"
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.CFD

    def test_options_instrument(self, classifier):
        instrument = InstrumentInfo(
            ticker="AAPL230120C", instrument_type="Option"
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.OPTIONS

    def test_futures_instrument(self, classifier):
        instrument = InstrumentInfo(
            ticker="ES_F", instrument_type="Future"
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.FUTURES

    def test_crypto_instrument(self, classifier):
        instrument = InstrumentInfo(
            ticker="BTC", instrument_type="Crypto"
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.CRYPTOCURRENCY

    def test_margin_instrument(self, classifier):
        instrument = InstrumentInfo(
            ticker="AAPL_M", instrument_type="Margin"
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.MARGIN


class TestProhibitedUnderlying:
    """Tests for prohibited underlying detection (Requirement 7.4)."""

    def test_leveraged_flag(self, classifier):
        instrument = InstrumentInfo(
            ticker="TQQQ",
            name="ProShares UltraPro QQQ",
            instrument_type="ETF",
            is_leveraged=True,
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.LEVERAGED_ETF

    def test_leveraged_keyword_in_name(self, classifier):
        instrument = InstrumentInfo(
            ticker="TQQQ",
            name="ProShares UltraPro QQQ 3x Leveraged ETF",
            instrument_type="ETF",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        # Should detect as leveraged or leveraged_etf
        assert result.prohibited_type in (
            ProhibitedType.LEVERAGED_ETF,
            ProhibitedType.LEVERAGE,
        )

    def test_crypto_in_underlying_assets(self, classifier):
        instrument = InstrumentInfo(
            ticker="BITO",
            name="ProShares Bitcoin Strategy ETF",
            instrument_type="ETF",
            underlying_assets=["Bitcoin Futures"],
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.CRYPTOCURRENCY

    def test_crypto_keyword_in_name(self, classifier):
        instrument = InstrumentInfo(
            ticker="BLOK",
            name="Amplify Transformational Data Sharing Blockchain ETF",
            instrument_type="ETF",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.CRYPTOCURRENCY

    def test_leveraged_etf_underlying(self, classifier):
        instrument = InstrumentInfo(
            ticker="SSO",
            name="ProShares Ultra S&P 500",
            instrument_type="ETF",
            underlying_assets=["2x Daily S&P 500"],
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type in (
            ProhibitedType.LEVERAGED_ETF,
            ProhibitedType.LEVERAGE,
        )


class TestPennyStocks:
    """Tests for penny stock detection."""

    def test_us_penny_stock(self, classifier):
        instrument = InstrumentInfo(
            ticker="PENNY",
            market_cap=100_000_000,  # $100M - well below any threshold
            market_cap_currency="USD",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.PENNY_STOCK

    def test_uk_penny_stock(self, classifier):
        instrument = InstrumentInfo(
            ticker="PENNY.L",
            market_cap=50_000_000,  # £50M - well below threshold
            market_cap_currency="GBP",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type == ProhibitedType.PENNY_STOCK


# --- Unclassifiable Securities Tests ---


class TestUnclassifiable:
    """Tests for unclassifiable securities (Requirement 7.5)."""

    def test_unknown_ticker_no_data(self, classifier):
        instrument = InstrumentInfo(ticker="UNKNOWN")
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert "cannot be classified" in result.reason

    def test_no_market_cap_non_etf(self, classifier):
        instrument = InstrumentInfo(
            ticker="MYSTERY",
            instrument_type="Stock",
        )
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert "cannot be classified" in result.reason

    def test_unclassifiable_includes_ticker(self, classifier):
        instrument = InstrumentInfo(ticker="OBSCURE")
        result = classifier.classify(instrument)
        assert "OBSCURE" in result.reason

    def test_unclassifiable_mentions_permitted_types(self, classifier):
        instrument = InstrumentInfo(ticker="NOPE")
        result = classifier.classify(instrument)
        assert "permitted" in result.reason.lower() or "allowed" in result.reason.lower()


# --- Result Structure Tests ---


class TestClassificationResultStructure:
    """Tests for ClassificationResult structure and consistency."""

    def test_allowed_result_has_category(self, classifier):
        instrument = InstrumentInfo(ticker="SPY")
        result = classifier.classify(instrument)
        assert result.is_allowed is True
        assert result.category is not None
        assert result.prohibited_type is None

    def test_prohibited_result_has_prohibited_type(self, classifier):
        instrument = InstrumentInfo(ticker="BTC", instrument_type="Crypto")
        result = classifier.classify(instrument)
        assert result.is_allowed is False
        assert result.prohibited_type is not None

    def test_result_always_has_ticker(self, classifier):
        instrument = InstrumentInfo(ticker="TEST")
        result = classifier.classify(instrument)
        assert result.ticker == "TEST"

    def test_result_always_has_reason(self, classifier):
        instrument = InstrumentInfo(ticker="SPY")
        result = classifier.classify(instrument)
        assert len(result.reason) > 0

    def test_prohibited_result_always_has_reason(self, classifier):
        instrument = InstrumentInfo(ticker="BTC", instrument_type="Crypto")
        result = classifier.classify(instrument)
        assert len(result.reason) > 0
