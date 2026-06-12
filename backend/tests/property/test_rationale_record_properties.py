# Feature: scanner-ai-rationale, Properties 4 & 5: DiscoveryRecord Rationale Invariants
"""Property-based tests for DiscoveryRecord rationale invariants.

**Validates: Requirements 1.5, 3.1, 3.2, 3.4**

Property 4: Addition Record Contains Rationale
- For ANY DiscoveryRecord with action="added", the record SHALL contain
  both a non-empty criteria_met list and an ai_rationale field (either a
  valid rationale string or None) present on the model.

Property 5: Removal Records Exclude Rationale
- For ANY DiscoveryRecord with action="removed", the ai_rationale field
  SHALL be None. Rationale is never generated or stored for removal events.
"""

from datetime import datetime, timezone

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.scanner import DiscoveryRecord, HistoryAction


# --- Hypothesis Strategies ---

# Strategy for ticker symbols (1-5 uppercase letters)
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)

# Strategy for user IDs
user_id_st = st.from_regex(r"user_[a-z0-9]{4,10}", fullmatch=True)

# Strategy for record IDs
record_id_st = st.from_regex(r"rec_[a-z0-9]{8,16}", fullmatch=True)

# Strategy for conviction scores (valid range 0-100, optional for removal)
conviction_score_st = st.one_of(st.none(), st.integers(min_value=0, max_value=100))

# Strategy for consecutive counts (used in removal records)
consecutive_count_st = st.one_of(st.none(), st.integers(min_value=1, max_value=20))

# Strategy for removal reasons
reason_st = st.one_of(
    st.none(),
    st.sampled_from(["auto-removal", "user-initiated"]),
)

# Strategy for TTL expiration timestamps (epoch seconds, 90+ days in future)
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

# --- Property 4 Strategies ---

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
    st.sampled_from([
        "MSFT was flagged due to its substantial market capitalisation. The stock has risen 8.3% over the past 10 days.",
        "This ticker passed screening with high volume and strong price momentum. Daily volume exceeded 22.5M shares. The sector filter confirmed tech sector eligibility.",
        "The stock met all four screening criteria. Market cap of USD 3.1T exceeded the threshold. Volume was above minimum. Price rose 12% over the lookback period.",
    ]),
)


@st.composite
def addition_record_st(draw):
    """Generate a valid DiscoveryRecord with action='added'.

    Addition records always have non-empty criteria_met and may have
    ai_rationale as either a string or None.
    """
    return DiscoveryRecord(
        record_id=draw(record_id_st),
        user_id=draw(user_id_st),
        ticker=draw(ticker_st),
        action=HistoryAction.ADDED,
        timestamp=draw(timestamp_st),
        conviction_score=draw(st.integers(min_value=0, max_value=100)),
        criteria_met=draw(criteria_met_st),
        ai_rationale=draw(rationale_text_st),
        expires_at=draw(expires_at_st),
    )


# --- Property 4 Test Class ---


