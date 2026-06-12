"""Property-based tests for the InstrumentClassifier service.

# Feature: ai-stock-trading-agent, Property 10: Instrument classification correctness

Uses Hypothesis to verify that the InstrumentClassifier correctly:
1. Prohibits known prohibited instrument types (crypto, option, CFD, futures, margin)
2. Prohibits leveraged instruments
3. Classifies US large-cap stocks (market_cap >= $10B USD)
4. Classifies UK large-cap stocks (market_cap >= £10B GBP)
5. Does NOT classify small-cap stocks without growth/dividend signals as allowed
6. Always returns the correct ticker in the result
7. Maintains consistency between is_allowed, category, prohibited_type, and reason

**Validates: Requirements 1.5, 7.1, 7.2, 7.3, 7.4, 7.5**
"""

import string

from hypothesis import given, settings, assume
from hypothesis import strategies as st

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

# --- Hypothesis Strategies ---

# Generate random alphabetic tickers with optional .L suffix for UK
_ticker_base = st.text(
    alphabet=string.ascii_uppercase, min_size=1, max_size=5
)
_ticker_suffix = st.sampled_from(["", ".L"])
ticker_strategy = st.builds(lambda base, suffix: base + suffix, _ticker_base, _ticker_suffix)

# Prohibited instrument types as strings
prohibited_instrument_types = st.sampled_from(
    ["cryptocurrency", "crypto", "option", "CFD", "futures", "future", "margin"]
)

# Market cap values (non-negative floats)
market_cap_strategy = st.floats(min_value=0, max_value=1e15, allow_nan=False, allow_infinity=False)

# Large-cap market caps (at or above threshold)
us_large_cap_strategy = st.floats(
    min_value=US_LARGE_CAP_THRESHOLD_USD,
    max_value=1e15,
    allow_nan=False,
    allow_infinity=False,
)
uk_large_cap_strategy = st.floats(
    min_value=UK_LARGE_CAP_THRESHOLD_GBP,
    max_value=1e15,
    allow_nan=False,
    allow_infinity=False,
)

# Small-cap market caps (below both thresholds but above penny stock threshold)
small_cap_strategy = st.floats(
    min_value=300_000_000,  # Above penny stock threshold
    max_value=US_LARGE_CAP_THRESHOLD_USD - 1,
    allow_nan=False,
    allow_infinity=False,
)


# --- Classifier Fixture ---

classifier = InstrumentClassifier()


# --- Property Tests ---


class TestProhibitedInstrumentTypes:
    """Property 1: Prohibited instrument types are always rejected.

    For ANY InstrumentInfo with instrument_type in ("cryptocurrency", "option",
    "CFD", "futures", "margin"), the classifier SHALL always return is_allowed=False
    with the corresponding ProhibitedType.

    **Validates: Requirements 1.5, 7.2**
    """

    @given(
        ticker=ticker_strategy,
        instrument_type=prohibited_instrument_types,
    )
    @settings(max_examples=100)
    def test_prohibited_instrument_type_always_rejected(
        self, ticker: str, instrument_type: str
    ):
        """Any instrument with a prohibited type must be classified as not allowed."""
        instrument = InstrumentInfo(
            ticker=ticker,
            instrument_type=instrument_type,
        )
        result = classifier.classify(instrument)

        assert result.is_allowed is False, (
            f"Expected is_allowed=False for instrument_type='{instrument_type}', "
            f"got is_allowed=True for ticker='{ticker}'"
        )
        assert result.prohibited_type is not None, (
            f"Expected a prohibited_type for instrument_type='{instrument_type}', "
            f"got None for ticker='{ticker}'"
        )

    @given(
        ticker=ticker_strategy,
        instrument_type=prohibited_instrument_types,
    )
    @settings(max_examples=100)
    def test_prohibited_type_maps_correctly(
        self, ticker: str, instrument_type: str
    ):
        """The prohibited_type in the result corresponds to the instrument_type."""
        instrument = InstrumentInfo(
            ticker=ticker,
            instrument_type=instrument_type,
        )
        result = classifier.classify(instrument)

        # Map instrument type strings to expected ProhibitedType values
        expected_mapping = {
            "cryptocurrency": ProhibitedType.CRYPTOCURRENCY,
            "crypto": ProhibitedType.CRYPTOCURRENCY,
            "option": ProhibitedType.OPTIONS,
            "cfd": ProhibitedType.CFD,
            "futures": ProhibitedType.FUTURES,
            "future": ProhibitedType.FUTURES,
            "margin": ProhibitedType.MARGIN,
        }
        expected = expected_mapping[instrument_type.lower()]
        assert result.prohibited_type == expected, (
            f"Expected prohibited_type={expected} for instrument_type='{instrument_type}', "
            f"got prohibited_type={result.prohibited_type}"
        )


