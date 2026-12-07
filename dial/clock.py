from sqlite3 import Connection

from dial.sessions import settle_due_selections


def initialize_clock(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS telephone_clock (
            id INTEGER PRIMARY KEY CHECK (id = 1), tick INTEGER NOT NULL
        )
    ''')
    db.execute('INSERT INTO telephone_clock VALUES (1, 0) ON CONFLICT DO NOTHING')


def read_tick(db: Connection) -> int:
    return db.execute('SELECT tick FROM telephone_clock WHERE id = 1').fetchone()[0]


def advance_clock(db: Connection, tick: int) -> list[dict]:
    if type(tick) is not int or not 0 <= tick <= 2**63 - 1:
        raise ValueError('tick must be a nonnegative integer in the telephone clock range')
    current = read_tick(db)
    if tick < current:
        raise ValueError('telephone clock cannot move back')
    due = settle_due_selections(db, tick)
    if tick != current:
        db.execute('UPDATE telephone_clock SET tick = ? WHERE id = 1', (tick,))
    return due


def settle_current_tick(db: Connection) -> list[dict]:
    return settle_due_selections(db, read_tick(db))
