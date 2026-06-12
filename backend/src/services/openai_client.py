"""OpenAI client for generating investment theses and risk narratives.

Falls back to template-based output when the OpenAI API is unavailable or times out.
"""

import logging
from dataclasses import dataclass, field
from typing import Optional

from openai import OpenAI, OpenAIError

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals

logger = logging.getLogger(__name__)

# Timeout for OpenAI API calls (seconds)
OPENAI_TIMEOUT_SECONDS = 30


@dataclass
class PriceHistorySummary:
    """Summary of price history data for thesis generation.

    Provides current price, moving averages, RSI, and volume so the
    thesis can reference specific price-level data alongside fundamentals.

    Attributes:
        current_price: Latest closing price.
        ma50: 50-day moving average (None if insufficient data).
        ma200: 200-day moving average (None if insufficient data).
        rsi: RSI(14) value (None if insufficient data).
        volume: Latest trading volume (None if unavailable).
    """

    current_price: float
    ma50: Optional[float] = None
    ma200: Optional[float] = None
    rsi: Optional[float] = None
    volume: Optional[int] = None


@dataclass
class ThesisResult:
    """Result from AI thesis generation or template fallback.

    Attributes:
        thesis: Investment thesis narrative (100-500 words).
        risks: List of 2-5 distinct risks referencing data points.
        ai_generated: Whether the output was produced by AI (True) or template (False).
        quantitative_data: Dict of quantitative metrics used in the analysis.
    """

    thesis: str
    risks: list[str]
    ai_generated: bool
    quantitative_data: dict


def _extract_quantitative_data(
    analysis: AnalysisResult,
    fundamentals: Fundamentals,
    price_summary: Optional[PriceHistorySummary] = None,
) -> dict:
    """Extract quantitative data values from analysis, fundamentals, and price data.

    Includes price, volume, P/E, moving averages, RSI, and other metrics
    so the user can independently verify claims.
    """
    data: dict = {
        "ticker": analysis.ticker,
        "conviction_score": analysis.conviction_score,
    }

    # Sub-scores
    if analysis.quality_score is not None:
        data["quality_score"] = analysis.quality_score
    if analysis.valuation_score is not None:
        data["valuation_score"] = analysis.valuation_score
    if analysis.trend_score is not None:
        data["trend_score"] = analysis.trend_score
    if analysis.risk_score is not None:
        data["risk_score"] = analysis.risk_score
    if analysis.upside_estimate is not None:
        data["upside_estimate_pct"] = analysis.upside_estimate

    # Price history summary (current price, MAs, RSI, volume)
    if price_summary is not None:
        data["current_price"] = price_summary.current_price
        if price_summary.ma50 is not None:
            data["ma50"] = price_summary.ma50
        if price_summary.ma200 is not None:
            data["ma200"] = price_summary.ma200
        if price_summary.rsi is not None:
            data["rsi"] = price_summary.rsi
        if price_summary.volume is not None:
            data["volume"] = price_summary.volume

    # Fundamentals
    if fundamentals.pe_ratio is not None:
        data["pe_ratio"] = fundamentals.pe_ratio
    if fundamentals.ps_ratio is not None:
        data["ps_ratio"] = fundamentals.ps_ratio
    if fundamentals.dividend_yield is not None:
        data["dividend_yield"] = fundamentals.dividend_yield
    if fundamentals.market_cap is not None:
        data["market_cap"] = fundamentals.market_cap
        if fundamentals.market_cap_currency:
            data["market_cap_currency"] = fundamentals.market_cap_currency
    if fundamentals.revenue_growth_3y is not None:
        data["revenue_growth_3y"] = fundamentals.revenue_growth_3y
    if fundamentals.net_profit_margin is not None:
        data["net_profit_margin"] = fundamentals.net_profit_margin
    if fundamentals.return_on_equity is not None:
        data["return_on_equity"] = fundamentals.return_on_equity
    if fundamentals.pe_5y_avg is not None:
        data["pe_5y_avg"] = fundamentals.pe_5y_avg
    if fundamentals.ps_5y_avg is not None:
        data["ps_5y_avg"] = fundamentals.ps_5y_avg
    if fundamentals.sector is not None:
        data["sector"] = fundamentals.sector

    return data


