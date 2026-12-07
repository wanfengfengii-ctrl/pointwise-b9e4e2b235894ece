from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

WAIT_TICKS = 2


@dataclass(frozen=True)
class PrefixMatch:
    complete: str | None
    longer: tuple[str, ...]


class PrefixIndex:
    def __init__(self, mapping: Mapping[str, str]):
        self._complete = dict(mapping)
        prefixes = defaultdict(list)
        for code in sorted(mapping):
            for length in range(1, len(code)):
                prefixes[code[:length]].append(code)
        self._longer = {prefix: tuple(codes) for prefix, codes in prefixes.items()}

    def classify(self, digits: str) -> PrefixMatch:
        return PrefixMatch(self._complete.get(digits), self._longer.get(digits, ()))
