"""Service interfaces and implementations for the AI Stock Trading Agent."""

from src.services.market_data import MarketDataService
from src.services.analysis import AnalysisEngine
from src.services.risk import RiskEngine
from src.services.broker import BrokerClient
from src.services.recommendation import RecommendationGenerator
from src.services.instrument_classifier import InstrumentClassifier
from src.services.openai_client import OpenAIClient, PriceHistorySummary, ThesisResult
from src.services.portfolio_service import PortfolioService
from src.services.performance_tracker import PerformanceTracker, PerformanceSummary
from src.services.approval_service import ApprovalService

__all__ = [
    "MarketDataService",
    "AnalysisEngine",
    "RiskEngine",
    "BrokerClient",
    "RecommendationGenerator",
    "InstrumentClassifier",
    "OpenAIClient",
    "PriceHistorySummary",
    "ThesisResult",
    "PortfolioService",
    "PerformanceTracker",
    "PerformanceSummary",
    "ApprovalService",
]