def _build_prompt(
    analysis: AnalysisResult,
    fundamentals: Fundamentals,
    price_summary: Optional[PriceHistorySummary] = None,
) -> str:
    """Build the OpenAI prompt from analysis, fundamentals, and price data."""
    prompt = f"""You are a professional investment analyst. Generate an investment thesis for {analysis.ticker}.

QUANTITATIVE DATA:
- Conviction Score: {analysis.conviction_score}/100
"""
    if analysis.quality_score is not None:
        prompt += f"- Quality Score: {analysis.quality_score}/100\n"
    if analysis.valuation_score is not None:
        prompt += f"- Valuation Score: {analysis.valuation_score}/100\n"
    if analysis.trend_score is not None:
        prompt += f"- Trend Score: {analysis.trend_score}/100\n"
    if analysis.risk_score is not None:
        prompt += f"- Risk Score: {analysis.risk_score}/100\n"
    if analysis.upside_estimate is not None:
        prompt += f"- 3-Year Upside Estimate: {analysis.upside_estimate:.1f}%\n"

    # Price history summary
    if price_summary is not None:
        prompt += f"- Current Price: {price_summary.current_price:.2f}\n"
        if price_summary.ma50 is not None:
            prompt += f"- 50-Day Moving Average (MA50): {price_summary.ma50:.2f}\n"
        if price_summary.ma200 is not None:
            prompt += f"- 200-Day Moving Average (MA200): {price_summary.ma200:.2f}\n"
        if price_summary.rsi is not None:
            prompt += f"- RSI(14): {price_summary.rsi:.1f}\n"
        if price_summary.volume is not None:
            prompt += f"- Latest Volume: {price_summary.volume:,}\n"

    if fundamentals.pe_ratio is not None:
        prompt += f"- P/E Ratio: {fundamentals.pe_ratio:.2f}"
        if fundamentals.pe_5y_avg is not None:
            prompt += f" (5-year avg: {fundamentals.pe_5y_avg:.2f})"
        prompt += "\n"
    if fundamentals.ps_ratio is not None:
        prompt += f"- P/S Ratio: {fundamentals.ps_ratio:.2f}"
        if fundamentals.ps_5y_avg is not None:
            prompt += f" (5-year avg: {fundamentals.ps_5y_avg:.2f})"
        prompt += "\n"
    if fundamentals.dividend_yield is not None:
        prompt += f"- Dividend Yield: {fundamentals.dividend_yield * 100:.2f}%\n"
    if fundamentals.market_cap is not None:
        currency = fundamentals.market_cap_currency or "USD"
        prompt += f"- Market Cap: {currency} {fundamentals.market_cap:,.0f}\n"
    if fundamentals.revenue_growth_3y is not None:
        prompt += f"- Revenue Growth (3Y): {fundamentals.revenue_growth_3y * 100:.1f}%\n"
    if fundamentals.net_profit_margin is not None:
        prompt += f"- Net Profit Margin: {fundamentals.net_profit_margin * 100:.1f}%\n"
    if fundamentals.return_on_equity is not None:
        prompt += f"- Return on Equity: {fundamentals.return_on_equity * 100:.1f}%\n"
    if fundamentals.sector:
        prompt += f"- Sector: {fundamentals.sector}\n"

    if analysis.skipped_assessments:
        prompt += f"\nNote: The following assessments were unavailable: {', '.join(analysis.skipped_assessments)}\n"

    prompt += """
INSTRUCTIONS:
1. Write an investment thesis between 100 and 500 words.
2. Include a summary statement, supporting data points from the metrics above, and a directional conclusion (buy, hold, or sell).
3. Reference the specific quantitative values in your narrative.
4. Then list 2 to 5 distinct risks, each referencing at least one data point from the metrics above.

FORMAT YOUR RESPONSE EXACTLY AS:
THESIS:
[Your thesis here]

RISKS:
- [Risk 1]
- [Risk 2]
- [Risk 3 if applicable]
- [Risk 4 if applicable]
- [Risk 5 if applicable]
"""
    return prompt


