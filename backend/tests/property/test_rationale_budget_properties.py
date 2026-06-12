"""Property-based tests for budget-exceeded skips rationale.

# Feature: scanner-ai-rationale, Property 7: Budget-Exceeded Skips Rationale

**Validates: Requirements 6.3**

Property 7: Budget-Exceeded Skips Rationale
- For ANY scan cycle where elapsed time exceeds
  `scan_budget_seconds - BEDROCK_TIMEOUT_SECONDS - 1`, the `generate_rationale`
  method SHALL NOT be called for remaining tickers, and their `ai_rationale`
  SHALL be stored as None.
"""

from unittest.mock import MagicMock, patch

from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from models.scanner import ScreeningResult
from services.market_scanner import MarketScanner
from services.rationale_generator import BEDROCK_TIMEOUT_SECONDS


# --- Hypothesis Strategies ---

# Budget values (seconds) - realistic scan budgets
scan_budget_st = st.integers(min_value=10, max_value=600)

# Number of passing tickers (at least 1 to check skipping)
passing_tickers_st = st.lists(
    st.from_regex(r"[A-Z]{1,5}", fullmatch=True),
    min_size=1,
    max_size=10,
    unique=True,
)


# --- Helpers ---


def _build_scanner_with_mocks(
    scan_budget_seconds: int,
    passing_tickers: list[str],
    elapsed_time: float,
):
    """Build a MarketScanner with all dependencies mocked.

    The time.time() mock is configured so that:
    - First call returns 0.0 (scan_start)
    - All subsequent calls return `elapsed_time` (simulating time has passed)

    This makes budget_remaining = scan_budget_seconds - elapsed_time
    for every ticker in the loop.
    """
    universe_builder = MagicMock()
    screening_filter = MagicMock()
    watchlist_manager = MagicMock()
    config_loader = MagicMock()
    history_service = MagicMock()
    rationale_generator = MagicMock()

    # Configure config loader
    config = MagicMock()
    config.max_requests_per_cycle = 300
    config.price_period_days = 10
    config_loader.load.return_value = config
    config_loader.load_cursor.return_value = 0
    config_loader.load_blocked_tickers.return_value = set()

    # Configure universe builder to return the passing tickers
    universe_builder.build_universe.return_value = passing_tickers

    # Configure screening filter to pass all tickers through
    screening_filter.screen.return_value = ScreeningResult(
        passing_tickers=passing_tickers,
        screened_count=len(passing_tickers),
        excluded_count=0,
        new_cursor=len(passing_tickers),
        completed=True,
    )
    screening_filter.get_criteria_met.return_value = ["market_cap", "volume"]
    screening_filter.get_screening_data.return_value = {
        "market_cap": 50_000_000_000.0,
        "market_cap_currency": "USD",
        "avg_daily_volume": 1_000_000.0,
    }
    screening_filter.get_conviction_score.return_value = 75

    # Configure watchlist manager
    watchlist_manager.get_watchlist.return_value = []
    watchlist_manager.evaluate_removals.return_value = []
    watchlist_manager.get_score_history.return_value = {}

    # Configure rationale generator to return a valid rationale
    rationale_generator.generate_rationale.return_value = (
        "This ticker was flagged for strong fundamentals. "
        "It meets all screening criteria."
    )

    scanner = MarketScanner(
        universe_builder=universe_builder,
        screening_filter=screening_filter,
        watchlist_manager=watchlist_manager,
        config_loader=config_loader,
        history_service=history_service,
        rationale_generator=rationale_generator,
        scan_budget_seconds=scan_budget_seconds,
    )

    return scanner, rationale_generator, history_service


# --- Property Tests ---


