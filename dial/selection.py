from dataclasses import dataclass, replace

from proofing.prefixes import PrefixIndex, WAIT_TICKS


@dataclass(frozen=True)
class Selection:
    call_id: str
    selection_id: int
    version: str | None
    digits: str
    first_tick: int
    deadline: int | None = None
    bridge: dict | None = None


@dataclass(frozen=True)
class SelectionOutcome:
    selection: Selection
    state: str
    recording_version: str | None
    resolved_tick: int | None


def _resolve(selection: Selection, tick: int, index: PrefixIndex) -> SelectionOutcome:
    match = index.classify(selection.digits)
    if match.longer:
        if selection.deadline is None:
            deadline = selection.first_tick + WAIT_TICKS
            if deadline > 2**63 - 1:
                raise ValueError('selection deadline exceeds the telephone clock range')
            selection = replace(selection, deadline=deadline)
        return SelectionOutcome(selection, 'waiting', None, None)
    return _terminal(selection, tick, match.complete)


def _terminal(selection: Selection, tick: int, recording: str | None) -> SelectionOutcome:
    state = 'played' if recording is not None else 'unselected'
    return SelectionOutcome(selection, state, recording, tick)


def start_selection(
    call_id: str, selection_id: int, version: str, digit: str, tick: int, index: PrefixIndex
) -> SelectionOutcome:
    return _resolve(Selection(call_id, selection_id, version, digit, tick), tick, index)


def continue_selection(
    selection: Selection, digit: str, tick: int, index: PrefixIndex
) -> SelectionOutcome:
    if selection.deadline is None or not selection.first_tick <= tick < selection.deadline:
        raise ValueError('digit is outside the original selection wait')
    return _resolve(replace(selection, digits=selection.digits + digit), tick, index)


def expire_selection(selection: Selection, index: PrefixIndex) -> SelectionOutcome:
    if selection.deadline is None:
        raise ValueError('selection has no deadline')
    return _terminal(selection, selection.deadline, index.classify(selection.digits).complete)
