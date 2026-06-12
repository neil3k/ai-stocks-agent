"""Property-based tests for order formatting correctness.

# Feature: ai-stock-trading-agent, Property 13: Order formatting correctness

**Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**

Property 13: Order formatting correctness
- For ANY buy order, the formatted quantity SHALL be positive.
- For ANY sell order, the formatted quantity SHALL be negative.
- For ANY order, the strategy SHALL always be "QUANTITY".
- For ANY order, the currency SHALL always be "GBP".
- For ANY order, the quantity SHALL be rounded to at most 4 decimal places.
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.models.trading import OrderSide, OrderType, TimeValidity
from src.services.broker_client import Trading212BrokerClient


# --- Hypothesis Strategies ---

# Strategy for Trading 212 tickers
trading212_ticker_st = st.sampled_from([
    "AAPL_US_EQ",
    "MSFT_US_EQ",
    "VWRL_EQ",
    "HSBA_EQ",
    "GOOGL_US_EQ",
    "AMZN_US_EQ",
    "TSLA_US_EQ",
    "VOD_EQ",
    "BP_EQ",
])

# Strategy for order side
order_side_st = st.sampled_from([OrderSide.BUY, OrderSide.SELL])

# Strategy for order type
order_type_st = st.sampled_from(list(OrderType))

# Strategy for time validity (including None for auto-determination)
time_validity_st = st.one_of(
    st.none(),
    st.sampled_from(list(TimeValidity)),
)

# Strategy for quantity - positive floats with varying decimal precision
# Includes values that would require rounding to 4 decimal places
quantity_st = st.floats(
    min_value=0.0001,
    max_value=100000.0,
    allow_nan=False,
    allow_infinity=False,
)

# Strategy for limit price (optional, positive)
limit_price_st = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for stop price (optional, positive)
stop_price_st = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False),
)


# --- Property Tests ---


class TestOrderFormattingCorrectness:
    """Property 13: Order formatting correctness.

    **Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**
    """

    @given(
        ticker=trading212_ticker_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_buy_order_always_has_positive_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY buy order formatted via BrokerClient.format_order,
        the resulting quantity SHALL be positive.

        **Validates: Requirements 13.1**
        """
        order = Trading212BrokerClient.format_order(
            trading212_ticker=ticker,
            side=OrderSide.BUY,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=time_validity,
        )

        assert order.quantity > 0, (
            f"Buy order quantity should be positive, got {order.quantity}"
        )

    @given(
        ticker=trading212_ticker_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_sell_order_always_has_negative_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY sell order formatted via BrokerClient.format_order,
        the resulting quantity SHALL be negative.

        **Validates: Requirements 13.2**
        """
        order = Trading212BrokerClient.format_order(
            trading212_ticker=ticker,
            side=OrderSide.SELL,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=time_validity,
        )

        assert order.quantity < 0, (
            f"Sell order quantity should be negative, got {order.quantity}"
        )

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_strategy_always_quantity(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order formatted via BrokerClient.format_order,
        the strategy SHALL always be "QUANTITY".

        **Validates: Requirements 13.3**
        """
        order = Trading212BrokerClient.format_order(
            trading212_ticker=ticker,
            side=side,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=time_validity,
        )

        assert order.strategy == "QUANTITY", (
            f"Order strategy should be 'QUANTITY', got '{order.strategy}'"
        )

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_currency_always_gbp(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order formatted via BrokerClient.format_order,
        the currency SHALL always be "GBP".

        **Validates: Requirements 13.5**
        """
        order = Trading212BrokerClient.format_order(
            trading212_ticker=ticker,
            side=side,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=time_validity,
        )

        assert order.currency == "GBP", (
            f"Order currency should be 'GBP', got '{order.currency}'"
        )

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_quantity_rounded_to_4_decimal_places(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order formatted via BrokerClient.format_order,
        the quantity SHALL be rounded to at most 4 decimal places.

        **Validates: Requirements 13.6**
        """
        order = Trading212BrokerClient.format_order(
            trading212_ticker=ticker,
            side=side,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=time_validity,
        )

        # The absolute value of quantity rounded to 4 decimal places
        # should equal the absolute value of the quantity itself
        abs_qty = abs(order.quantity)
        rounded_qty = round(abs_qty, 4)

        assert abs(abs_qty - rounded_qty) < 1e-10, (
            f"Order quantity should have at most 4 decimal places. "
            f"Got {order.quantity} (abs: {abs_qty}, rounded: {rounded_qty})"
        )
