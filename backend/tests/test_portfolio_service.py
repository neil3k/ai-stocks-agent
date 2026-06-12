"""Unit tests for PortfolioService."""

import pytest

from src.services.portfolio_service import PortfolioService
from src.models.portfolio import Portfolio, Position


class TestPortfolioServiceInitialization:
    """Tests for initial portfolio state."""

    def test_default_initialization(self):
        service = PortfolioService()
        assert service.get_available_cash() == 10.0
        assert service.get_position_count() == 0
        assert service.get_total_value() == 10.0

    def test_custom_initial_cash(self):
        service = PortfolioService(initial_cash=100.0)
        assert service.get_available_cash() == 100.0
        assert service.get_total_value() == 100.0

    def test_custom_user_id(self):
        service = PortfolioService(user_id="user123")
        portfolio = service.get_portfolio()
        assert portfolio.user_id == "user123"


class TestGetPortfolio:
    """Tests for get_portfolio method."""

    def test_empty_portfolio(self):
        service = PortfolioService(initial_cash=50.0, user_id="test_user")
        portfolio = service.get_portfolio()

        assert isinstance(portfolio, Portfolio)
        assert portfolio.user_id == "test_user"
        assert portfolio.positions == []
        assert portfolio.available_cash == 50.0
        assert portfolio.total_value == 50.0

    def test_portfolio_with_positions(self):
        service = PortfolioService(initial_cash=50.0)
        service.add_position("AAPL", 2.0, 10.0)

        portfolio = service.get_portfolio()
        assert len(portfolio.positions) == 1
        assert portfolio.positions[0].ticker == "AAPL"
        assert portfolio.available_cash == 50.0
        assert portfolio.total_value == 70.0  # 50 cash + 2*10 position


