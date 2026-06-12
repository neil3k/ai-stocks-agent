"""Analysis result models."""

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SubScores(BaseModel):
    """Sub-scores from the analysis engine."""

    quality: Optional[int] = Field(
        default=None, ge=1, le=100, description="Quality sub-score (1-100)"
    )
    valuation: Optional[int] = Field(
        default=None, ge=1, le=100, description="Valuation sub-score (1-100)"
    )
    trend: Optional[int] = Field(
        default=None, ge=1, le=100, description="Trend sub-score (1-100)"
    )
    risk: Optional[int] = Field(
        default=None, ge=1, le=100, description="Risk sub-score (1-100)"
    )
    upside: Optional[int] = Field(
        default=None, ge=1, le=100, description="Upside estimate sub-score (1-100)"
    )


class AnalysisResult(BaseModel):
    """Structured result from the analysis engine."""

    ticker: str = Field(description="Standard ticker symbol")
    quality_score: Optional[int] = Field(
        default=None, ge=1, le=100, description="Quality sub-score (1-100)"
    )
    valuation_score: Optional[int] = Field(
        default=None, ge=1, le=100, description="Valuation sub-score (1-100)"
    )
    trend_score: Optional[int] = Field(
        default=None, ge=1, le=100, description="Trend sub-score (1-100)"
    )
    risk_score: Optional[int] = Field(
        default=None, ge=1, le=100, description="Risk sub-score (1-100)"
    )
    upside_estimate: Optional[float] = Field(
        default=None, description="Estimated 3-year upside as a percentage return"
    )
    sub_scores: SubScores = Field(description="Individual sub-scores")
    conviction_score: int = Field(
        ge=1, le=100, description="Weighted overall conviction score (1-100)"
    )
    skipped_assessments: list[str] = Field(
        default_factory=list,
        description="Assessments that were skipped due to missing data",
    )
    timestamp: datetime = Field(
        default_factory=_utcnow,
        description="When the analysis was performed",
    )