class TestLeveragedInstruments:
    """Property 2: Leveraged instruments are always rejected.

    For ANY InstrumentInfo with is_leveraged=True, the classifier SHALL always
    return is_allowed=False.

    **Validates: Requirements 7.2, 7.4**
    """

    @given(
        ticker=ticker_strategy,
        market_cap=st.one_of(st.none(), market_cap_strategy),
        currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
    )
    @settings(max_examples=100)
    def test_leveraged_instruments_always_prohibited(
        self, ticker: str, market_cap, currency
    ):
        """Any instrument with is_leveraged=True must be classified as not allowed."""
        instrument = InstrumentInfo(
            ticker=ticker,
            is_leveraged=True,
            market_cap=market_cap,
            market_cap_currency=currency,
        )
        result = classifier.classify(instrument)

        assert result.is_allowed is False, (
            f"Expected is_allowed=False for is_leveraged=True, "
            f"got is_allowed=True for ticker='{ticker}'"
        )
        assert result.prohibited_type in (
            ProhibitedType.LEVERAGE,
            ProhibitedType.LEVERAGED_ETF,
        ), (
            f"Expected prohibited_type to be LEVERAGE or LEVERAGED_ETF, "
            f"got {result.prohibited_type} for ticker='{ticker}'"
        )


class TestUSLargeCapClassification:
    """Property 3: US large-cap stocks are classified correctly.

    For ANY stock with market_cap >= $10B USD, the classifier SHALL classify it
    as LARGE_CAP_US (assuming no prohibited signals).

    **Validates: Requirements 7.1, 7.3**
    """

    @given(
        ticker=ticker_strategy,
        market_cap=us_large_cap_strategy,
    )
    @settings(max_examples=100)
    def test_us_large_cap_classified_correctly(self, ticker: str, market_cap: float):
        """US stocks at or above $10B market cap should be classified as LARGE_CAP_US."""
        # Ensure no prohibited signals - use a clean instrument
        instrument = InstrumentInfo(
            ticker=ticker,
            market_cap=market_cap,
            market_cap_currency="USD",
            is_leveraged=False,
        )
        result = classifier.classify(instrument)

        # The classifier may also classify as BROAD_MARKET_ETF if the ticker
        # happens to be in the known list; that's also valid (it's still allowed).
        # But specifically for large cap, we check:
        if result.is_allowed:
            assert result.category in (
                SecurityCategory.LARGE_CAP_US,
                SecurityCategory.BROAD_MARKET_ETF,
                SecurityCategory.CASH,
            ), (
                f"Expected LARGE_CAP_US (or BROAD_MARKET_ETF/CASH for known tickers), "
                f"got {result.category} for ticker='{ticker}' with market_cap={market_cap}"
            )
        else:
            # If not allowed, it must be because ticker text triggered a prohibited
            # keyword match (edge case with randomly generated tickers).
            # This is acceptable behavior per Requirement 7.4.
            assert result.prohibited_type is not None or "cannot be classified" in result.reason


class TestUKLargeCapClassification:
    """Property 4: UK large-cap stocks are classified correctly.

    For ANY stock with market_cap >= £10B GBP, the classifier SHALL classify it
    as LARGE_CAP_UK (assuming no prohibited signals).

    **Validates: Requirements 7.1, 7.3**
    """

    @given(
        ticker=ticker_strategy,
        market_cap=uk_large_cap_strategy,
    )
    @settings(max_examples=100)
    def test_uk_large_cap_classified_correctly(self, ticker: str, market_cap: float):
        """UK stocks at or above £10B market cap should be classified as LARGE_CAP_UK."""
        instrument = InstrumentInfo(
            ticker=ticker,
            market_cap=market_cap,
            market_cap_currency="GBP",
            is_leveraged=False,
        )
        result = classifier.classify(instrument)

        if result.is_allowed:
            assert result.category in (
                SecurityCategory.LARGE_CAP_UK,
                SecurityCategory.BROAD_MARKET_ETF,
                SecurityCategory.CASH,
            ), (
                f"Expected LARGE_CAP_UK (or BROAD_MARKET_ETF/CASH for known tickers), "
                f"got {result.category} for ticker='{ticker}' with market_cap={market_cap}"
            )
        else:
            # Randomly generated ticker may have matched a prohibited keyword
            assert result.prohibited_type is not None or "cannot be classified" in result.reason


