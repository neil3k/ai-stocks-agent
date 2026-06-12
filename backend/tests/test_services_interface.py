"""Tests for service abstract interfaces."""

from abc import ABC

from src.services.analysis import AnalysisEngine
from src.services.broker import BrokerClient
from src.services.market_data import MarketDataService
from src.services.recommendation import RecommendationGenerator
from src.services.risk import RiskEngine


class TestServiceInterfaces:
    """Verify service interfaces are properly defined as abstract base classes."""

    def test_market_data_service_is_abstract(self):
        assert issubclass(MarketDataService, ABC)
        assert hasattr(MarketDataService, "fetch_price_history")
        assert hasattr(MarketDataService, "fetch_fundamentals")

    def test_analysis_engine_is_abstract(self):
        assert issubclass(AnalysisEngine, ABC)
        assert hasattr(AnalysisEngine, "analyse")

    def test_risk_engine_is_abstract(self):
        assert issubclass(RiskEngine, ABC)
        assert hasattr(RiskEngine, "validate")

    def test_broker_client_is_abstract(self):
        assert issubclass(BrokerClient, ABC)
        assert hasattr(BrokerClient, "resolve_ticker")
        assert hasattr(BrokerClient, "submit_order")
        assert hasattr(BrokerClient, "get_pending_orders")

    def test_recommendation_generator_is_abstract(self):
        assert issubclass(RecommendationGenerator, ABC)
        assert hasattr(RecommendationGenerator, "generate")

    def test_cannot_instantiate_market_data_service(self):
        """Abstract classes cannot be instantiated directly."""
        import pytest

        with pytest.raises(TypeError):
            MarketDataService()

    def test_cannot_instantiate_analysis_engine(self):
        import pytest

        with pytest.raises(TypeError):
            AnalysisEngine()

    def test_cannot_instantiate_risk_engine(self):
        import pytest

        with pytest.raises(TypeError):
            RiskEngine()

    def test_cannot_instantiate_broker_client(self):
        import pytest

        with pytest.raises(TypeError):
            BrokerClient()

    def test_cannot_instantiate_recommendation_generator(self):
        import pytest

        with pytest.raises(TypeError):
            RecommendationGenerator()
