from sqlite3 import Connection

from recordings.lookup import get_recording


class ProofConflict(ValueError):
    pass


def validate_entries(db: Connection, entries: list) -> dict[str, str]:
    if not isinstance(entries, list) or not entries:
        raise ValueError('entries must be a nonempty array')
    mapping = {}
    for entry in entries:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError('each entry must contain a code and a recording version')
        code, version = entry
        if not isinstance(code, str) or not code.isascii() or not code.isdecimal():
            raise ValueError('codes must contain ASCII digits')
        if not isinstance(version, str) or not version:
            raise ValueError('each code must reference a recording version')
        if code in mapping and mapping[code] != version:
            raise ProofConflict(f'code has different recording targets: {code}')
        try:
            get_recording(db, version)
        except KeyError as error:
            raise ValueError(f'unknown recording version in proof: {version}') from error
        mapping[code] = version
    return mapping