def _parse_ai_response(response_text: str) -> tuple[str, list[str]]:
    """Parse the AI response into thesis and risks.

    Returns:
        Tuple of (thesis_text, list_of_risks).
    """
    thesis = ""
    risks: list[str] = []

    # Split on RISKS: marker
    parts = response_text.split("RISKS:")
    if len(parts) >= 2:
        thesis_part = parts[0]
        risks_part = parts[1]

        # Extract thesis (remove the THESIS: prefix if present)
        thesis = thesis_part.replace("THESIS:", "").strip()

        # Extract risks (lines starting with -)
        for line in risks_part.strip().split("\n"):
            line = line.strip()
            if line.startswith("- "):
                risks.append(line[2:].strip())
            elif line.startswith("-"):
                risks.append(line[1:].strip())
    else:
        # Fallback: treat entire response as thesis
        thesis = response_text.replace("THESIS:", "").strip()

    # Ensure we have at least 2 risks (pad if needed)
    if len(risks) < 2:
        risks = risks or []
        # We'll let the caller handle insufficient risks by falling back

    # Cap at 5 risks
    risks = risks[:5]

    return thesis, risks


def _generate_template_thesis(
    analysis: AnalysisResult,
    fundamentals: Fundamentals,
    price_summary: Optional[PriceHistorySummary] = None,
) -> tuple[str, list[str]]:
    """Generate template-based thesis and risks from quantitative data.

    Used as fallback when OpenAI is unavailable.
    """
    ticker = analysis.ticker
    conviction = analysis.conviction_score

    # Determine directional conclusion
    if conviction >= 70:
        direction = "buy"
        direction_text = "a buying opportunity"
    elif conviction >= 40:
        direction = "hold"
        direction_text = "a hold position"
    else:
        direction = "sell"
        direction_text = "a potential sell candidate"

    # Build summary
    summary_parts = [
        f"Based on quantitative analysis, {ticker} presents {direction_text} "
        f"with a conviction score of {conviction}/100."
    ]

    # Add price history context
    if price_summary is not None:
        price_detail = f"The current price is {price_summary.current_price:.2f}"
        if price_summary.ma50 is not None:
            price_detail += f" with the 50-day moving average at {price_summary.ma50:.2f}"
        if price_summary.ma200 is not None:
            price_detail += f" and the 200-day moving average at {price_summary.ma200:.2f}"
        price_detail += "."
        summary_parts.append(price_detail)

        if price_summary.rsi is not None:
            if price_summary.rsi > 70:
                rsi_text = "overbought"
            elif price_summary.rsi < 30:
                rsi_text = "oversold"
            else:
                rsi_text = "neutral"
            summary_parts.append(
                f"The RSI(14) reads {price_summary.rsi:.1f}, indicating {rsi_text} conditions."
            )

        if price_summary.volume is not None:
            summary_parts.append(
                f"Latest trading volume stands at {price_summary.volume:,} shares."
            )

    # Add quality context
    if analysis.quality_score is not None:
        if analysis.quality_score >= 70:
            quality_text = "strong"
        elif analysis.quality_score >= 40:
            quality_text = "moderate"
        else:
            quality_text = "weak"
        summary_parts.append(
            f"Business quality is {quality_text} with a score of {analysis.quality_score}/100"
        )
        if fundamentals.revenue_growth_3y is not None:
            summary_parts[-1] += (
                f", supported by 3-year revenue growth of "
                f"{fundamentals.revenue_growth_3y * 100:.1f}%"
            )
        if fundamentals.net_profit_margin is not None:
            summary_parts[-1] += (
                f" and net profit margin of {fundamentals.net_profit_margin * 100:.1f}%"
            )
        if fundamentals.return_on_equity is not None:
            summary_parts[-1] += (
                f" with return on equity at {fundamentals.return_on_equity * 100:.1f}%"
            )
        summary_parts[-1] += "."

    # Add valuation context
    if analysis.valuation_score is not None:
        if analysis.valuation_score >= 70:
            val_text = "attractively valued"
        elif analysis.valuation_score >= 40:
            val_text = "fairly valued"
        else:
            val_text = "potentially overvalued"
        val_detail = f"The stock appears {val_text} (valuation score: {analysis.valuation_score}/100)"
        if fundamentals.pe_ratio is not None:
            val_detail += f" with a current P/E ratio of {fundamentals.pe_ratio:.2f}"
            if fundamentals.pe_5y_avg is not None:
                val_detail += f" compared to its 5-year average of {fundamentals.pe_5y_avg:.2f}"
        if fundamentals.ps_ratio is not None:
            val_detail += f" and P/S ratio of {fundamentals.ps_ratio:.2f}"
        val_detail += "."
        summary_parts.append(val_detail)

    # Add trend context
    if analysis.trend_score is not None:
        if analysis.trend_score >= 70:
            trend_text = "bullish"
        elif analysis.trend_score >= 40:
            trend_text = "neutral"
        else:
            trend_text = "bearish"
        summary_parts.append(
            f"Price trend indicators are {trend_text} (trend score: {analysis.trend_score}/100)."
        )

    # Add risk context
    if analysis.risk_score is not None:
        if analysis.risk_score >= 70:
            risk_text = "low historical drawdown risk"
        elif analysis.risk_score >= 40:
            risk_text = "moderate historical drawdown risk"
        else:
            risk_text = "elevated historical drawdown risk"
        summary_parts.append(
            f"The security shows {risk_text} (risk score: {analysis.risk_score}/100)."
        )

    # Add upside estimate
    if analysis.upside_estimate is not None:
        summary_parts.append(
            f"The estimated 3-year upside potential is {analysis.upside_estimate:.1f}%."
        )

    # Add market cap and sector
    if fundamentals.market_cap is not None:
        currency = fundamentals.market_cap_currency or "USD"
        summary_parts.append(
            f"Market capitalisation stands at {currency} {fundamentals.market_cap:,.0f}."
        )
    if fundamentals.sector:
        summary_parts.append(f"The company operates in the {fundamentals.sector} sector.")

    # Directional conclusion
    summary_parts.append(
        f"In conclusion, the quantitative evidence supports a {direction} stance on {ticker} "
        f"at the current conviction level of {conviction}/100."
    )

    # Note about skipped assessments
    if analysis.skipped_assessments:
        summary_parts.append(
            f"Note: the following assessments were unavailable due to missing data: "
            f"{', '.join(analysis.skipped_assessments)}."
        )

    thesis = " ".join(summary_parts)

    # Generate risks from available data
    risks: list[str] = []

    if analysis.valuation_score is not None and analysis.valuation_score < 50:
        pe_info = ""
        if fundamentals.pe_ratio is not None:
            pe_info = f" (current P/E: {fundamentals.pe_ratio:.2f})"
        risks.append(
            f"Valuation risk: the stock may be overvalued relative to fundamentals{pe_info}"
        )

    if analysis.risk_score is not None and analysis.risk_score < 50:
        risks.append(
            f"Drawdown risk: historical data shows significant drawdown potential "
            f"(risk score: {analysis.risk_score}/100)"
        )

    if analysis.trend_score is not None and analysis.trend_score < 50:
        risks.append(
            f"Trend risk: technical indicators suggest bearish momentum "
            f"(trend score: {analysis.trend_score}/100)"
        )

    if analysis.quality_score is not None and analysis.quality_score < 50:
        margin_info = ""
        if fundamentals.net_profit_margin is not None:
            margin_info = f" with net margin at {fundamentals.net_profit_margin * 100:.1f}%"
        risks.append(
            f"Quality risk: business fundamentals show weakness{margin_info} "
            f"(quality score: {analysis.quality_score}/100)"
        )

    if fundamentals.dividend_yield is not None and fundamentals.dividend_yield < 0.01:
        risks.append(
            f"Income risk: low dividend yield of {fundamentals.dividend_yield * 100:.2f}% "
            f"provides limited downside protection"
        )

    # Price-based risks
    if price_summary is not None:
        if price_summary.rsi is not None and price_summary.rsi > 70:
            risks.append(
                f"Momentum risk: RSI(14) at {price_summary.rsi:.1f} indicates "
                f"overbought conditions, increasing probability of a pullback"
            )
        if (
            price_summary.ma200 is not None
            and price_summary.current_price < price_summary.ma200
        ):
            risks.append(
                f"Trend risk: current price ({price_summary.current_price:.2f}) is "
                f"below the 200-day moving average ({price_summary.ma200:.2f}), "
                f"suggesting a bearish long-term trend"
            )

    # Ensure at least 2 risks
    if len(risks) < 2:
        risks.append(
            f"Market risk: general market conditions could affect the "
            f"{'sector' if fundamentals.sector else 'security'} regardless of fundamentals"
        )
    if len(risks) < 2:
        risks.append(
            f"Data risk: conviction score of {conviction}/100 relies on available "
            f"data which may be incomplete or stale"
        )

    # Cap at 5 risks
    risks = risks[:5]

    return thesis, risks


