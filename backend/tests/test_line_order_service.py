from datetime import UTC, datetime, timedelta

import pytest

from app.services.line_order_service import (
    AddItemProposal,
    CandidateRuleError,
    GetMyDraftProposal,
    IntentToolCall,
    PendingOrderActionStatus,
    ToolCallRuleError,
    ensure_candidate_transition,
    ensure_unambiguous_menu_selection,
    normalize_options_note,
    validate_intent_tool_calls,
)

NOW = datetime(2026, 10, 11, 10, 0, tzinfo=UTC)


def test_validate_add_item_tool_returns_server_validated_proposal() -> None:
    proposal = validate_intent_tool_calls(
        [
            IntentToolCall(
                name="propose_add_item",
                arguments={
                    "menu_item_id": 12,
                    "quantity": 2,
                    "options_note": "  微糖、少冰  ",
                },
            )
        ],
        allowed_menu_item_ids={12, 13},
    )

    assert proposal == AddItemProposal(12, 2, "微糖、少冰")


def test_validate_get_my_draft_tool_has_no_arguments() -> None:
    proposal = validate_intent_tool_calls(
        [IntentToolCall(name="get_my_draft", arguments={})],
        allowed_menu_item_ids={12},
    )

    assert proposal == GetMyDraftProposal()


@pytest.mark.parametrize(
    ("calls", "error_code"),
    [
        ([], "tool_call_count"),
        (
            [
                IntentToolCall("get_my_draft", {}),
                IntentToolCall("get_my_draft", {}),
            ],
            "tool_call_count",
        ),
        ([IntentToolCall("delete_order", {})], "unknown_tool"),
        (
            [
                IntentToolCall(
                    "propose_add_item",
                    {"menu_item_id": 99, "quantity": 1, "options_note": None},
                )
            ],
            "menu_item_not_allowed",
        ),
        (
            [
                IntentToolCall(
                    "propose_add_item",
                    {"menu_item_id": 12, "quantity": True, "options_note": None},
                )
            ],
            "invalid_quantity",
        ),
        (
            [
                IntentToolCall(
                    "propose_add_item",
                    {"menu_item_id": 12, "quantity": 0, "options_note": None},
                )
            ],
            "invalid_quantity",
        ),
        (
            [
                IntentToolCall(
                    "propose_add_item",
                    {"menu_item_id": 12, "quantity": 100, "options_note": None},
                )
            ],
            "invalid_quantity",
        ),
        (
            [
                IntentToolCall(
                    "propose_add_item",
                    {
                        "menu_item_id": 12,
                        "quantity": 1,
                        "options_note": None,
                        "price_int": 1,
                    },
                )
            ],
            "invalid_arguments",
        ),
        ([IntentToolCall("get_my_draft", {"member_id": 7})], "invalid_arguments"),
    ],
)
def test_validate_intent_tool_calls_rejects_unsafe_calls(
    calls: list[IntentToolCall], error_code: str
) -> None:
    with pytest.raises(ToolCallRuleError) as captured:
        validate_intent_tool_calls(calls, allowed_menu_item_ids={12})

    assert captured.value.code == error_code


def test_options_notes_are_normalized_before_comparison() -> None:
    assert normalize_options_note("  微糖、少冰  ") == "微糖、少冰"
    assert normalize_options_note("   ") is None


def test_options_note_length_uses_existing_order_rule() -> None:
    with pytest.raises(ToolCallRuleError) as captured:
        normalize_options_note("字" * 101)

    assert captured.value.code == "invalid_options_note"


def test_menu_selection_requires_unique_best_exact_name_match() -> None:
    ensure_unambiguous_menu_selection(
        "我要大杯紅茶兩杯",
        selected_menu_item_id=2,
        menu_item_names={1: "紅茶", 2: "大杯紅茶", 3: "綠茶"},
    )


@pytest.mark.parametrize(
    ("request_text", "selected_id"),
    [("我要茶", 1), ("紅茶或綠茶都可以", 1), ("我要紅茶", 2)],
)
def test_menu_selection_rejects_guessing_or_ambiguous_names(
    request_text: str, selected_id: int
) -> None:
    with pytest.raises(ToolCallRuleError, match="ambiguous_menu_item"):
        ensure_unambiguous_menu_selection(
            request_text,
            selected_menu_item_id=selected_id,
            menu_item_names={1: "紅茶", 2: "紅茶", 3: "綠茶"},
        )


@pytest.mark.parametrize(
    "target",
    [
        PendingOrderActionStatus.CONFIRMED,
        PendingOrderActionStatus.CANCELLED,
    ],
)
def test_pending_candidate_can_confirm_or_cancel_before_expiry(
    target: PendingOrderActionStatus,
) -> None:
    ensure_candidate_transition(
        current=PendingOrderActionStatus.PENDING,
        target=target,
        expires_at=NOW + timedelta(minutes=5),
        now=NOW,
    )


def test_pending_candidate_can_expire_only_at_or_after_expiry() -> None:
    ensure_candidate_transition(
        current=PendingOrderActionStatus.PENDING,
        target=PendingOrderActionStatus.EXPIRED,
        expires_at=NOW,
        now=NOW,
    )

    with pytest.raises(CandidateRuleError) as captured:
        ensure_candidate_transition(
            current=PendingOrderActionStatus.PENDING,
            target=PendingOrderActionStatus.EXPIRED,
            expires_at=NOW + timedelta(microseconds=1),
            now=NOW,
        )

    assert captured.value.code == "not_expired"


def test_expired_or_terminal_candidate_cannot_be_confirmed() -> None:
    with pytest.raises(CandidateRuleError) as expired:
        ensure_candidate_transition(
            current=PendingOrderActionStatus.PENDING,
            target=PendingOrderActionStatus.CONFIRMED,
            expires_at=NOW,
            now=NOW,
        )
    assert expired.value.code == "expired"

    with pytest.raises(CandidateRuleError) as terminal:
        ensure_candidate_transition(
            current=PendingOrderActionStatus.CANCELLED,
            target=PendingOrderActionStatus.CONFIRMED,
            expires_at=NOW + timedelta(minutes=5),
            now=NOW,
        )
    assert terminal.value.code == "already_terminal"
