"""AI rationale generation for scanner-discovered tickers."""

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Optional

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Per-request timeout for Bedrock invocations (seconds)
BEDROCK_TIMEOUT_SECONDS = 3

# Claude model ID on Amazon Bedrock
DEFAULT_MODEL_ID = "anthropic.claude-3-haiku-20240307"

# Max tokens for rationale response (short output)
MAX_TOKENS = 200


@dataclass
class ScreeningContext:
    """Data payload describing why a ticker passed screening.

    Attributes:
        ticker: The ticker symbol that passed screening.
        criteria_met: List of criteria names that the ticker satisfied.
        market_cap: Market capitalisation value (None if not a criterion).
        market_cap_currency: Currency of market_cap ("USD" or "GBP").
        avg_daily_volume: Average daily trading volume (None if not a criterion).
        price_change_pct: Price change percentage over the lookback period.
        price_period_days: Number of days for the price lookback period.
        sector: Sector name (None if sector filtering is disabled).
    """

    ticker: str
    criteria_met: list[str]
    market_cap: Optional[float] = None
    market_cap_currency: Optional[str] = None
    avg_daily_volume: Optional[float] = None
    price_change_pct: Optional[float] = None
    price_period_days: Optional[int] = None
    sector: Optional[str] = None


class BedrockClient:
    """Thin wrapper around the Bedrock runtime client.

    Uses IAM credentials from the Lambda execution role.
    No additional API keys required.

    Args:
        model_id: Bedrock model identifier (default: Claude 3 Haiku).
        timeout_seconds: Per-request read timeout.
        region_name: AWS region for Bedrock (None uses default).
    """

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL_ID,
        timeout_seconds: int = BEDROCK_TIMEOUT_SECONDS,
        region_name: Optional[str] = None,
    ):
        self._model_id = model_id
        self._timeout_seconds = timeout_seconds
        config = Config(
            read_timeout=timeout_seconds,
            connect_timeout=2,
            retries={"max_attempts": 0},  # No retries — fail fast
        )
        kwargs: dict = {"config": config}
        if region_name:
            kwargs["region_name"] = region_name
        self._client = boto3.client("bedrock-runtime", **kwargs)

    def invoke(self, prompt: str) -> Optional[str]:
        """Invoke Claude via Bedrock InvokeModel API.

        Args:
            prompt: The user prompt to send to Claude.

        Returns:
            Response text from Claude, or None on any failure.

        Raises:
            No exceptions — all errors are caught and logged.
        """
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": MAX_TOKENS,
            "temperature": 0.3,
            "messages": [
                {"role": "user", "content": prompt}
            ],
        })

        try:
            response = self._client.invoke_model(
                modelId=self._model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            response_body = json.loads(response["body"].read())
            content = response_body.get("content", [])
            if content and content[0].get("type") == "text":
                return content[0].get("text")
            return None
        except (ClientError, Exception) as e:
            logger.warning("Bedrock invocation failed: %s", str(e))
            return None


class RationaleGenerator:
    """Generates AI rationale for scanner-discovered tickers.

    Orchestrates prompt building, Bedrock invocation, and response
    validation. Returns None on any failure without raising.

    Args:
        bedrock_client: BedrockClient instance for model invocation.
    """

    def __init__(self, bedrock_client: BedrockClient):
        self._bedrock_client = bedrock_client

    def generate_rationale(self, context: ScreeningContext) -> Optional[str]:
        """Generate a screening rationale for a ticker.

        Builds a prompt from the screening context, invokes Bedrock,
        and validates the response (2-4 sentences, non-empty).

        Args:
            context: ScreeningContext with ticker and criteria data.

        Returns:
            Rationale text (2-4 sentences) or None on failure.
        """
        try:
            prompt = self._build_prompt(context)
            response = self._bedrock_client.invoke(prompt)

            if response is None:
                logger.warning(
                    "Bedrock returned no response for %s", context.ticker
                )
                return None

            rationale = self._validate_response(response, context.ticker)
            return rationale

        except Exception as e:
            logger.warning(
                "Rationale generation failed for %s: %s",
                context.ticker,
                type(e).__name__,
            )
            return None

    def _build_prompt(self, context: ScreeningContext) -> str:
        """Build the Bedrock prompt from screening context.

        The prompt includes all screening criteria that passed and
        their measured values.
        """
        prompt = (
            f"You are a stock screening assistant. A market scanner flagged "
            f"the ticker {context.ticker} because it passed the following "
            f"screening criteria.\n\n"
            f"SCREENING CRITERIA MET:\n"
        )

        for criterion in context.criteria_met:
            prompt += f"- {criterion}\n"

        prompt += "\nMEASURED VALUES:\n"

        if context.market_cap is not None:
            currency = context.market_cap_currency or "USD"
            prompt += f"- Market Capitalisation: {currency} {context.market_cap:,.0f}\n"

        if context.avg_daily_volume is not None:
            prompt += f"- Average Daily Volume: {context.avg_daily_volume:,.0f}\n"

        if context.price_change_pct is not None:
            period = context.price_period_days or 10
            prompt += (
                f"- Price Change: {context.price_change_pct:+.1f}% "
                f"over {period} days\n"
            )

        if context.sector is not None:
            prompt += f"- Sector: {context.sector}\n"

        prompt += (
            "\nINSTRUCTIONS:\n"
            "Write a brief explanation (2 to 4 sentences) of why this ticker "
            "was flagged by the screening criteria. Reference the specific "
            "measured values. Write in plain English suitable for at-a-glance "
            "reading on an investment dashboard. Do not include disclaimers "
            "or caveats.\n"
        )

        return prompt

    def _validate_response(
        self, response: str, ticker: str
    ) -> Optional[str]:
        """Validate the Bedrock response.

        Checks:
        - Not empty or whitespace-only
        - Between 2 and 4 sentences

        Returns validated text or None.
        """
        if not response or not response.strip():
            logger.warning(
                "Empty/whitespace response for %s, treating as failure",
                ticker,
            )
            return None

        text = response.strip()
        sentence_count = _count_sentences(text)

        if sentence_count < 2 or sentence_count > 4:
            logger.warning(
                "Response for %s has %d sentences (expected 2-4), "
                "treating as failure",
                ticker,
                sentence_count,
            )
            return None

        return text


def _count_sentences(text: str) -> int:
    """Count sentences in text using period/exclamation/question terminators.

    A sentence ends with '.', '!', or '?' followed by whitespace or end of string.
    Handles common abbreviations (e.g., "U.S.", "Inc.") by requiring the
    terminator to be followed by a space and uppercase letter or end of string.
    """
    # Split on sentence-ending punctuation followed by space+uppercase or end
    # This is a simplified heuristic suitable for short AI-generated text
    sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z])', text.strip())
    # Filter out empty strings
    return len([s for s in sentences if s.strip()])
