"""Abstract interface for the Recommendation Generator."""

from abc import ABC, abstractmethod

from src.models.analysis import AnalysisResult
from src.models.portfolio import Portfolio
from src.models.recommendation import Recommendation


class RecommendationGenerator(ABC):
    """Orchestrates analysis, risk checks, and AI thesis generation.

    Pipeline: MarketDataService → AnalysisEngine → RiskEngine → OpenAIClient
    Produces a complete recommendation with thesis, risks, and allocation.
    """

    @abstractmethod
    def generate(
        self, ticker: str, analysis: AnalysisResult, portfolio: Portfolio
    ) -> Recommendation:
        """Generate a full recommendation with thesis, risks, and allocation.

        If all scores < 60, produces WAIT_IN_CASH with £0.00 allocation.

        Args:
            ticker: Standard ticker symbol.
            analysis: Completed analysis result with sub-scores.
            portfolio: Current portfolio state for allocation calculation.

        Returns:
            Complete Recommendation with all required fields.
        """
        ...
