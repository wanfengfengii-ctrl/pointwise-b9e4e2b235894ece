from dataclasses import dataclass

from proofing.prefixes import PrefixIndex, WAIT_TICKS


@dataclass(frozen=True)
class PreviewResult:
    tick: int
    digits: str
    state: str
    deadline: int | None
    recording_version: str | None
    short_match: str | None
    longer: list[str]


def run_preview(index: PrefixIndex, actions: list) -> list[PreviewResult]:
    if not isinstance(actions, list):
        raise ValueError('preview actions must be an array')
    results = []
    current_tick = 0
    digits = ''
    deadline = None
    for action in actions:
        if not isinstance(action, dict) or not action.keys() <= {'tick', 'digit'}:
            raise ValueError('preview action accepts tick and optional digit')
        tick = action.get('tick')
        if type(tick) is not int or tick < current_tick:
            raise ValueError('preview ticks must be nondecreasing integers')
        current_tick = tick
        if deadline is not None and tick >= deadline:
            match = index.classify(digits)
            state = 'played' if match.complete is not None else 'unselected'
            results.append(PreviewResult(
                deadline, digits, state, deadline, match.complete,
                match.complete, list(match.longer),
            ))
            digits, deadline = '', None
        if 'digit' not in action:
            continue
        digit = action['digit']
        if not isinstance(digit, str) or len(digit) != 1 or digit not in '0123456789':
            raise ValueError('preview digit must be one ASCII digit')
        digits += digit
        match = index.classify(digits)
        if match.longer:
            if deadline is None:
                deadline = tick + WAIT_TICKS
            results.append(PreviewResult(
                tick, digits, 'waiting', deadline, None, match.complete, list(match.longer),
            ))
        else:
            state = 'played' if match.complete is not None else 'unselected'
            results.append(PreviewResult(
                tick, digits, state, deadline, match.complete, match.complete, [],
            ))
            digits, deadline = '', None
    return results