class TestAdditionRecordContainsRationale:
    """Property 4: Addition Record Contains Rationale.

    **Validates: Requirements 1.5, 3.1, 3.2**
    """

    @given(record=addition_record_st())
    @settings(max_examples=100)
    def test_addition_record_has_non_empty_criteria_met(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY DiscoveryRecord with action='added', the criteria_met list
        SHALL be non-empty.

        **Validates: Requirements 1.5, 3.1, 3.2**
        """
        assert record.action == HistoryAction.ADDED
        assert len(record.criteria_met) > 0, (
            f"Addition record for {record.ticker} must have non-empty criteria_met, "
            f"but got {record.criteria_met}"
        )

    @given(record=addition_record_st())
    @settings(max_examples=100)
    def test_addition_record_has_ai_rationale_field(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY DiscoveryRecord with action='added', the ai_rationale field
        SHALL be present on the model (either a string or None).

        **Validates: Requirements 1.5, 3.1, 3.2**
        """
        assert record.action == HistoryAction.ADDED
        assert hasattr(record, "ai_rationale"), (
            f"Addition record for {record.ticker} must have ai_rationale field"
        )
        # The field must be either None or a non-empty string
        assert record.ai_rationale is None or (
            isinstance(record.ai_rationale, str) and len(record.ai_rationale) > 0
        ), (
            f"ai_rationale must be None or a non-empty string, "
            f"got: {record.ai_rationale!r}"
        )

    @given(record=addition_record_st())
    @settings(max_examples=100)
    def test_addition_record_criteria_and_rationale_coexist(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY DiscoveryRecord with action='added', both criteria_met and
        ai_rationale SHALL be stored on the same record model instance.

        **Validates: Requirements 1.5, 3.1, 3.2**
        """
        assert record.action == HistoryAction.ADDED

        # Both fields must be present on the same model instance
        assert hasattr(record, "criteria_met"), (
            "Addition record must have criteria_met field"
        )
        assert hasattr(record, "ai_rationale"), (
            "Addition record must have ai_rationale field"
        )

        # criteria_met is non-empty for addition records
        assert len(record.criteria_met) > 0

        # ai_rationale is either a valid string or None
        if record.ai_rationale is not None:
            assert isinstance(record.ai_rationale, str)
            assert len(record.ai_rationale.strip()) > 0, (
                "If ai_rationale is not None, it must be a non-empty string"
            )


# --- Property 5 Strategies ---


@st.composite
def removal_record_st(draw):
    """Generate a DiscoveryRecord with action='removed' and ai_rationale=None.

    This strategy constructs removal records as the system would —
    with ai_rationale always set to None (the default).
    """
    return DiscoveryRecord(
        record_id=draw(record_id_st),
        user_id=draw(user_id_st),
        ticker=draw(ticker_st),
        action=HistoryAction.REMOVED,
        timestamp=draw(timestamp_st),
        conviction_score=draw(conviction_score_st),
        criteria_met=[],  # Removal records have empty criteria_met
        consecutive_count=draw(consecutive_count_st),
        reason=draw(reason_st),
        ai_rationale=None,
        expires_at=draw(expires_at_st),
    )


# --- Test Class ---


class TestRemovalRecordsExcludeRationale:
    """Property 5: Removal Records Exclude Rationale.

    **Validates: Requirements 3.4**
    """

    @given(record=removal_record_st())
    @settings(max_examples=100)
    def test_removal_record_has_none_rationale(
        self,
        record: DiscoveryRecord,
    ):
        """For ANY DiscoveryRecord with action='removed', ai_rationale SHALL be None.

        Rationale is never generated or stored for removal events.

        **Validates: Requirements 3.4**
        """
        assert record.action == HistoryAction.REMOVED
        assert record.ai_rationale is None, (
            f"Removal record for {record.ticker} should have ai_rationale=None, "
            f"but got ai_rationale={record.ai_rationale!r}"
        )

    @given(
        record_id=record_id_st,
        user_id=user_id_st,
        ticker=ticker_st,
        timestamp=timestamp_st,
        conviction_score=conviction_score_st,
        consecutive_count=consecutive_count_st,
        reason=reason_st,
        expires_at=expires_at_st,
    )
    @settings(max_examples=100)
    def test_removal_record_default_excludes_rationale(
        self,
        record_id: str,
        user_id: str,
        ticker: str,
        timestamp: datetime,
        conviction_score,
        consecutive_count,
        reason,
        expires_at: int,
    ):
        """For ANY removal record constructed without explicit ai_rationale,
        the field SHALL default to None.

        This verifies the model's default behavior ensures removal records
        never carry a rationale value.

        **Validates: Requirements 3.4**
        """
        record = DiscoveryRecord(
            record_id=record_id,
            user_id=user_id,
            ticker=ticker,
            action=HistoryAction.REMOVED,
            timestamp=timestamp,
            conviction_score=conviction_score,
            criteria_met=[],
            consecutive_count=consecutive_count,
            reason=reason,
            expires_at=expires_at,
        )

        assert record.ai_rationale is None, (
            f"Removal record for {ticker} constructed without ai_rationale "
            f"should default to None, but got {record.ai_rationale!r}"
        )
