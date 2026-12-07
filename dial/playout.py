from dataclasses import asdict, dataclass
from sqlite3 import Connection

from recordings.lookup import resolve_recording_asset


@dataclass(frozen=True)
class Playback:
    call_id: str
    selection_id: int
    sequence: int
    version: str
    recording_version: str
    asset_id: str
    digest: str
    digits: str
    tick: int


def initialize_playout(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS playback (
            call_id TEXT NOT NULL, selection_id INTEGER NOT NULL, sequence INTEGER NOT NULL,
            version TEXT NOT NULL REFERENCES installed_versions,
            recording_version TEXT NOT NULL REFERENCES recordings,
            asset_id TEXT NOT NULL, digest TEXT NOT NULL, digits TEXT NOT NULL, tick INTEGER NOT NULL,
            PRIMARY KEY (call_id, selection_id), UNIQUE (call_id, sequence),
            FOREIGN KEY (call_id, selection_id) REFERENCES selections
        )
    ''')


def read_playback(db: Connection, call_id: str, selection_id: int) -> Playback | None:
    row = db.execute('SELECT * FROM playback WHERE call_id = ? AND selection_id = ?', (
        call_id, selection_id,
    )).fetchone()
    return Playback(**dict(row)) if row is not None else None


def list_playback(db: Connection, call_id: str) -> list[Playback]:
    rows = db.execute('SELECT * FROM playback WHERE call_id = ? ORDER BY sequence', (call_id,))
    return [Playback(**dict(row)) for row in rows]


def record_playback(
    db: Connection, call_id: str, selection_id: int, version: str,
    recording_version: str, digits: str, tick: int,
) -> Playback:
    existing = read_playback(db, call_id, selection_id)
    if existing is not None:
        if (existing.version, existing.recording_version, existing.digits, existing.tick) != (
            version, recording_version, digits, tick
        ):
            raise ValueError('selection already has a different fixed playback')
        return existing
    asset = resolve_recording_asset(db, recording_version)
    sequence = db.execute('''
        SELECT COALESCE(MAX(sequence), 0) + 1 FROM playback WHERE call_id = ?
    ''', (call_id,)).fetchone()[0]
    playback = Playback(
        call_id, selection_id, sequence, version, recording_version, asset.asset_id,
        asset.digest, digits, tick,
    )
    db.execute('''
        INSERT INTO playback VALUES (
            :call_id, :selection_id, :sequence, :version, :recording_version,
            :asset_id, :digest, :digits, :tick
        )
    ''', asdict(playback))
    return playback