class TestGetTotalValue:
    """Tests for get_total_value method."""

    def test_total_value_cash_only(self):
        service = PortfolioService(initial_cash=25.0)
        assert service.get_total_value() == 25.0

    def test_total_value_with_positions(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("VWRL.L", 1.0, 5.0)
        # Position value = 1 * 5 = 5, total = 10 + 5 = 15
        assert service.get_total_value() == 15.0

    def test_total_value_multiple_positions(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 2.0, 3.0)  # value = 6
        service.add_position("MSFT", 1.0, 4.0)  # value = 4
        # Total = 10 + 6 + 4 = 20
        assert service.get_total_value() == 20.0


class TestGetPosition:
    """Tests for get_position method."""

    def test_existing_position(self):
        service = PortfolioService()
        service.add_position("AAPL", 5.0, 150.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.ticker == "AAPL"
        assert position.quantity == 5.0
        assert position.average_cost == 150.0

    def test_nonexistent_position(self):
        service = PortfolioService()
        assert service.get_position("AAPL") is None


class TestAddPosition:
    """Tests for add_position method."""

    def test_add_new_position(self):
        service = PortfolioService(initial_cash=100.0)
        service.add_position("AAPL", 2.0, 50.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.ticker == "AAPL"
        assert position.quantity == 2.0
        assert position.average_cost == 50.0
        assert position.current_price == 50.0
        assert position.current_value == 100.0
        assert position.unrealised_pnl == 0.0

    def test_add_to_existing_position_weighted_average(self):
        service = PortfolioService(initial_cash=100.0)
        service.add_position("AAPL", 2.0, 10.0)  # avg cost 10
        service.add_position("AAPL", 2.0, 20.0)  # add more at 20

        position = service.get_position("AAPL")
        assert position is not None
        assert position.quantity == 4.0
        # Weighted average: (2*10 + 2*20) / 4 = 60/4 = 15
        assert position.average_cost == 15.0
        # current_price stays at original (10.0 from first add, not updated to 20)
        assert position.current_price == 10.0
        # current_value = quantity * current_price = 4 * 10 = 40
        assert position.current_value == 40.0
        # unrealised_pnl = (10 - 15) * 4 = -20
        assert position.unrealised_pnl == -20.0

    def test_add_position_increases_count(self):
        service = PortfolioService()
        assert service.get_position_count() == 0

        service.add_position("AAPL", 1.0, 100.0)
        assert service.get_position_count() == 1

        service.add_position("MSFT", 1.0, 200.0)
        assert service.get_position_count() == 2

    def test_add_to_same_ticker_does_not_increase_count(self):
        service = PortfolioService()
        service.add_position("AAPL", 1.0, 100.0)
        service.add_position("AAPL", 1.0, 110.0)
        assert service.get_position_count() == 1

    def test_add_position_invalid_quantity(self):
        service = PortfolioService()
        with pytest.raises(ValueError, match="Quantity must be positive"):
            service.add_position("AAPL", 0.0, 100.0)

        with pytest.raises(ValueError, match="Quantity must be positive"):
            service.add_position("AAPL", -1.0, 100.0)

    def test_add_position_invalid_price(self):
        service = PortfolioService()
        with pytest.raises(ValueError, match="Price must be positive"):
            service.add_position("AAPL", 1.0, 0.0)

        with pytest.raises(ValueError, match="Price must be positive"):
            service.add_position("AAPL", 1.0, -5.0)


class TestRemovePosition:
    """Tests for remove_position method."""

    def test_remove_existing_position_no_quantity(self):
        """Full removal when no quantity specified."""
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 100.0)
        assert service.get_position_count() == 1

        service.remove_position("AAPL")
        assert service.get_position_count() == 0
        assert service.get_position("AAPL") is None

    def test_remove_full_quantity(self):
        """Full removal when quantity equals held amount."""
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 100.0)

        service.remove_position("AAPL", quantity=2.0, price=110.0)
        assert service.get_position_count() == 0
        assert service.get_position("AAPL") is None

    def test_remove_partial_quantity(self):
        """Partial sell reduces quantity and preserves average cost."""
        service = PortfolioService()
        service.add_position("AAPL", 4.0, 50.0)

        service.remove_position("AAPL", quantity=1.0, price=60.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.quantity == 3.0
        assert position.average_cost == 50.0  # unchanged
        assert position.current_price == 60.0  # updated to sale price
        assert position.current_value == pytest.approx(180.0)  # 3 * 60
        assert position.unrealised_pnl == pytest.approx(30.0)  # (60-50)*3

    def test_remove_partial_without_price(self):
        """Partial sell without price keeps current_price unchanged."""
        service = PortfolioService()
        service.add_position("AAPL", 4.0, 50.0)
        service.update_position_price("AAPL", 70.0)

        service.remove_position("AAPL", quantity=2.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.quantity == 2.0
        assert position.current_price == 70.0  # stays at current
        assert position.current_value == pytest.approx(140.0)  # 2 * 70

    def test_remove_nonexistent_position(self):
        service = PortfolioService()
        with pytest.raises(ValueError, match="Position not found"):
            service.remove_position("AAPL")

    def test_remove_exceeds_quantity(self):
        """Cannot sell more than held."""
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 100.0)
        with pytest.raises(ValueError, match="Cannot sell 5"):
            service.remove_position("AAPL", quantity=5.0, price=110.0)

    def test_remove_invalid_quantity(self):
        """Cannot sell zero or negative quantity."""
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 100.0)
        with pytest.raises(ValueError, match="Quantity must be positive"):
            service.remove_position("AAPL", quantity=0.0, price=110.0)
        with pytest.raises(ValueError, match="Quantity must be positive"):
            service.remove_position("AAPL", quantity=-1.0, price=110.0)

    def test_remove_position_updates_total_value(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 2.0, 5.0)  # value = 10
        assert service.get_total_value() == 20.0

        service.remove_position("AAPL")
        assert service.get_total_value() == 10.0

    def test_partial_sell_updates_total_value(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 4.0, 5.0)  # value = 20, total = 30
        assert service.get_total_value() == 30.0

        service.remove_position("AAPL", quantity=2.0, price=5.0)
        # 2 shares remain at price 5 = 10, total = 10 + 10 = 20
        assert service.get_total_value() == 20.0


class TestUpdatePositionPrice:
    """Tests for update_position_price method."""

    def test_update_price_recalculates_value(self):
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 50.0)

        service.update_position_price("AAPL", 60.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.current_price == 60.0
        assert position.current_value == 120.0  # 2 * 60

    def test_update_price_recalculates_pnl(self):
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 50.0)

        service.update_position_price("AAPL", 60.0)

        position = service.get_position("AAPL")
        assert position is not None
        # unrealised_pnl = (60 - 50) * 2 = 20
        assert position.unrealised_pnl == 20.0

    def test_update_price_negative_pnl(self):
        service = PortfolioService()
        service.add_position("AAPL", 3.0, 100.0)

        service.update_position_price("AAPL", 80.0)

        position = service.get_position("AAPL")
        assert position is not None
        # unrealised_pnl = (80 - 100) * 3 = -60
        assert position.unrealised_pnl == -60.0
        assert position.current_value == 240.0  # 3 * 80

    def test_update_price_nonexistent_ticker(self):
        service = PortfolioService()
        with pytest.raises(ValueError, match="Position not found"):
            service.update_position_price("AAPL", 100.0)

    def test_update_price_affects_total_value(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 2.0, 5.0)  # value = 10, total = 20
        assert service.get_total_value() == 20.0

        service.update_position_price("AAPL", 10.0)  # value = 20, total = 30
        assert service.get_total_value() == 30.0


