# Feature: ai-stock-trading-agent, Property 13: Order formatting correctness
"""Property-based tests for order formatting correctness.

**Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**

Property 13: Order formatting correctness
- For ANY order submitted to Trading 212, the BrokerClient SHALL format it with:
  (a) positive quantity for Buy orders,
  (b) negative quantity for Sell orders,
  (c) strategy set to QUANTITY,
  (d) currency set to GBP, and
  (e) quantity precision of at most 4 decimal places.
"""

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.trading import OrderSide, OrderType, TimeValidity
from src.services.broker_client import Trading212BrokerClient


# --- Hypothesis Strategies ---

# Strategy for generating Trading 212 ticker symbols
trading212_ticker_st = st.from_regex(r"[A-Z]{1,5}_(US_EQ|UK_EQ|EQ|L_EQ)", fullmatch=True)

# Strategy for order side
order_side_st = st.sampled_from([OrderSide.BUY, OrderSide.SELL])

# Strategy for positive quantities (fractional shares)
quantity_st = st.floats(min_value=0.0001, max_value=100000.0, allow_nan=False, allow_infinity=False)

# Strategy for order type
order_type_st = st.sampled_from([OrderType.MARKET, OrderType.LIMIT, OrderType.STOP, OrderType.STOP_LIMIT])

# Strategy for optional limit price
limit_price_st = st.one_of(st.none(), st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False))

# Strategy for optional stop price
stop_price_st = st.one_of(st.none(), st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False))

# Strategy for optional time validity
time_validity_st = st.one_of(st.none(), st.sampled_from([TimeValidity.DAY, TimeValidity.GOOD_TILL_CANCEL]))


# --- Property Tests ---


class TestOrderFormattingProperties:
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
    @settings(max_examples=100)
    def test_buy_orders_have_positive_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY Buy order, the formatted quantity SHALL be positive.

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
            f"Buy order should have positive quantity, got {order.quantity}"
        )

    @given(
        ticker=trading212_ticker_st,
        quantity=quantity_st,
        order_type=order_type_st,
        limit_price=limit_price_st,
        stop_price=stop_price_st,
        time_validity=time_validity_st,
    )
    @settings(max_examples=100)
    def test_sell_orders_have_negative_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY Sell order, the formatted quantity SHALL be negative.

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
            f"Sell order should have negative quantity, got {order.quantity}"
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
    @settings(max_examples=100)
    def test_strategy_is_always_quantity(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order, the strategy SHALL always be QUANTITY.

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
    @settings(max_examples=100)
    def test_currency_is_always_gbp(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order, the currency SHALL always be GBP.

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
    @settings(max_examples=100)
    def test_quantity_precision_at_most_4_decimal_places(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price: float | None,
        stop_price: float | None,
        time_validity: TimeValidity | None,
    ):
        """For ANY order, the quantity precision SHALL be at most 4 decimal places.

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

        # Check that rounding to 4 decimal places doesn't change the value
        abs_quantity = abs(order.quantity)
        rounded = round(abs_quantity, 4)
        assert abs(abs_quantity - rounded) < 1e-10, (
            f"Order quantity should have at most 4 decimal places, "
            f"got {order.quantity} (abs: {abs_quantity}, rounded: {rounded})"
        )