class TestBudgetExceededSkipsRationaleProperties:
    """Property 7: Budget-Exceeded Skips Rationale.

    **Validates: Requirements 6.3**
    """

    @given(
        scan_budget=scan_budget_st,
        passing_tickers=passing_tickers_st,
        extra_elapsed=st.floats(min_value=0.0, max_value=100.0),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_rationale_skipped_when_budget_exceeded(
        self,
        scan_budget: int,
        passing_tickers: list[str],
        extra_elapsed: float,
    ):
        """When elapsed time exceeds scan_budget - BEDROCK_TIMEOUT_SECONDS - 1,
        generate_rationale SHALL NOT be called for ANY ticker and all
        ai_rationale values SHALL be None.

        **Validates: Requirements 6.3**
        """
        # elapsed_time must exceed threshold so budget_remaining <= threshold
        threshold = scan_budget - BEDROCK_TIMEOUT_SECONDS - 1
        # Ensure elapsed exceeds threshold (budget_remaining <= BEDROCK_TIMEOUT_SECONDS + 1)
        elapsed_time = threshold + extra_elapsed
        assume(elapsed_time >= threshold)
        assume(elapsed_time >= 0)

        scanner, rationale_generator, history_service = _build_scanner_with_mocks(
            scan_budget_seconds=scan_budget,
            passing_tickers=passing_tickers,
            elapsed_time=elapsed_time,
        )

        # Mock time.time() so scan_start=0, then all subsequent calls
        # return elapsed_time (simulating time has passed beyond budget)
        time_values = [0.0] + [elapsed_time] * (len(passing_tickers) + 10)
        with patch("services.market_scanner.time.time", side_effect=time_values):
            scanner.run_scan("test-user")

        # generate_rationale should NOT have been called for any ticker
        rationale_generator.generate_rationale.assert_not_called()

        # All record_addition calls should have ai_rationale=None
        for call in history_service.record_addition.call_args_list:
            _, kwargs = call
            assert kwargs.get("ai_rationale") is None, (
                f"Expected ai_rationale=None when budget exceeded, "
                f"but got {kwargs.get('ai_rationale')!r} for ticker "
                f"{kwargs.get('ticker')!r}"
            )

    @given(
        scan_budget=scan_budget_st,
        passing_tickers=passing_tickers_st,
        under_threshold_elapsed=st.floats(min_value=0.0, max_value=1.0),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_rationale_generated_when_budget_allows(
        self,
        scan_budget: int,
        passing_tickers: list[str],
        under_threshold_elapsed: float,
    ):
        """When elapsed time is well within budget (budget_remaining >
        BEDROCK_TIMEOUT_SECONDS + 1), generate_rationale SHALL be called
        for each passing ticker.

        This is the complementary property: if budget allows, rationale IS
        generated.

        **Validates: Requirements 6.3**
        """
        # Ensure budget_remaining is comfortably above the threshold
        # budget_remaining = scan_budget - elapsed
        # We want budget_remaining > BEDROCK_TIMEOUT_SECONDS + 1
        # So elapsed < scan_budget - BEDROCK_TIMEOUT_SECONDS - 1
        threshold = scan_budget - BEDROCK_TIMEOUT_SECONDS - 1
        assume(threshold > 2)  # Ensure meaningful threshold
        elapsed_time = under_threshold_elapsed  # Very small elapsed time

        scanner, rationale_generator, history_service = _build_scanner_with_mocks(
            scan_budget_seconds=scan_budget,
            passing_tickers=passing_tickers,
            elapsed_time=elapsed_time,
        )

        # Mock time.time() so scan_start=0, then all subsequent calls
        # return elapsed_time (well within budget)
        time_values = [0.0] + [elapsed_time] * (len(passing_tickers) + 10)
        with patch("services.market_scanner.time.time", side_effect=time_values):
            scanner.run_scan("test-user")

        # generate_rationale SHOULD have been called for every ticker
        assert rationale_generator.generate_rationale.call_count == len(
            passing_tickers
        ), (
            f"Expected generate_rationale called {len(passing_tickers)} times "
            f"when budget allows, but was called "
            f"{rationale_generator.generate_rationale.call_count} times"
        )

    @given(
        scan_budget=st.integers(min_value=20, max_value=600),
        passing_tickers=st.lists(
            st.from_regex(r"[A-Z]{1,5}", fullmatch=True),
            min_size=2,
            max_size=10,
            unique=True,
        ),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_partial_budget_exhaustion_skips_remaining(
        self,
        scan_budget: int,
        passing_tickers: list[str],
    ):
        """When budget is exhausted partway through the ticker list,
        generate_rationale SHALL be called for tickers processed before
        exhaustion and SHALL NOT be called for remaining tickers.

        **Validates: Requirements 6.3**
        """
        assume(len(passing_tickers) >= 2)

        threshold = scan_budget - BEDROCK_TIMEOUT_SECONDS - 1
        assume(threshold > 2)  # Need a meaningful threshold

        # First ticker gets processed within budget, remaining exceed budget
        # time values: scan_start=0, first ticker check=1.0 (within budget),
        # remaining tickers check=threshold+1 (over budget)
        within_budget_time = 1.0  # Well within budget
        over_budget_time = float(threshold) + 1.0  # Exceeds budget

        # First call is scan_start (0.0)
        # Second call is elapsed check for first ticker (within budget)
        # Remaining calls are elapsed checks for subsequent tickers (over budget)
        time_values = [0.0, within_budget_time] + [over_budget_time] * (
            len(passing_tickers) + 10
        )

        scanner, rationale_generator, history_service = _build_scanner_with_mocks(
            scan_budget_seconds=scan_budget,
            passing_tickers=passing_tickers,
            elapsed_time=over_budget_time,  # Only used for mock setup
        )

        with patch("services.market_scanner.time.time", side_effect=time_values):
            scanner.run_scan("test-user")

        # Only the first ticker should have had rationale generated
        assert rationale_generator.generate_rationale.call_count == 1, (
            f"Expected generate_rationale called 1 time (first ticker only), "
            f"but was called {rationale_generator.generate_rationale.call_count} times"
        )

        # Verify: first ticker gets rationale, remaining get None
        addition_calls = history_service.record_addition.call_args_list
        assert len(addition_calls) == len(passing_tickers)

        # First ticker should have the rationale text
        first_call_kwargs = addition_calls[0][1]
        assert first_call_kwargs.get("ai_rationale") is not None, (
            "First ticker should have ai_rationale when budget allows"
        )

        # Remaining tickers should have ai_rationale=None
        for i, call in enumerate(addition_calls[1:], start=1):
            _, kwargs = call
            assert kwargs.get("ai_rationale") is None, (
                f"Ticker at index {i} should have ai_rationale=None "
                f"when budget exceeded, but got {kwargs.get('ai_rationale')!r}"
            )
