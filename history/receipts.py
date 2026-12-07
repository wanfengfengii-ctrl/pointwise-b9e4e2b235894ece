from dataclasses import asdict, dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class CloseReceipt:
    call_id: str
    closed_tick: int
    playback_count: int


def initialize_close_receipts(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS close_receipts (
            call_id TEXT PRIMARY KEY REFERENCES calls, closed_tick INTEGER NOT NULL,
            playback_count INTEGER NOT NULL
        )
    ''')


def read_close_receipt(db: Connection, call_id: str) -> CloseReceipt | None:
    row = db.execute('SELECT * FROM close_receipts WHERE call_id = ?', (call_id,)).fetchone()
    return CloseReceipt(**dict(row)) if row is not None else None


def save_close_receipt(db: Connection, receipt: CloseReceipt) -> CloseReceipt:
    db.execute('''
        INSERT INTO close_receipts VALUES (:call_id, :closed_tick, :playback_count)
    ''', asdict(receipt))
    return receipt