class TestDeductCash:
    """Tests for deduct_cash method."""

    def test_deduct_valid_amount(self):
        service = PortfolioService(initial_cash=100.0)
        service.deduct_cash(30.0)
        assert service.get_available_cash() == 70.0

    def test_deduct_all_cash(self):
        service = PortfolioService(initial_cash=10.0)
        service.deduct_cash(10.0)
        assert service.get_available_cash() == 0.0

    def test_deduct_exceeds_available(self):
        service = PortfolioService(initial_cash=10.0)
        with pytest.raises(ValueError, match="Insufficient cash"):
            service.deduct_cash(15.0)

    def test_deduct_zero_amount(self):
        service = PortfolioService(initial_cash=10.0)
        with pytest.raises(ValueError, match="Amount must be positive"):
            service.deduct_cash(0.0)

    def test_deduct_negative_amount(self):
        service = PortfolioService(initial_cash=10.0)
        with pytest.raises(ValueError, match="Amount must be positive"):
            service.deduct_cash(-5.0)


class TestAddCash:
    """Tests for add_cash method."""

    def test_add_valid_amount(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_cash(5.0)
        assert service.get_available_cash() == 15.0

    def test_add_zero_amount(self):
        service = PortfolioService(initial_cash=10.0)
        with pytest.raises(ValueError, match="Amount must be positive"):
            service.add_cash(0.0)

    def test_add_negative_amount(self):
        service = PortfolioService(initial_cash=10.0)
        with pytest.raises(ValueError, match="Amount must be positive"):
            service.add_cash(-3.0)

    def test_add_cash_updates_total_value(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_cash(20.0)
        assert service.get_total_value() == 30.0


class TestPositionCount:
    """Tests for get_position_count method."""

    def test_empty_portfolio(self):
        service = PortfolioService()
        assert service.get_position_count() == 0

    def test_multiple_positions(self):
        service = PortfolioService()
        service.add_position("AAPL", 1.0, 100.0)
        service.add_position("MSFT", 1.0, 200.0)
        service.add_position("VWRL.L", 1.0, 50.0)
        assert service.get_position_count() == 3

    def test_count_after_remove(self):
        service = PortfolioService()
        service.add_position("AAPL", 1.0, 100.0)
        service.add_position("MSFT", 1.0, 200.0)
        assert service.get_position_count() == 2

        service.remove_position("AAPL")
        assert service.get_position_count() == 1


class TestIntegration:
    """Integration tests combining multiple operations."""

    def test_buy_and_sell_workflow(self):
        """Simulate a buy-deduct cash-sell-add cash workflow."""
        service = PortfolioService(initial_cash=10.0)

        # Buy 0.05 shares of VWRL.L at £95.20
        qty = 0.05
        price = 95.20
        cost = qty * price  # £4.76
        service.add_position("VWRL.L", qty, price)
        service.deduct_cash(cost)

        assert service.get_available_cash() == pytest.approx(10.0 - 4.76, rel=1e-6)
        assert service.get_position_count() == 1
        assert service.get_total_value() == pytest.approx(10.0, rel=1e-6)

        # Price goes up
        service.update_position_price("VWRL.L", 100.0)
        position = service.get_position("VWRL.L")
        assert position is not None
        assert position.current_value == pytest.approx(5.0, rel=1e-6)
        assert position.unrealised_pnl == pytest.approx((100.0 - 95.20) * 0.05, rel=1e-6)

        # Sell: remove position and add cash from sale
        sale_proceeds = position.current_value
        service.remove_position("VWRL.L")
        service.add_cash(sale_proceeds)

        assert service.get_position_count() == 0
        assert service.get_available_cash() == pytest.approx(10.0 - 4.76 + 5.0, rel=1e-6)

    def test_total_value_consistency(self):
        """Total value should always equal cash + sum of position values."""
        service = PortfolioService(initial_cash=100.0)

        service.add_position("AAPL", 2.0, 50.0)  # value=100
        service.add_position("MSFT", 1.0, 30.0)  # value=30
        service.deduct_cash(50.0)

        expected = 50.0 + 100.0 + 30.0  # cash + positions
        assert service.get_total_value() == pytest.approx(expected, rel=1e-6)

        # Update a price
        service.update_position_price("AAPL", 60.0)  # value becomes 120
        expected = 50.0 + 120.0 + 30.0
        assert service.get_total_value() == pytest.approx(expected, rel=1e-6)


class TestCalculatePositionValue:
    """Tests for calculate_position_value method."""

    def test_basic_calculation(self):
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 50.0)
        position = service.get_position("AAPL")
        assert position is not None
        assert service.calculate_position_value(position) == 100.0

    def test_fractional_shares(self):
        service = PortfolioService()
        service.add_position("VWRL.L", 0.0512, 95.20)
        position = service.get_position("VWRL.L")
        assert position is not None
        # 0.0512 * 95.20 = 4.87424
        assert service.calculate_position_value(position) == pytest.approx(4.87424, rel=1e-6)

    def test_after_price_update(self):
        service = PortfolioService()
        service.add_position("AAPL", 3.0, 100.0)
        service.update_position_price("AAPL", 120.0)
        position = service.get_position("AAPL")
        assert position is not None
        assert service.calculate_position_value(position) == 360.0

    def test_zero_quantity_position(self):
        """A position with zero quantity has zero value."""
        position = Position(
            ticker="TEST",
            quantity=0.0,
            average_cost=50.0,
            current_price=60.0,
            current_value=0.0,
        )
        service = PortfolioService()
        assert service.calculate_position_value(position) == 0.0


class TestCalculateOverallReturnPct:
    """Tests for calculate_overall_return_pct method."""

    def test_no_change(self):
        """No positions, no cash change = 0% return."""
        service = PortfolioService(initial_cash=10.0)
        assert service.calculate_overall_return_pct() == 0.0

    def test_positive_return(self):
        """Position price increase produces positive return."""
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 1.0, 5.0)
        service.deduct_cash(5.0)
        # total = 5 cash + 5 position = 10, return = 0%
        assert service.calculate_overall_return_pct() == pytest.approx(0.0)

        # Price doubles
        service.update_position_price("AAPL", 10.0)
        # total = 5 cash + 10 position = 15, return = ((15-10)/10)*100 = 50%
        assert service.calculate_overall_return_pct() == pytest.approx(50.0)

    def test_negative_return(self):
        """Position price decrease produces negative return."""
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 1.0, 5.0)
        service.deduct_cash(5.0)
        # Price halves
        service.update_position_price("AAPL", 2.5)
        # total = 5 cash + 2.5 position = 7.5, return = ((7.5-10)/10)*100 = -25%
        assert service.calculate_overall_return_pct() == pytest.approx(-25.0)

    def test_zero_initial_cash(self):
        """Zero initial cash returns 0% to avoid division by zero."""
        service = PortfolioService(initial_cash=0.0)
        assert service.calculate_overall_return_pct() == 0.0

    def test_portfolio_includes_return_pct(self):
        """get_portfolio should include overall_return_pct."""
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 1.0, 5.0)
        service.deduct_cash(5.0)
        service.update_position_price("AAPL", 10.0)

        portfolio = service.get_portfolio()
        # total = 5 + 10 = 15, return = 50%
        assert portfolio.overall_return_pct == pytest.approx(50.0)

    def test_return_with_multiple_positions(self):
        """Return calculation with multiple positions."""
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 1.0, 3.0)
        service.add_position("MSFT", 1.0, 2.0)
        service.deduct_cash(5.0)
        # total = 5 cash + 3 + 2 = 10, return = 0%
        assert service.calculate_overall_return_pct() == pytest.approx(0.0)

        service.update_position_price("AAPL", 4.0)
        service.update_position_price("MSFT", 3.0)
        # total = 5 + 4 + 3 = 12, return = ((12-10)/10)*100 = 20%
        assert service.calculate_overall_return_pct() == pytest.approx(20.0)


