"""Property-based tests for RationaleGenerator response validation boundaries.

# Feature: scanner-ai-rationale, Property 2: Response Validation Boundaries

**Validates: Requirements 1.3, 2.5**

Property 2: Response Validation Boundaries
- For ANY string response, the `_validate_response` function SHALL return None
  if the string is empty, contains only whitespace characters, has fewer than 2
  sentences, or has more than 4 sentences. It SHALL return the stripped text if
  and only if the sentence count is between 2 and 4 inclusive and the text is
  non-empty after stripping.
"""

from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from services.rationale_generator import RationaleGenerator, BedrockClient, _count_sentences


# --- Hypothesis Strategies ---

# Generate whitespace-only strings (spaces, tabs, newlines)
whitespace_only_st = st.from_regex(r"^\s+$", fullmatch=True)

# Generate a single sentence ending with punctuation
# Uses uppercase start + word chars + sentence terminator
single_sentence_st = st.from_regex(
    r"[A-Z][a-z]{2,15}( [a-z]{2,10}){1,6}[.!?]",
    fullmatch=True,
)


def _build_multi_sentence(sentences: list[str]) -> str:
    """Join sentences with a single space (standard sentence separation)."""
    return " ".join(sentences)


# Strategy for exactly N sentences (N provided at call site)
def n_sentences_st(n: int) -> st.SearchStrategy[str]:
    """Generate text with exactly n sentences."""
    return st.lists(single_sentence_st, min_size=n, max_size=n).map(_build_multi_sentence)


# Valid responses: 2, 3, or 4 sentences
valid_sentence_count_st = st.integers(min_value=2, max_value=4)

# Invalid low sentence counts: 0 or 1
too_few_sentences_st = st.integers(min_value=1, max_value=1)

# Invalid high sentence counts: 5 or 6
too_many_sentences_st = st.integers(min_value=5, max_value=6)

# Arbitrary ticker symbol for validation calls
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)


# --- Helpers ---

def _make_generator() -> RationaleGenerator:
    """Create a RationaleGenerator with a dummy BedrockClient (not invoked)."""
    # We test _validate_response directly so BedrockClient won't be called.
    # Use object() as a placeholder since we call the private method directly.
    class _StubClient:
        def invoke(self, prompt: str):
            return None

    return RationaleGenerator(bedrock_client=_StubClient())


# --- Property Tests ---


class TestResponseValidationBoundaries:
    """Property 2: Response Validation Boundaries.

    **Validates: Requirements 1.3, 2.5**
    """

    @given(data=st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_empty_string_returns_none(self, data):
        """For an empty string response, _validate_response SHALL return None.

        **Validates: Requirements 2.5**
        """
        generator = _make_generator()
        ticker = data.draw(ticker_st)

        result = generator._validate_response("", ticker)
        assert result is None, (
            "Empty string should cause _validate_response to return None"
        )

    @given(ws=whitespace_only_st, ticker=ticker_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_whitespace_only_returns_none(self, ws: str, ticker: str):
        """For ANY whitespace-only string, _validate_response SHALL return None.

        **Validates: Requirements 2.5**
        """
        generator = _make_generator()

        result = generator._validate_response(ws, ticker)
        assert result is None, (
            f"Whitespace-only string {repr(ws)} should cause "
            "_validate_response to return None"
        )

    @given(n=too_few_sentences_st, data=st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_fewer_than_two_sentences_returns_none(self, n: int, data):
        """For ANY response with fewer than 2 sentences, _validate_response
        SHALL return None.

        **Validates: Requirements 1.3**
        """
        generator = _make_generator()
        text = data.draw(n_sentences_st(n))
        ticker = data.draw(ticker_st)

        # Confirm our generated text actually has fewer than 2 sentences
        count = _count_sentences(text)
        assume(count < 2)

        result = generator._validate_response(text, ticker)
        assert result is None, (
            f"Text with {count} sentence(s) should return None, "
            f"got: {repr(result)}"
        )

    @given(n=too_many_sentences_st, data=st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_more_than_four_sentences_returns_none(self, n: int, data):
        """For ANY response with more than 4 sentences, _validate_response
        SHALL return None.

        **Validates: Requirements 1.3**
        """
        generator = _make_generator()
        text = data.draw(n_sentences_st(n))
        ticker = data.draw(ticker_st)

        # Confirm our generated text actually has more than 4 sentences
        count = _count_sentences(text)
        assume(count > 4)

        result = generator._validate_response(text, ticker)
        assert result is None, (
            f"Text with {count} sentences should return None, "
            f"got: {repr(result)}"
        )

    @given(n=valid_sentence_count_st, data=st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_valid_sentence_count_returns_stripped_text(self, n: int, data):
        """For ANY response with 2-4 sentences, _validate_response SHALL return
        the stripped text.

        **Validates: Requirements 1.3**
        """
        generator = _make_generator()
        text = data.draw(n_sentences_st(n))
        ticker = data.draw(ticker_st)

        # Confirm our generated text has a valid sentence count
        count = _count_sentences(text)
        assume(2 <= count <= 4)

        result = generator._validate_response(text, ticker)
        assert result is not None, (
            f"Text with {count} sentences should return stripped text, "
            f"got None. Text: {repr(text)}"
        )
        assert result == text.strip(), (
            f"Expected stripped text {repr(text.strip())}, got {repr(result)}"
        )

    @given(n=valid_sentence_count_st, data=st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_valid_response_with_surrounding_whitespace_is_stripped(
        self, n: int, data
    ):
        """For ANY valid response with surrounding whitespace, _validate_response
        SHALL return the text with whitespace stripped.

        **Validates: Requirements 1.3, 2.5**
        """
        generator = _make_generator()
        text = data.draw(n_sentences_st(n))
        ticker = data.draw(ticker_st)

        # Confirm our generated text has a valid sentence count
        count = _count_sentences(text)
        assume(2 <= count <= 4)

        # Add surrounding whitespace
        padded = f"  \t{text}\n  "

        result = generator._validate_response(padded, ticker)
        assert result is not None, (
            f"Padded valid text should return stripped text, got None. "
            f"Text: {repr(padded)}"
        )
        assert result == text.strip(), (
            f"Expected stripped text {repr(text.strip())}, got {repr(result)}"
        )

    @given(text=st.text(min_size=0, max_size=200))
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_result_is_none_or_stripped_nonempty_string(self, text: str):
        """For ANY arbitrary text input, _validate_response SHALL return either
        None or a non-empty stripped string (never empty string, never
        unstripped).

        **Validates: Requirements 1.3, 2.5**
        """
        generator = _make_generator()

        result = generator._validate_response(text, "TEST")

        if result is not None:
            # Must be stripped (no leading/trailing whitespace)
            assert result == result.strip(), (
                f"Returned text must be stripped, got: {repr(result)}"
            )
            # Must be non-empty
            assert len(result) > 0, "Returned text must be non-empty"
            # Must have 2-4 sentences
            count = _count_sentences(result)
            assert 2 <= count <= 4, (
                f"Returned text must have 2-4 sentences, got {count}"
            )
