"""Property-based tests for order formatting correctness.

# Feature: ai-stock-trading-agent, Property 13: Order formatting correctness

Uses Hypothesis to verify that the BrokerClient.format_order static method
correctly formats orders according to Trading 212 conventions for any valid inputs.

**Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.trading import Order, OrderSide, OrderType, TimeValidity
from src.services.broker_client import Trading212BrokerClient


# --- Hypothesis Strategies ---

# Strategy for Trading 212 ticker strings (non-empty alphanumeric with underscores)
ticker_strategy = st.from_regex(r"[A-Z][A-Z0-9_]{2,20}", fullmatch=True)

# Strategy for order side
side_strategy = st.sampled_from([OrderSide.BUY, OrderSide.SELL])

# Strategy for quantity - positive floats representing share amounts
# Covers fractional shares from very small to reasonably large
quantity_strategy = st.floats(
    min_value=0.0001, max_value=100000.0, allow_nan=False, allow_infinity=False
)

# Strategy for order type
order_type_strategy = st.sampled_from(
    [OrderType.MARKET, OrderType.LIMIT, OrderType.STOP, OrderType.STOP_LIMIT]
)

# Strategy for optional limit price
limit_price_strategy = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional stop price
stop_price_strategy = st.one_of(
    st.none(),
    st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False),
)

# Strategy for optional time validity
time_validity_strategy = st.one_of(
    st.none(),
    st.sampled_from([TimeValidity.DAY, TimeValidity.GOOD_TILL_CANCEL]),
)


# --- Property Tests ---


class TestOrderFormattingCorrectness:
    """Property 13: Order formatting correctness.

    For any order submitted to Trading 212, the BrokerClient SHALL format it with:
    (a) positive quantity for Buy orders,
    (b) negative quantity for Sell orders,
    (c) strategy set to QUANTITY,
    (d) currency set to GBP, and
    (e) quantity precision of at most 4 decimal places.

    **Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**
    """

    @given(
        ticker=ticker_strategy,
        quantity=quantity_strategy,
        order_type=order_type_strategy,
        limit_price=limit_price_strategy,
        stop_price=stop_price_strategy,
        time_validity=time_validity_strategy,
    )
    @settings(max_examples=300)
    def test_buy_orders_have_positive_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price,
        stop_price,
        time_validity,
    ):
        """Requirement 13.1: Buy orders always have positive quantity.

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
        ticker=ticker_strategy,
        quantity=quantity_strategy,
        order_type=order_type_strategy,
        limit_price=limit_price_strategy,
        stop_price=stop_price_strategy,
        time_validity=time_validity_strategy,
    )
    @settings(max_examples=300)
    def test_sell_orders_have_negative_quantity(
        self,
        ticker: str,
        quantity: float,
        order_type: OrderType,
        limit_price,
        stop_price,
        time_validity,
    ):
        """Requirement 13.2: Sell orders always have negative quantity.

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
        ticker=ticker_strategy,
        side=side_strategy,
        quantity=quantity_strategy,
        order_type=order_type_strategy,
        limit_price=limit_price_strategy,
        stop_price=stop_price_strategy,
        time_validity=time_validity_strategy,
    )
    @settings(max_examples=300)
    def test_all_orders_use_quantity_strategy(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price,
        stop_price,
        time_validity,
    ):
        """Requirement 13.3: All orders use QUANTITY strategy.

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
        ticker=ticker_strategy,
        side=side_strategy,
        quantity=quantity_strategy,
        order_type=order_type_strategy,
        limit_price=limit_price_strategy,
        stop_price=stop_price_strategy,
        time_validity=time_validity_strategy,
    )
    @settings(max_examples=300)
    def test_all_orders_denominated_in_gbp(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price,
        stop_price,
        time_validity,
    ):
        """Requirement 13.5: All orders denominated in GBP.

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
        ticker=ticker_strategy,
        side=side_strategy,
        quantity=quantity_strategy,
        order_type=order_type_strategy,
        limit_price=limit_price_strategy,
        stop_price=stop_price_strategy,
        time_validity=time_validity_strategy,
    )
    @settings(max_examples=300)
    def test_fractional_shares_max_4_decimal_places(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        limit_price,
        stop_price,
        time_validity,
    ):
        """Requirement 13.6: Fractional shares with up to 4 decimal places.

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

        # Check that quantity has at most 4 decimal places
        # Use string representation to verify decimal places reliably
        from decimal import Decimal
        abs_qty = abs(order.quantity)
        d = Decimal(str(abs_qty))
        # The exponent tells us how many decimal places there are
        # e.g. Decimal('1.2345') has exponent -4 (4 decimal places)
        # Decimal('100') has exponent 0 (0 decimal places)
        exponent = d.as_tuple().exponent
        decimal_places = -exponent if exponent < 0 else 0
        assert decimal_places <= 4, (
            f"Order quantity {order.quantity} has {decimal_places} decimal places, "
            f"expected at most 4"
        )
