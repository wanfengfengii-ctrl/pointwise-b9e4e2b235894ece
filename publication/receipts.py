from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class ReleaseReceipt:
    operation_id: str
    line_id: str
    proof_id: str
    target_version: str
    applied_tick: int | None
    bridge_from_version: str | None = None

    def response(self) -> dict:
        active = self.applied_tick is not None
        return {
            'operation_id': self.operation_id,
            'line_id': self.line_id,
            'proof_id': self.proof_id,
            'state': 'active' if active else 'pending',
            'version': self.target_version if active else None,
            'applied_tick': self.applied_tick,
        }


def initialize_release_receipts(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS releases (
            operation_id TEXT PRIMARY KEY, line_id TEXT NOT NULL, proof_id TEXT NOT NULL,
            target_version TEXT NOT NULL REFERENCES release_versions, applied_tick INTEGER,
            bridge_from_version TEXT
        )
    ''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(releases)')}
    if 'bridge_from_version' not in columns:
        db.execute('ALTER TABLE releases ADD COLUMN bridge_from_version TEXT')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_release_per_line
        ON releases (line_id) WHERE applied_tick IS NULL
    ''')


def read_release_receipt(db: Connection, operation_id: str) -> ReleaseReceipt | None:
    row = db.execute('SELECT * FROM releases WHERE operation_id = ?', (operation_id,)).fetchone()
    return ReleaseReceipt(**dict(row)) if row is not None else None


def reserve_release(
    db: Connection, operation_id: str, line_id: str, proof_id: str, target_version: str,
    bridge_from_version: str | None = None,
) -> ReleaseReceipt:
    existing = read_release_receipt(db, operation_id)
    if existing is not None:
        if (existing.line_id, existing.proof_id) != (line_id, proof_id):
            raise ValueError('activation number already binds different parameters')
        if existing.bridge_from_version != bridge_from_version:
            raise ValueError('activation number already binds a different bridge source version')
        return existing
    pending = db.execute('''
        SELECT operation_id FROM releases WHERE line_id = ? AND applied_tick IS NULL
    ''', (line_id,)).fetchone()
    if pending is not None:
        raise ValueError(f'line already has a pending activation: {pending[0]}')
    db.execute('''
        INSERT INTO releases (
            operation_id, line_id, proof_id, target_version, applied_tick, bridge_from_version
        ) VALUES (?, ?, ?, ?, NULL, ?)
    ''', (operation_id, line_id, proof_id, target_version, bridge_from_version))
    return ReleaseReceipt(
        operation_id, line_id, proof_id, target_version, None, bridge_from_version,
    )


def confirm_release(db: Connection, operation_id: str, applied_tick: int) -> ReleaseReceipt:
    db.execute('''
        UPDATE releases SET applied_tick = ? WHERE operation_id = ? AND applied_tick IS NULL
    ''', (applied_tick, operation_id))
    receipt = read_release_receipt(db, operation_id)
    if receipt is None:
        raise KeyError(f'unknown activation: {operation_id}')
    return receipt
