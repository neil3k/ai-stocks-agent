"""Property-based tests for graceful degradation on Bedrock failure.

# Feature: scanner-ai-rationale, Property 3: Graceful Degradation on Bedrock Failure

**Validates: Requirements 2.1, 2.2**

Property 3: Graceful Degradation on Bedrock Failure
- For ANY Bedrock error (timeout, throttle, service error, client error,
  connection error), the `generate_rationale` method SHALL return None without
  raising an exception, and the calling code SHALL proceed to add the ticker
  to the watchlist with ai_rationale=None.
"""

from unittest.mock import MagicMock

from botocore.exceptions import (
    ClientError,
    ConnectTimeoutError,
    ConnectionClosedError,
    ReadTimeoutError,
)
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from services.rationale_generator import (
    RationaleGenerator,
    ScreeningContext,
)


# --- Error types that Bedrock can raise ---

def _make_client_error(code: str = "ThrottlingException") -> ClientError:
    """Create a botocore ClientError with a given error code."""
    return ClientError(
        error_response={"Error": {"Code": code, "Message": "Mocked error"}},
        operation_name="InvokeModel",
    )


# All error types that the Bedrock client could surface
BEDROCK_ERROR_TYPES = [
    _make_client_error("ThrottlingException"),
    _make_client_error("ServiceUnavailableException"),
    _make_client_error("ModelTimeoutException"),
    _make_client_error("ValidationException"),
    _make_client_error("AccessDeniedException"),
    ReadTimeoutError(endpoint_url="https://bedrock.us-east-1.amazonaws.com"),
    ConnectTimeoutError(endpoint_url="https://bedrock.us-east-1.amazonaws.com"),
    ConnectionClosedError(endpoint_url="https://bedrock.us-east-1.amazonaws.com"),
    Exception("Generic unexpected error"),
    RuntimeError("Unexpected runtime failure"),
    OSError("Network unreachable"),
    TimeoutError("Operation timed out"),
]


# --- Hypothesis Strategies ---

bedrock_error_st = st.sampled_from(BEDROCK_ERROR_TYPES)

# Generate valid ScreeningContext instances
screening_context_st = st.builds(
    ScreeningContext,
    ticker=st.from_regex(r"[A-Z]{1,5}", fullmatch=True),
    criteria_met=st.lists(
        st.sampled_from(["market_cap", "volume", "price_movement", "sector"]),
        min_size=1,
        max_size=4,
    ),
    market_cap=st.one_of(st.none(), st.floats(min_value=1e6, max_value=1e13)),
    market_cap_currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
    avg_daily_volume=st.one_of(st.none(), st.floats(min_value=1e3, max_value=1e9)),
    price_change_pct=st.one_of(st.none(), st.floats(min_value=-99.0, max_value=500.0)),
    price_period_days=st.one_of(st.none(), st.integers(min_value=1, max_value=90)),
    sector=st.one_of(st.none(), st.sampled_from(["Technology", "Healthcare", "Energy"])),
)


# --- Helpers ---

class FailingBedrockClient:
    """A mock BedrockClient that raises a specified error on invoke()."""

    def __init__(self, error: Exception):
        self._error = error

    def invoke(self, prompt: str):
        raise self._error


# --- Property Tests ---


class TestGracefulDegradationProperties:
    """Property 3: Graceful Degradation on Bedrock Failure.

    **Validates: Requirements 2.1, 2.2**
    """

    @given(error=bedrock_error_st, context=screening_context_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_generate_rationale_returns_none_on_any_bedrock_error(
        self, error: Exception, context: ScreeningContext
    ):
        """For ANY Bedrock error type and ANY valid ScreeningContext,
        generate_rationale SHALL return None without raising an exception.

        **Validates: Requirements 2.1, 2.2**
        """
        client = FailingBedrockClient(error)
        generator = RationaleGenerator(bedrock_client=client)

        # Must not raise — should return None gracefully
        result = generator.generate_rationale(context)

        assert result is None, (
            f"Expected None when Bedrock raises {type(error).__name__}, "
            f"but got {result!r}"
        )

    @given(error=bedrock_error_st, context=screening_context_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_no_exception_propagates_to_caller(
        self, error: Exception, context: ScreeningContext
    ):
        """For ANY Bedrock error type and ANY valid ScreeningContext,
        generate_rationale SHALL NOT propagate any exception to the caller.

        This ensures the calling code (MarketScanner) can proceed to add
        the ticker to the watchlist with ai_rationale=None.

        **Validates: Requirements 2.1, 2.2**
        """
        client = FailingBedrockClient(error)
        generator = RationaleGenerator(bedrock_client=client)

        # Explicitly verify no exception escapes
        try:
            result = generator.generate_rationale(context)
        except Exception as e:
            raise AssertionError(
                f"generate_rationale raised {type(e).__name__}({e}) "
                f"when Bedrock raised {type(error).__name__}({error}). "
                f"It should return None without raising."
            ) from e

        assert result is None

    @given(context=screening_context_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_none_returned_when_bedrock_returns_none(
        self, context: ScreeningContext
    ):
        """For ANY ScreeningContext, when BedrockClient.invoke() returns None
        (e.g., empty response body), generate_rationale SHALL return None.

        **Validates: Requirements 2.1, 2.2**
        """
        client = MagicMock()
        client.invoke.return_value = None

        generator = RationaleGenerator(bedrock_client=client)
        result = generator.generate_rationale(context)

        assert result is None, (
            f"Expected None when Bedrock returns None, but got {result!r}"
        )
