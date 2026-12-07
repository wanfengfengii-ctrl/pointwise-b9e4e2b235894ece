from dataclasses import dataclass
from sqlite3 import Connection

from dial.clock import advance_clock, read_tick, settle_current_tick
from dial.sessions import apply_digit, read_call, read_selection_result


@dataclass(frozen=True)
class DigitOperation:
    call_id: str
    operation_id: str
    digit: str
    selection_id: int | None


def initialize_digit_operations(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS digit_operations (
            call_id TEXT NOT NULL REFERENCES calls, operation_id TEXT NOT NULL,
            digit TEXT NOT NULL, selection_id INTEGER,
            PRIMARY KEY (call_id, operation_id),
            FOREIGN KEY (call_id, selection_id) REFERENCES selections
        )
    ''')


def submit_digit(
    db: Connection, call_id: str, operation_id: str, digit: str, tick: int | None = None
) -> dict:
    if not isinstance(digit, str) or len(digit) != 1 or digit not in '0123456789':
        raise ValueError('digit must be one ASCII digit')
    call = read_call(db, call_id)
    if call.closed_tick is not None:
        raise ValueError('call is closed')
    row = db.execute('''
        SELECT * FROM digit_operations WHERE call_id = ? AND operation_id = ?
    ''', (call_id, operation_id)).fetchone()
    if row is not None:
        operation = DigitOperation(**dict(row))
        if operation.digit != digit:
            raise ValueError('digit operation already binds a different digit')
        if operation.selection_id is not None:
            result = read_selection_result(db, call_id, operation.selection_id)
            return {**result, 'operation_id': operation_id}
    if tick is None:
        settle_current_tick(db)
    else:
        advance_clock(db, tick)
    result = apply_digit(db, call, digit, read_tick(db))
    selection = result['selection']
    selection_id = selection['selection_id'] if selection is not None else None
    db.execute('''
        INSERT INTO digit_operations VALUES (?, ?, ?, ?)
        ON CONFLICT (call_id, operation_id) DO UPDATE SET selection_id = excluded.selection_id
    ''', (call_id, operation_id, digit, selection_id))
    return {**result, 'operation_id': operation_id}
