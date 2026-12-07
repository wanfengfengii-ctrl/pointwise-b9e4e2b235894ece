from dataclasses import asdict, dataclass, replace
import json
from sqlite3 import Connection, Row

from dial.activation import has_line, read_current_version, read_installed_version
from dial.bridge import (
    BRIDGE_POLICY, BridgeTransition, BridgeDivergence, ensure_column,
    deadline_joint_recording, find_bridge, find_open_bridge, joint_verdict,
)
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
            version TEXT REFERENCES installed_versions, digits TEXT NOT NULL,
            first_tick INTEGER NOT NULL, deadline INTEGER, state TEXT NOT NULL,
            resolved_tick INTEGER, bridge TEXT, PRIMARY KEY (call_id, selection_id)
        )
    ''')
    ensure_column(db, 'selections', 'bridge', 'TEXT')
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
    bridge_raw = row['bridge'] if 'bridge' in row.keys() else None
    bridge = json.loads(bridge_raw) if bridge_raw else None
    return Selection(
        row['call_id'], row['selection_id'], row['version'], row['digits'],
        row['first_tick'], row['deadline'], bridge,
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
    bridge_json = (
        json.dumps(selection.bridge, sort_keys=True, ensure_ascii=False)
        if selection.bridge is not None else None
    )
    params = {
        **asdict(selection),
        'state': outcome.state,
        'resolved_tick': outcome.resolved_tick,
        'bridge': bridge_json,
    }
    db.execute('''
        INSERT INTO selections VALUES (
            :call_id, :selection_id, :version, :digits, :first_tick, :deadline,
            :state, :resolved_tick, :bridge
        ) ON CONFLICT (call_id, selection_id) DO UPDATE SET
            digits = excluded.digits, state = excluded.state, resolved_tick = excluded.resolved_tick
    ''', params)
    if outcome.recording_version is not None:
        playback_bridge = (
            {**selection.bridge, 'basis': BRIDGE_POLICY}
            if selection.bridge is not None else None
        )
        record_playback(
            db, selection.call_id, selection.selection_id, selection.version,
            outcome.recording_version, selection.digits, outcome.resolved_tick,
            bridge=playback_bridge,
        )
    return read_selection_result(db, selection.call_id, selection.selection_id)


def _next_selection_id(db: Connection, call_id: str) -> int:
    return db.execute('''
        SELECT COALESCE(MAX(selection_id), 0) + 1 FROM selections WHERE call_id = ?
    ''', (call_id,)).fetchone()[0]


def _bridge_indexes(db: Connection, bridge: BridgeTransition) -> tuple[PrefixIndex, PrefixIndex]:
    from_row = db.execute(
        'SELECT mapping FROM installed_versions WHERE version = ?', (bridge.from_version,),
    ).fetchone()
    if from_row is not None:
        from_mapping = json.loads(from_row['mapping'])
    else:
        inbox = db.execute(
            'SELECT mapping FROM activation_inbox WHERE operation_id = ?',
            (bridge.operation_id,),
        ).fetchone()
        from_mapping = json.loads(inbox['mapping'])
    inbox = db.execute(
        'SELECT mapping FROM activation_inbox WHERE operation_id = ?',
        (bridge.operation_id,),
    ).fetchone()
    if inbox is not None:
        to_mapping = json.loads(inbox['mapping'])
    else:
        to_row = db.execute(
            'SELECT mapping FROM installed_versions WHERE version = ?', (bridge.to_version,),
        ).fetchone()
        to_mapping = json.loads(to_row['mapping'])
    return PrefixIndex(from_mapping), PrefixIndex(to_mapping)


def _start_bridge_selection(
    db: Connection, bridge: BridgeTransition, call_id: str, selection_id: int,
    digit: str, tick: int,
) -> SelectionOutcome | None:
    index_from, index_to = _bridge_indexes(db, bridge)
    verdict = joint_verdict(index_from, index_to, digit, tick)
    if verdict is None:
        # First-key divergence: no round is established; the key stays
        # pending and may be resubmitted with the same parameters.
        return None
    if verdict.kind == 'waiting' and verdict.deadline is not None and verdict.deadline > 2**63 - 1:
        raise ValueError('selection deadline exceeds the telephone clock range')
    info = bridge.info()
    if verdict.kind == 'waiting':
        selection = Selection(
            call_id, selection_id, None, digit, tick, verdict.deadline, info,
        )
        return SelectionOutcome(selection, 'waiting', None, None)
    if verdict.kind == 'played':
        selection = Selection(call_id, selection_id, None, digit, tick, None, info)
        return SelectionOutcome(selection, 'played', verdict.recording_version, tick)
    selection = Selection(call_id, selection_id, None, digit, tick, None, info)
    return SelectionOutcome(selection, 'unselected', None, tick)


def _continue_bridge_selection(
    selection: Selection, digit: str, tick: int,
    index_from: PrefixIndex, index_to: PrefixIndex,
) -> SelectionOutcome:
    if selection.deadline is None or not selection.first_tick <= tick < selection.deadline:
        raise ValueError('digit is outside the original selection wait')
    digits = selection.digits + digit
    verdict = joint_verdict(index_from, index_to, digits, tick, selection.deadline)
    if verdict is None:
        # The key is not accepted; the transaction rolls the clock and any
        # provisional writes back, leaving round number, digits and deadline.
        raise BridgeDivergence('bridge tables disagree on the continued digit')
    updated = replace(selection, digits=digits)
    if verdict.kind == 'waiting':
        return SelectionOutcome(updated, 'waiting', None, None)
    if verdict.kind == 'played':
        return SelectionOutcome(updated, 'played', verdict.recording_version, tick)
    return SelectionOutcome(updated, 'unselected', None, tick)


def _pending_result() -> dict:
    return {'state': 'pending', 'selection': None, 'resolved_tick': None, 'playback': None}


def apply_digit(db: Connection, call: CallSession, digit: str, tick: int) -> dict:
    waiting = db.execute('''
        SELECT * FROM selections WHERE call_id = ? AND state = 'waiting'
    ''', (call.call_id,)).fetchone()
    if waiting is not None:
        selection = _selection(waiting)
        if selection.bridge is not None:
            bridge = find_bridge(db, selection.bridge['operation_id'])
            if bridge is None:
                raise KeyError(
                    f'unknown bridge transition: {selection.bridge["operation_id"]}'
                )
            index_from, index_to = _bridge_indexes(db, bridge)
            outcome = _continue_bridge_selection(selection, digit, tick, index_from, index_to)
        else:
            version = read_installed_version(db, selection.version)
            outcome = continue_selection(selection, digit, tick, PrefixIndex(version.mapping))
        return _save_outcome(db, outcome)

    bridge = find_open_bridge(db, call.line_id)
    if bridge is not None:
        outcome = _start_bridge_selection(
            db, bridge, call.call_id, _next_selection_id(db, call.call_id), digit, tick,
        )
        if outcome is None:
            return _pending_result()
        return _save_outcome(db, outcome)

    version = read_current_version(db, call.line_id)
    if version is None:
        return _pending_result()
    selection_id = _next_selection_id(db, call.call_id)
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
    bridge_indexes: dict[str, tuple[PrefixIndex, PrefixIndex]] = {}
    for row in rows:
        selection = _selection(row)
        if selection.bridge is not None:
            operation_id = selection.bridge['operation_id']
            if operation_id not in bridge_indexes:
                bridge = find_bridge(db, operation_id)
                if bridge is None:
                    raise KeyError(f'unknown bridge transition: {operation_id}')
                bridge_indexes[operation_id] = _bridge_indexes(db, bridge)
            index_from, index_to = bridge_indexes[operation_id]
            recording = deadline_joint_recording(index_from, index_to, selection.digits)
            outcome = SelectionOutcome(
                selection,
                'played' if recording is not None else 'unselected',
                recording,
                selection.deadline,
            )
        else:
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
