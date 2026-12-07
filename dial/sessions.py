from dataclasses import asdict, dataclass
from sqlite3 import Connection, Row

from dial.activation import has_line, read_current_version, read_installed_version
from dial.playout import read_playback, record_playback
from dial.selection import (
    Selection, SelectionOutcome, continue_selection, expire_selection, start_selection,
)
from proofing.prefixes import PrefixIndex


@dataclass(frozen=True)
class CallSession:
    call_id: str
    line_id: str
    opened_tick: int
    closed_tick: int | None


def initialize_sessions(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS calls (
            call_id TEXT PRIMARY KEY, line_id TEXT NOT NULL REFERENCES lines,
            opened_tick INTEGER NOT NULL, closed_tick INTEGER
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS selections (
            call_id TEXT NOT NULL REFERENCES calls, selection_id INTEGER NOT NULL,
            version TEXT NOT NULL REFERENCES installed_versions, digits TEXT NOT NULL,
            first_tick INTEGER NOT NULL, deadline INTEGER, state TEXT NOT NULL,
            resolved_tick INTEGER, PRIMARY KEY (call_id, selection_id)
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_waiting_selection
        ON selections (call_id) WHERE state = 'waiting'
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS due_selections
        ON selections (deadline, call_id, selection_id) WHERE state = 'waiting'
    ''')


def read_call(db: Connection, call_id: str) -> CallSession:
    row = db.execute('SELECT * FROM calls WHERE call_id = ?', (call_id,)).fetchone()
    if row is None:
        raise KeyError(f'unknown call: {call_id}')
    return CallSession(**dict(row))


def open_call(db: Connection, call_id: str, line_id: str, tick: int) -> CallSession:
    if not has_line(db, line_id):
        raise KeyError(f'unknown line: {line_id}')
    db.execute('''
        INSERT INTO calls VALUES (?, ?, ?, NULL) ON CONFLICT (call_id) DO NOTHING
    ''', (call_id, line_id, tick))
    call = read_call(db, call_id)
    if call.line_id != line_id:
        raise ValueError('call number already binds a different line')
    return call


def _selection(row: Row) -> Selection:
    return Selection(
        row['call_id'], row['selection_id'], row['version'], row['digits'],
        row['first_tick'], row['deadline'],
    )


def read_selection_result(db: Connection, call_id: str, selection_id: int) -> dict:
    row = db.execute('SELECT * FROM selections WHERE call_id = ? AND selection_id = ?', (
        call_id, selection_id,
    )).fetchone()
    if row is None:
        raise KeyError(f'unknown selection {selection_id} in call {call_id}')
    playback = read_playback(db, call_id, selection_id)
    return {
        'state': row['state'],
        'selection': asdict(_selection(row)),
        'resolved_tick': row['resolved_tick'],
        'playback': asdict(playback) if playback is not None else None,
    }


def _save_outcome(db: Connection, outcome: SelectionOutcome) -> dict:
    selection = outcome.selection
    db.execute('''
        INSERT INTO selections VALUES (
            :call_id, :selection_id, :version, :digits, :first_tick, :deadline, :state, :resolved_tick
        ) ON CONFLICT (call_id, selection_id) DO UPDATE SET
            digits = excluded.digits, state = excluded.state, resolved_tick = excluded.resolved_tick
    ''', {**asdict(selection), 'state': outcome.state, 'resolved_tick': outcome.resolved_tick})
    if outcome.recording_version is not None:
        record_playback(
            db, selection.call_id, selection.selection_id, selection.version,
            outcome.recording_version, selection.digits, outcome.resolved_tick,
        )
    return read_selection_result(db, selection.call_id, selection.selection_id)


def apply_digit(db: Connection, call: CallSession, digit: str, tick: int) -> dict:
    waiting = db.execute('''
        SELECT * FROM selections WHERE call_id = ? AND state = 'waiting'
    ''', (call.call_id,)).fetchone()
    if waiting is not None:
        selection = _selection(waiting)
        version = read_installed_version(db, selection.version)
        outcome = continue_selection(selection, digit, tick, PrefixIndex(version.mapping))
    else:
        version = read_current_version(db, call.line_id)
        if version is None:
            return {'state': 'pending', 'selection': None, 'resolved_tick': None, 'playback': None}
        selection_id = db.execute('''
            SELECT COALESCE(MAX(selection_id), 0) + 1 FROM selections WHERE call_id = ?
        ''', (call.call_id,)).fetchone()[0]
        outcome = start_selection(
            call.call_id, selection_id, version.version, digit, tick, PrefixIndex(version.mapping),
        )
    return _save_outcome(db, outcome)


def settle_due_selections(db: Connection, tick: int) -> list[dict]:
    rows = db.execute('''
        SELECT * FROM selections WHERE state = 'waiting' AND deadline <= ?
        ORDER BY deadline, call_id, selection_id
    ''', (tick,)).fetchall()
    resolved = []
    indexes = {}
    for row in rows:
        selection = _selection(row)
        if selection.version not in indexes:
            version = read_installed_version(db, selection.version)
            indexes[selection.version] = PrefixIndex(version.mapping)
        outcome = expire_selection(selection, indexes[selection.version])
        resolved.append(_save_outcome(db, outcome))
    return resolved


def seal_call(db: Connection, call_id: str, tick: int) -> CallSession:
    call = read_call(db, call_id)
    if call.closed_tick is not None:
        return call
    db.execute('UPDATE calls SET closed_tick = ? WHERE call_id = ?', (tick, call_id))
    db.execute('''
        UPDATE selections SET state = 'closed', resolved_tick = ?
        WHERE call_id = ? AND state = 'waiting'
    ''', (tick, call_id))
    return CallSession(call_id, call.line_id, call.opened_tick, tick)