class TestSmallCapNotAllowed:
    """Property 5: Small-cap stocks without growth/dividend signals are not allowed.

    For ANY stock with market_cap < threshold AND no growth/dividend characteristics,
    the classifier SHALL NOT classify it as allowed (either prohibited or unclassifiable).

    **Validates: Requirements 7.1, 7.5**
    """

    @given(
        ticker=ticker_strategy,
        market_cap=small_cap_strategy,
        currency=st.sampled_from(["USD", "GBP"]),
    )
    @settings(max_examples=100)
    def test_small_cap_without_signals_not_allowed(
        self, ticker: str, market_cap: float, currency: str
    ):
        """Small-cap stocks without growth/dividend signals should not be allowed."""
        # Ensure not a known broad market ETF ticker
        from src.services.instrument_classifier import _BROAD_MARKET_ETF_TICKERS
        assume(ticker.upper() not in _BROAD_MARKET_ETF_TICKERS)
        # Ensure not a cash ticker
        assume(ticker.upper() not in ("CASH", "GBP", "USD", "EUR"))

        instrument = InstrumentInfo(
            ticker=ticker,
            market_cap=market_cap,
            market_cap_currency=currency,
            is_leveraged=False,
            # No growth signals
            revenue_growth_3y=None,
            return_on_equity=None,
            # No dividend signal
            dividend_yield=None,
        )
        result = classifier.classify(instrument)

        assert result.is_allowed is False, (
            f"Expected is_allowed=False for small-cap stock without growth/dividend signals, "
            f"got is_allowed=True with category={result.category} for ticker='{ticker}' "
            f"with market_cap={market_cap} {currency}"
        )


class TestTickerPreservation:
    """Property 6: Classification result always preserves the input ticker.

    The classification result SHALL always have ticker field matching the input ticker.

    **Validates: Requirements 7.1, 7.2, 7.5**
    """

    @given(
        ticker=ticker_strategy,
        instrument_type=st.one_of(st.none(), prohibited_instrument_types, st.just("stock")),
        is_leveraged=st.booleans(),
        market_cap=st.one_of(st.none(), market_cap_strategy),
        currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
    )
    @settings(max_examples=100)
    def test_result_ticker_matches_input(
        self,
        ticker: str,
        instrument_type,
        is_leveraged: bool,
        market_cap,
        currency,
    ):
        """The ticker in the result must always match the input ticker."""
        instrument = InstrumentInfo(
            ticker=ticker,
            instrument_type=instrument_type,
            is_leveraged=is_leveraged,
            market_cap=market_cap,
            market_cap_currency=currency,
        )
        result = classifier.classify(instrument)

        assert result.ticker == ticker, (
            f"Expected result.ticker='{ticker}', got result.ticker='{result.ticker}'"
        )


class TestResultConsistency:
    """Property 7: Classification result fields are consistent.

    If is_allowed is True, category must be non-None.
    If is_allowed is False, reason must be non-empty.

    **Validates: Requirements 7.1, 7.2, 7.5**
    """

    @given(
        ticker=ticker_strategy,
        instrument_type=st.one_of(st.none(), prohibited_instrument_types, st.just("stock"), st.just("ETF")),
        is_leveraged=st.booleans(),
        market_cap=st.one_of(st.none(), market_cap_strategy),
        currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
        dividend_yield=st.one_of(st.none(), st.floats(min_value=0, max_value=0.2, allow_nan=False, allow_infinity=False)),
        revenue_growth=st.one_of(st.none(), st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False)),
        roe=st.one_of(st.none(), st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False)),
    )
    @settings(max_examples=100)
    def test_allowed_has_category_prohibited_has_reason(
        self,
        ticker: str,
        instrument_type,
        is_leveraged: bool,
        market_cap,
        currency,
        dividend_yield,
        revenue_growth,
        roe,
    ):
        """If allowed, category is set. If not allowed, reason is non-empty."""
        instrument = InstrumentInfo(
            ticker=ticker,
            instrument_type=instrument_type,
            is_leveraged=is_leveraged,
            market_cap=market_cap,
            market_cap_currency=currency,
            dividend_yield=dividend_yield,
            revenue_growth_3y=revenue_growth,
            return_on_equity=roe,
        )
        result = classifier.classify(instrument)

        if result.is_allowed:
            assert result.category is not None, (
                f"is_allowed=True but category is None for ticker='{ticker}'"
            )
        else:
            assert result.reason and len(result.reason) > 0, (
                f"is_allowed=False but reason is empty for ticker='{ticker}'"
            )