class TestGetPortfolioSummary:
    """Tests for get_portfolio_summary method."""

    def test_empty_portfolio_summary(self):
        service = PortfolioService(initial_cash=10.0, user_id="user1")
        summary = service.get_portfolio_summary()

        assert summary["total_value"] == 10.0
        assert summary["available_cash"] == 10.0
        assert summary["overall_return_pct"] == 0.0
        assert summary["open_positions_count"] == 0
        assert summary["positions"] == []

    def test_summary_with_positions(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 2.0, 50.0)
        service.update_position_price("AAPL", 60.0)

        summary = service.get_portfolio_summary()

        assert summary["total_value"] == pytest.approx(130.0)  # 10 + 2*60
        assert summary["available_cash"] == 10.0
        assert summary["open_positions_count"] == 1
        assert len(summary["positions"]) == 1

        pos = summary["positions"][0]
        assert pos["ticker"] == "AAPL"
        assert pos["quantity"] == 2.0
        assert pos["average_cost"] == 50.0
        assert pos["current_price"] == 60.0
        assert pos["current_value"] == 120.0
        assert pos["unrealised_pnl"] == pytest.approx(20.0)
        assert pos["unrealised_pnl_pct"] == pytest.approx(20.0)  # (60-50)/50*100

    def test_summary_pnl_pct_with_zero_average_cost(self):
        """Edge case: zero average cost should not cause division by zero."""
        service = PortfolioService(initial_cash=10.0)
        # Manually create a position with zero average_cost (edge case)
        service._positions["TEST"] = Position(
            ticker="TEST",
            quantity=1.0,
            average_cost=0.0,
            current_price=5.0,
            current_value=5.0,
            unrealised_pnl=5.0,
        )
        summary = service.get_portfolio_summary()
        pos = summary["positions"][0]
        assert pos["unrealised_pnl_pct"] == 0.0


