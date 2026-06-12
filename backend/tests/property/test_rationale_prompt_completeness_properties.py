# Feature: scanner-ai-rationale, Property 1: Prompt Completeness
"""Property-based tests for rationale prompt completeness.

**Validates: Requirements 1.2**

Property 1: Prompt Completeness
- For ANY ScreeningContext with a non-empty criteria_met list and any combination
  of optional measured values (market_cap, avg_daily_volume, price_change_pct, sector),
  the prompt produced by _build_prompt SHALL contain the ticker symbol, every criterion
  name from criteria_met, and every non-None measured value formatted with its unit/label.
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from src.services.rationale_generator import (
    BedrockClient,
    RationaleGenerator,
    ScreeningContext,
)


# --- Hypothesis Strategies ---

# Strategy for ticker symbols (1-5 uppercase letters, optionally with a dot suffix)
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)

# Strategy for criterion names (non-empty printable strings without newlines)
criterion_name_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z"), blacklist_characters="\n\r"),
    min_size=1,
    max_size=40,
).filter(lambda s: s.strip() != "")

# Strategy for non-empty criteria_met lists
criteria_met_st = st.lists(criterion_name_st, min_size=1, max_size=8)

# Strategy for market_cap (positive float or None)
market_cap_st = st.one_of(
    st.none(),
    st.floats(min_value=1.0, max_value=1e15, allow_nan=False, allow_infinity=False),
)

# Strategy for market_cap_currency (None or common currency codes)
market_cap_currency_st = st.one_of(
    st.none(),
    st.sampled_from(["USD", "GBP", "EUR", "JPY"]),
)

# Strategy for avg_daily_volume (positive float or None)
avg_daily_volume_st = st.one_of(
    st.none(),
    st.floats(min_value=1.0, max_value=1e10, allow_nan=False, allow_infinity=False),
)

# Strategy for price_change_pct (float or None, can be negative)
price_change_pct_st = st.one_of(
    st.none(),
    st.floats(min_value=-99.9, max_value=999.9, allow_nan=False, allow_infinity=False),
)

# Strategy for price_period_days (positive int or None)
price_period_days_st = st.one_of(
    st.none(),
    st.integers(min_value=1, max_value=365),
)

# Strategy for sector (non-empty string or None)
sector_st = st.one_of(
    st.none(),
    st.text(
        alphabet=st.characters(whitelist_categories=("L", "N", "Z"), blacklist_characters="\n\r"),
        min_size=1,
        max_size=30,
    ).filter(lambda s: s.strip() != ""),
)


@st.composite
def screening_context_st(draw):
    """Generate a random ScreeningContext with non-empty criteria_met."""
    ticker = draw(ticker_st)
    criteria_met = draw(criteria_met_st)
    market_cap = draw(market_cap_st)
    market_cap_currency = draw(market_cap_currency_st)
    avg_daily_volume = draw(avg_daily_volume_st)
    price_change_pct = draw(price_change_pct_st)
    price_period_days = draw(price_period_days_st)
    sector = draw(sector_st)

    return ScreeningContext(
        ticker=ticker,
        criteria_met=criteria_met,
        market_cap=market_cap,
        market_cap_currency=market_cap_currency,
        avg_daily_volume=avg_daily_volume,
        price_change_pct=price_change_pct,
        price_period_days=price_period_days,
        sector=sector,
    )


# --- Test Class ---


class TestPromptCompletenessProperties:
    """Property 1: Prompt Completeness.

    **Validates: Requirements 1.2**
    """

    def _build_prompt(self, context: ScreeningContext) -> str:
        """Helper to call _build_prompt on a RationaleGenerator instance."""
        from unittest.mock import MagicMock

        mock_client = MagicMock(spec=BedrockClient)
        generator = RationaleGenerator(bedrock_client=mock_client)
        return generator._build_prompt(context)

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_ticker_symbol(self, context: ScreeningContext):
        """For ANY ScreeningContext, the prompt SHALL contain the ticker symbol.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        assert context.ticker in prompt, (
            f"Ticker '{context.ticker}' not found in prompt:\n{prompt}"
        )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_every_criterion_name(self, context: ScreeningContext):
        """For ANY ScreeningContext, the prompt SHALL contain every criterion name.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        for criterion in context.criteria_met:
            assert criterion in prompt, (
                f"Criterion '{criterion}' not found in prompt:\n{prompt}"
            )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_market_cap_when_provided(self, context: ScreeningContext):
        """When market_cap is non-None, prompt SHALL contain the formatted value and currency.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        if context.market_cap is not None:
            # The formatted value uses :,.0f format
            formatted_value = f"{context.market_cap:,.0f}"
            currency = context.market_cap_currency or "USD"

            assert formatted_value in prompt, (
                f"Market cap value '{formatted_value}' not found in prompt:\n{prompt}"
            )
            assert currency in prompt, (
                f"Market cap currency '{currency}' not found in prompt:\n{prompt}"
            )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_avg_daily_volume_when_provided(self, context: ScreeningContext):
        """When avg_daily_volume is non-None, prompt SHALL contain the formatted value.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        if context.avg_daily_volume is not None:
            formatted_value = f"{context.avg_daily_volume:,.0f}"
            assert formatted_value in prompt, (
                f"Average daily volume '{formatted_value}' not found in prompt:\n{prompt}"
            )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_price_change_when_provided(self, context: ScreeningContext):
        """When price_change_pct is non-None, prompt SHALL contain the formatted percentage and period.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        if context.price_change_pct is not None:
            formatted_pct = f"{context.price_change_pct:+.1f}%"
            period = context.price_period_days or 10
            period_str = f"{period} days"

            assert formatted_pct in prompt, (
                f"Price change '{formatted_pct}' not found in prompt:\n{prompt}"
            )
            assert period_str in prompt, (
                f"Period '{period_str}' not found in prompt:\n{prompt}"
            )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_contains_sector_when_provided(self, context: ScreeningContext):
        """When sector is non-None, prompt SHALL contain the sector name.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        if context.sector is not None:
            assert context.sector in prompt, (
                f"Sector '{context.sector}' not found in prompt:\n{prompt}"
            )

    @given(context=screening_context_st())
    @settings(max_examples=200)
    def test_prompt_omits_none_values(self, context: ScreeningContext):
        """When optional values are None, prompt SHALL NOT contain their labels in measured values.

        **Validates: Requirements 1.2**
        """
        prompt = self._build_prompt(context)

        if context.market_cap is None:
            assert "Market Capitalisation:" not in prompt, (
                "Market Capitalisation label present when market_cap is None"
            )

        if context.avg_daily_volume is None:
            assert "Average Daily Volume:" not in prompt, (
                "Average Daily Volume label present when avg_daily_volume is None"
            )

        if context.price_change_pct is None:
            assert "Price Change:" not in prompt, (
                "Price Change label present when price_change_pct is None"
            )

        if context.sector is None:
            assert "Sector:" not in prompt, (
                "Sector label present when sector is None"
            )
