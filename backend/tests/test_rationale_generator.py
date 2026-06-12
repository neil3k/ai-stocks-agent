"""Unit tests for the RationaleGenerator service.

Requirements: 1.1, 1.2, 1.3, 2.1, 2.3, 2.5
"""

import json
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

from src.services.rationale_generator import (
    BedrockClient,
    RationaleGenerator,
    ScreeningContext,
    _count_sentences,
    DEFAULT_MODEL_ID,
    MAX_TOKENS,
)


# ---------------------------------------------------------------------------
# Tests for _count_sentences
# ---------------------------------------------------------------------------


class TestCountSentences:
    """Tests for the module-level _count_sentences helper."""

    def test_two_sentences(self):
        """Two simple sentences separated by period and space."""
        assert _count_sentences("One. Two.") == 2

    def test_three_sentences(self):
        """Three simple sentences."""
        assert _count_sentences("One. Two. Three.") == 3

    def test_abbreviation_us(self):
        """Abbreviation like 'U.S.' should not split into multiple sentences."""
        # "U.S. stocks rose." is one sentence because 'U.S.' is followed by
        # a lowercase letter (the regex requires uppercase after period+space).
        assert _count_sentences("U.S. stocks rose.") == 1

    def test_abbreviation_followed_by_new_sentence(self):
        """Abbreviation at end of sentence followed by a new sentence."""
        text = "U.S. stocks rose sharply. Investors were optimistic."
        assert _count_sentences(text) == 2

    def test_single_sentence(self):
        """A single sentence should count as 1."""
        assert _count_sentences("This is one sentence.") == 1

    def test_four_sentences(self):
        """Four sentences should count as 4."""
        text = "First. Second. Third. Fourth."
        assert _count_sentences(text) == 4

    def test_question_mark_terminator(self):
        """Question marks should also delimit sentences."""
        text = "Is this working? Yes it is."
        assert _count_sentences(text) == 2

    def test_exclamation_mark_terminator(self):
        """Exclamation marks should also delimit sentences."""
        text = "Great result! The stock surged."
        assert _count_sentences(text) == 2

    def test_whitespace_only(self):
        """Whitespace-only text should count as 0 sentences."""
        assert _count_sentences("   ") == 0

    def test_empty_string(self):
        """Empty string should count as 0 sentences."""
        assert _count_sentences("") == 0

    def test_inc_abbreviation(self):
        """'Inc.' mid-sentence should not cause a split when followed by lowercase."""
        text = "Apple Inc. reported strong earnings. Revenue grew significantly."
        assert _count_sentences(text) == 2


# ---------------------------------------------------------------------------
# Tests for BedrockClient.invoke
# ---------------------------------------------------------------------------


class TestBedrockClientInvoke:
    """Tests for BedrockClient.invoke with mocked boto3."""

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_model_called_with_correct_structure(self, mock_boto3_client):
        """Verify invoke_model is called with correct model ID, content type, and body."""
        # Set up mock response
        response_body = {
            "content": [{"type": "text", "text": "Test rationale response."}]
        }
        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.return_value = {
            "body": BytesIO(json.dumps(response_body).encode("utf-8"))
        }

        client = BedrockClient(model_id="test-model", timeout_seconds=5)
        result = client.invoke("Test prompt")

        # Verify invoke_model was called
        mock_client.invoke_model.assert_called_once()
        call_kwargs = mock_client.invoke_model.call_args[1]

        assert call_kwargs["modelId"] == "test-model"
        assert call_kwargs["contentType"] == "application/json"
        assert call_kwargs["accept"] == "application/json"

        # Verify body structure
        body = json.loads(call_kwargs["body"])
        assert body["anthropic_version"] == "bedrock-2023-05-31"
        assert body["max_tokens"] == MAX_TOKENS
        assert body["temperature"] == 0.3
        assert body["messages"] == [{"role": "user", "content": "Test prompt"}]

        # Verify result
        assert result == "Test rationale response."

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_returns_none_on_client_error(self, mock_boto3_client):
        """Verify invoke returns None when boto3 raises ClientError."""
        from botocore.exceptions import ClientError

        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.side_effect = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
            "InvokeModel",
        )

        client = BedrockClient()
        result = client.invoke("Test prompt")

        assert result is None

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_returns_none_on_generic_exception(self, mock_boto3_client):
        """Verify invoke returns None on unexpected exceptions."""
        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.side_effect = ConnectionError("Network error")

        client = BedrockClient()
        result = client.invoke("Test prompt")

        assert result is None

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_returns_none_when_content_empty(self, mock_boto3_client):
        """Verify invoke returns None when response has no content."""
        response_body = {"content": []}
        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.return_value = {
            "body": BytesIO(json.dumps(response_body).encode("utf-8"))
        }

        client = BedrockClient()
        result = client.invoke("Test prompt")

        assert result is None

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_returns_none_when_content_type_not_text(self, mock_boto3_client):
        """Verify invoke returns None when content type is not 'text'."""
        response_body = {"content": [{"type": "image", "data": "base64..."}]}
        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.return_value = {
            "body": BytesIO(json.dumps(response_body).encode("utf-8"))
        }

        client = BedrockClient()
        result = client.invoke("Test prompt")

        assert result is None

    @patch("src.services.rationale_generator.boto3.client")
    def test_invoke_uses_default_model_id(self, mock_boto3_client):
        """Verify default model ID is used when none specified."""
        response_body = {
            "content": [{"type": "text", "text": "Response."}]
        }
        mock_client = MagicMock()
        mock_boto3_client.return_value = mock_client
        mock_client.invoke_model.return_value = {
            "body": BytesIO(json.dumps(response_body).encode("utf-8"))
        }

        client = BedrockClient()
        client.invoke("Test prompt")

        call_kwargs = mock_client.invoke_model.call_args[1]
        assert call_kwargs["modelId"] == DEFAULT_MODEL_ID