class TestUpdatePrice:
    """Tests for update_price method (alias for update_position_price)."""

    def test_update_price_works(self):
        service = PortfolioService()
        service.add_position("AAPL", 2.0, 50.0)

        service.update_price("AAPL", 60.0)

        position = service.get_position("AAPL")
        assert position is not None
        assert position.current_price == 60.0
        assert position.current_value == 120.0

    def test_update_price_nonexistent_ticker(self):
        service = PortfolioService()
        with pytest.raises(ValueError, match="Position not found"):
            service.update_price("AAPL", 100.0)


class TestRiskEngineIntegration:
    """Tests for risk engine integration aliases."""

    def test_total_account_value(self):
        service = PortfolioService(initial_cash=10.0)
        service.add_position("AAPL", 1.0, 5.0)
        assert service.total_account_value() == 15.0
        assert service.total_account_value() == service.get_total_value()

    def test_available_cash_alias(self):
        service = PortfolioService(initial_cash=10.0)
        service.deduct_cash(3.0)
        assert service.available_cash() == 7.0
        assert service.available_cash() == service.get_available_cash()

    def test_open_positions_count(self):
        service = PortfolioService()
        service.add_position("AAPL", 1.0, 100.0)
        service.add_position("MSFT", 1.0, 200.0)
        assert service.open_positions_count() == 2
        assert service.open_positions_count() == service.get_position_count()
