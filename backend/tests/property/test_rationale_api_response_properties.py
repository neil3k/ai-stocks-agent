# Feature: scanner-ai-rationale, Property 6: API Response Includes Rationale Field
"""Property-based tests for scanner history API response rationale handling.

**Validates: Requirements 4.3**

Property 6: API Response Includes Rationale Field
- For ANY addition record returned by GET /scanner/history, the JSON response
  object SHALL include an `ai_rationale` key whose value is either a non-empty
  string or null.
- The `ai_rationale` field SHALL NOT appear on removal records.
"""

from datetime import datetime, timezone

from hypothesis import given, settings
from hypothesis import strategies as st

from src.handlers.api_scanner_history import format_history_record
from src.models.scanner import DiscoveryRecord, HistoryAction


# --- Hypothesis Strategies ---

# Strategy for ticker symbols (1-5 uppercase letters)
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)

# Strategy for user IDs
user_id_st = st.from_regex(r"user_[a-z0-9]{4,10}", fullmatch=True)

# Strategy for record IDs
record_id_st = st.from_regex(r"rec_[a-z0-9]{8,16}", fullmatch=True)

# Strategy for conviction scores
conviction_score_st = st.one_of(st.none(), st.integers(min_value=0, max_value=100))

# Strategy for consecutive counts (used in removal records)
consecutive_count_st = st.one_of(st.none(), st.integers(min_value=1, max_value=20))

# Strategy for removal reasons
removal_reason_st = st.sampled_from(["auto-removal", "user-initiated"])

# Strategy for TTL expiration timestamps
expires_at_st = st.integers(
    min_value=int(datetime(2024, 6, 1, tzinfo=timezone.utc).timestamp()),
    max_value=int(datetime(2026, 12, 31, tzinfo=timezone.utc).timestamp()),
)

# Strategy for timestamps
timestamp_st = st.datetimes(
    min_value=datetime(2024, 1, 1),
    max_value=datetime(2025, 12, 31),
    timezones=st.just(timezone.utc),
)

# Strategy for non-empty criteria_met lists (additions always have criteria)
criteria_met_st = st.lists(
    st.sampled_from([
        "market_cap",
        "volume",
        "price_movement",
        "sector",
        "price_drop",
        "price_gain",
    ]),
    min_size=1,
    max_size=6,
    unique=True,
)

# Strategy for ai_rationale: either None or a valid rationale string
rationale_text_st = st.one_of(
    st.none(),
    st.text(
        alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z")),
        min_size=10,
        max_size=300,
    ),
)


# --- Composite Strategies ---


@st.composite
def addition_record_st(draw):
    """Generate a valid DiscoveryRecord with action='added'."""
    return DiscoveryRecord(
        record_id=draw(record_id_st),
        user_id=draw(user_id_st),
        ticker=draw(ticker_st),
        action=HistoryAction.ADDED,
        timestamp=draw(timestamp_st),
        conviction_score=draw(st.integers(min_value=0, max_value=100)),
        criteria_met=draw(criteria_met_st),
        reason="scanner-add",
        ai_rationale=draw(rationale_text_st),
        expires_at=draw(expires_at_st),
    )


@st.composite
def removal_record_st(draw):
    """Generate a valid DiscoveryRecord with action='removed'."""
    return DiscoveryRecord(
        record_id=draw(record_id_st),
        user_id=draw(user_id_st),
        ticker=draw(ticker_st),
        action=HistoryAction.REMOVED,
        timestamp=draw(timestamp_st),
        conviction_score=draw(conviction_score_st),
        criteria_met=[],
        consecutive_count=draw(consecutive_count_st),
        reason=draw(removal_reason_st),
        ai_rationale=None,
        expires_at=draw(expires_at_st),
    )


@st.composite
def mixed_records_st(draw):
    """Generate a mixed list of addition and removal records."""
    additions = draw(st.lists(addition_record_st(), min_size=1, max_size=5))
    removals = draw(st.lists(removal_record_st(), min_size=1, max_size=5))
    records = additions + removals
    # Shuffle for realistic ordering
    draw(st.randoms()).shuffle(records)
    return records


# --- Property 6 Tests ---


class TestAPIResponseIncludesRationaleField:
    """Property 6: API Response Includes Rationale Field.

    **Validates: Requirements 4.3**
    """

    @given(record=addition_record_st())
    @settings(max_examples=100)
    def test_addition_record_response_includes_ai_rationale_key(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY addition record in the API response, the `ai_rationale` key
        SHALL be present in the formatted response dictionary.

        **Validates: Requirements 4.3**
        """
        response = format_history_record(record)

        assert "ai_rationale" in response, (
            f"API response for addition record (ticker={record.ticker}) "
            f"must include 'ai_rationale' key, but got keys: {list(response.keys())}"
        )

    @given(record=addition_record_st())
    @settings(max_examples=100)
    def test_addition_record_ai_rationale_is_string_or_null(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY addition record, `ai_rationale` value SHALL be either a
        string or null (None).

        **Validates: Requirements 4.3**
        """
        response = format_history_record(record)

        rationale_value = response["ai_rationale"]
        assert rationale_value is None or isinstance(rationale_value, str), (
            f"ai_rationale must be a string or None, "
            f"got type={type(rationale_value).__name__}, value={rationale_value!r}"
        )

    @given(record=removal_record_st())
    @settings(max_examples=100)
    def test_removal_record_response_omits_ai_rationale(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY removal record in the API response, the `ai_rationale` key
        SHALL NOT be present in the formatted response dictionary.

        **Validates: Requirements 4.3**
        """
        response = format_history_record(record)

        assert "ai_rationale" not in response, (
            f"API response for removal record (ticker={record.ticker}) "
            f"must NOT include 'ai_rationale' key, but it was present "
            f"with value={response.get('ai_rationale')!r}"
        )

    @given(records=mixed_records_st())
    @settings(max_examples=50)
    def test_mixed_records_rationale_field_presence_matches_action(
        self,
        records: list[DiscoveryRecord],
    ):
        """For ANY mixed list of addition/removal records, formatting each
        record SHALL include ai_rationale only for additions and omit it
        for removals.

        **Validates: Requirements 4.3**
        """
        for record in records:
            response = format_history_record(record)

            if record.action == HistoryAction.ADDED:
                assert "ai_rationale" in response, (
                    f"Addition record for {record.ticker} must include "
                    f"'ai_rationale' in response"
                )
                assert response["ai_rationale"] is None or isinstance(
                    response["ai_rationale"], str
                ), (
                    f"ai_rationale must be string or None for addition record "
                    f"({record.ticker})"
                )
            elif record.action == HistoryAction.REMOVED:
                assert "ai_rationale" not in response, (
                    f"Removal record for {record.ticker} must NOT include "
                    f"'ai_rationale' in response"
                )