class OpenAIClient:
    """Client for generating investment theses using OpenAI.

    Falls back to template-based output when OpenAI is unavailable or times out.

    Args:
        api_key: OpenAI API key. If None, always uses template fallback.
        model: OpenAI model to use (default: gpt-4o-mini).
        timeout: Request timeout in seconds (default: 30).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-4o-mini",
        timeout: int = OPENAI_TIMEOUT_SECONDS,
    ):
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._client: Optional[OpenAI] = None

        if api_key:
            self._client = OpenAI(api_key=api_key, timeout=timeout)

    def generate_thesis(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: Optional[PriceHistorySummary] = None,
    ) -> ThesisResult:
        """Generate an investment thesis with risks.

        Attempts to use OpenAI for AI-generated content. On failure or timeout,
        falls back to template-based output populated with quantitative data.

        Args:
            analysis: Completed analysis result with sub-scores and conviction.
            fundamentals: Fundamental data for the security.
            price_summary: Optional price history summary (current price, MAs, RSI, volume).

        Returns:
            ThesisResult with thesis, risks, ai_generated flag, and quantitative data.
        """
        quantitative_data = _extract_quantitative_data(
            analysis, fundamentals, price_summary
        )

        # Try AI generation if client is available
        if self._client is not None:
            try:
                thesis, risks = self._generate_with_ai(
                    analysis, fundamentals, price_summary
                )
                # Validate response quality
                if thesis and len(risks) >= 2:
                    return ThesisResult(
                        thesis=thesis,
                        risks=risks,
                        ai_generated=True,
                        quantitative_data=quantitative_data,
                    )
                else:
                    logger.warning(
                        "AI response for %s had insufficient content "
                        "(thesis_len=%d, risks=%d), falling back to template",
                        analysis.ticker,
                        len(thesis),
                        len(risks),
                    )
            except Exception as e:
                logger.warning(
                    "OpenAI API error for %s: %s. Falling back to template.",
                    analysis.ticker,
                    str(e),
                )

        # Fallback to template
        thesis, risks = _generate_template_thesis(analysis, fundamentals, price_summary)
        return ThesisResult(
            thesis=thesis,
            risks=risks,
            ai_generated=False,
            quantitative_data=quantitative_data,
        )

    def _generate_with_ai(
        self,
        analysis: AnalysisResult,
        fundamentals: Fundamentals,
        price_summary: Optional[PriceHistorySummary] = None,
    ) -> tuple[str, list[str]]:
        """Call OpenAI API to generate thesis and risks.

        Raises:
            OpenAIError: If the API call fails.
            TimeoutError: If the API call exceeds the timeout.
        """
        prompt = _build_prompt(analysis, fundamentals, price_summary)

        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional investment analyst. "
                        "Generate clear, data-driven investment theses. "
                        "Always reference specific quantitative values in your analysis."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.7,
            max_tokens=1500,
        )

        content = response.choices[0].message.content or ""
        thesis, risks = _parse_ai_response(content)

        return thesis, risks
