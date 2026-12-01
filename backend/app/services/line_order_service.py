"""Pure validation for LINE order-intent tools and pending candidates."""

import enum
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime

from app.services.order_service import MAX_ITEM_QTY, validate_options_note


class ToolCallRuleError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class CandidateRuleError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PendingOrderActionStatus(str, enum.Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class IntentToolCall:
    name: str
    arguments: Mapping[str, object]


@dataclass(frozen=True)
class AddItemProposal:
    menu_item_id: int
    quantity: int
    options_note: str | None


@dataclass(frozen=True)
class GetMyDraftProposal:
    pass


OrderIntentProposal = AddItemProposal | GetMyDraftProposal


def ensure_unambiguous_menu_selection(
    request_text: str,
    *,
    selected_menu_item_id: int,
    menu_item_names: Mapping[int, str],
) -> None:
    """Require the selected official name to be the unique best textual match."""

    normalized_request = "".join(request_text.casefold().split())
    normalized_names = {
        item_id: "".join(name.casefold().split())
        for item_id, name in menu_item_names.items()
    }
    selected_name = normalized_names.get(selected_menu_item_id)
    if not selected_name:
        raise ToolCallRuleError("menu_item_not_allowed")
    matches = [
        (item_id, name)
        for item_id, name in normalized_names.items()
        if name and name in normalized_request
    ]
    if not matches:
        raise ToolCallRuleError("ambiguous_menu_item")
    longest = max(len(name) for _, name in matches)
    best_ids = [item_id for item_id, name in matches if len(name) == longest]
    if best_ids != [selected_menu_item_id]:
        raise ToolCallRuleError("ambiguous_menu_item")


def normalize_options_note(note: object) -> str | None:
    if note is not None and not isinstance(note, str):
        raise ToolCallRuleError("invalid_options_note")
    try:
        return validate_options_note(note)
    except ValueError:
        raise ToolCallRuleError("invalid_options_note") from None


def validate_intent_tool_calls(
    calls: Sequence[IntentToolCall],
    *,
    allowed_menu_item_ids: AbstractSet[int],
) -> OrderIntentProposal:
    if len(calls) != 1:
        raise ToolCallRuleError("tool_call_count")

    call = calls[0]
    if call.name == "get_my_draft":
        if call.arguments:
            raise ToolCallRuleError("invalid_arguments")
        return GetMyDraftProposal()
    if call.name != "propose_add_item":
        raise ToolCallRuleError("unknown_tool")

    allowed_keys = {"menu_item_id", "quantity", "options_note"}
    if (
        set(call.arguments) - allowed_keys
        or "menu_item_id" not in call.arguments
        or "quantity" not in call.arguments
    ):
        raise ToolCallRuleError("invalid_arguments")

    menu_item_id = call.arguments["menu_item_id"]
    if not isinstance(menu_item_id, int) or isinstance(menu_item_id, bool):
        raise ToolCallRuleError("invalid_menu_item_id")
    if menu_item_id not in allowed_menu_item_ids:
        raise ToolCallRuleError("menu_item_not_allowed")

    quantity = call.arguments["quantity"]
    if (
        not isinstance(quantity, int)
        or isinstance(quantity, bool)
        or quantity < 1
        or quantity > MAX_ITEM_QTY
    ):
        raise ToolCallRuleError("invalid_quantity")

    note = normalize_options_note(call.arguments.get("options_note"))
    return AddItemProposal(menu_item_id, quantity, note)


def ensure_candidate_transition(
    *,
    current: PendingOrderActionStatus,
    target: PendingOrderActionStatus,
    expires_at: datetime,
    now: datetime,
) -> None:
    if current is not PendingOrderActionStatus.PENDING:
        raise CandidateRuleError("already_terminal")
    if target is PendingOrderActionStatus.EXPIRED:
        if now < expires_at:
            raise CandidateRuleError("not_expired")
        return
    if target not in {
        PendingOrderActionStatus.CONFIRMED,
        PendingOrderActionStatus.CANCELLED,
    }:
        raise CandidateRuleError("invalid_transition")
    if now >= expires_at:
        raise CandidateRuleError("expired")