# ---------------------------------------------------------------------------
# Tests for RationaleGenerator.generate_rationale
# ---------------------------------------------------------------------------


class TestGenerateRationale:
    """Tests for RationaleGenerator.generate_rationale end-to-end with mocked BedrockClient."""

    def _make_context(self, ticker: str = "AAPL") -> ScreeningContext:
        """Helper to create a standard ScreeningContext for tests."""
        return ScreeningContext(
            ticker=ticker,
            criteria_met=["market_cap", "volume", "price_movement"],
            market_cap=3_100_000_000_000.0,
            market_cap_currency="USD",
            avg_daily_volume=22_500_000.0,
            price_change_pct=8.3,
            price_period_days=10,
            sector="Technology",
        )

    def test_success_path_returns_valid_rationale(self):
        """When Bedrock returns a valid 2-4 sentence response, generate_rationale returns it."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = (
            "AAPL was flagged due to its substantial market capitalisation of "
            "USD 3.1T exceeding the $10B threshold. The stock has risen 8.3% "
            "over the past 10 days, triggering the price movement filter."
        )

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is not None
        assert "AAPL" in result or "market" in result.lower()
        mock_bedrock.invoke.assert_called_once()

    def test_success_path_strips_whitespace(self):
        """Rationale text should be stripped of leading/trailing whitespace."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = (
            "  First sentence here. Second sentence here.  "
        )

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is not None
        assert not result.startswith(" ")
        assert not result.endswith(" ")

    def test_returns_none_when_bedrock_returns_none(self):
        """When BedrockClient.invoke returns None (failure), generate_rationale returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = None

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_returns_none_when_response_is_empty(self):
        """When Bedrock returns an empty string, generate_rationale returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = ""

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_returns_none_when_response_is_whitespace_only(self):
        """When Bedrock returns whitespace-only text, generate_rationale returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "   \n\t  "

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_returns_none_when_response_has_one_sentence(self):
        """When response has fewer than 2 sentences, returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "Only one sentence here."

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_returns_none_when_response_has_five_sentences(self):
        """When response has more than 4 sentences, returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = (
            "First sentence. Second sentence. Third sentence. "
            "Fourth sentence. Fifth sentence."
        )

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_returns_none_when_bedrock_raises_exception(self):
        """When BedrockClient.invoke raises an exception, generate_rationale returns None."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.side_effect = RuntimeError("Unexpected error")

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is None

    def test_prompt_includes_ticker_symbol(self):
        """The prompt sent to Bedrock should contain the ticker symbol."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "Valid response one. Valid response two."

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context("MSFT")
        generator.generate_rationale(context)

        prompt = mock_bedrock.invoke.call_args[0][0]
        assert "MSFT" in prompt

    def test_prompt_includes_all_criteria(self):
        """The prompt sent to Bedrock should contain all criteria_met entries."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "Valid response one. Valid response two."

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        generator.generate_rationale(context)

        prompt = mock_bedrock.invoke.call_args[0][0]
        assert "market_cap" in prompt
        assert "volume" in prompt
        assert "price_movement" in prompt

    def test_prompt_includes_measured_values(self):
        """The prompt should include all non-None measured values."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "Valid response one. Valid response two."

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        generator.generate_rationale(context)

        prompt = mock_bedrock.invoke.call_args[0][0]
        # Market cap value
        assert "3,100,000,000,000" in prompt
        assert "USD" in prompt
        # Volume
        assert "22,500,000" in prompt
        # Price change
        assert "+8.3%" in prompt
        assert "10 days" in prompt
        # Sector
        assert "Technology" in prompt

    def test_accepts_two_sentence_response(self):
        """A 2-sentence response (minimum valid) should be accepted."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = (
            "The stock passed market cap and volume filters. "
            "Price momentum is strong over 10 days."
        )

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is not None

    def test_accepts_four_sentence_response(self):
        """A 4-sentence response (maximum valid) should be accepted."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = (
            "First point about the stock. Second point about volume. "
            "Third point about price. Fourth point about sector."
        )

        generator = RationaleGenerator(mock_bedrock)
        context = self._make_context()
        result = generator.generate_rationale(context)

        assert result is not None

    def test_context_with_no_optional_fields(self):
        """generate_rationale works with a minimal context (only required fields)."""
        mock_bedrock = MagicMock()
        mock_bedrock.invoke.return_value = "Minimal context response. It still works."

        generator = RationaleGenerator(mock_bedrock)
        context = ScreeningContext(
            ticker="XYZ",
            criteria_met=["some_criterion"],
        )
        result = generator.generate_rationale(context)

        assert result is not None
        prompt = mock_bedrock.invoke.call_args[0][0]
        assert "XYZ" in prompt
        assert "some_criterion" in prompt
