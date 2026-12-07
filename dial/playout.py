from dataclasses import asdict, dataclass
import json
from sqlite3 import Connection

from dial.bridge import ensure_column
from recordings.lookup import resolve_recording_asset


@dataclass(frozen=True)
class Playback:
    call_id: str
    selection_id: int
    sequence: int
    version: str | None
    recording_version: str
    asset_id: str
    digest: str
    digits: str
    tick: int
    bridge: dict | None = None


def initialize_playout(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS playback (
            call_id TEXT NOT NULL, selection_id INTEGER NOT NULL, sequence INTEGER NOT NULL,
            version TEXT REFERENCES installed_versions,
            recording_version TEXT NOT NULL REFERENCES recordings,
            asset_id TEXT NOT NULL, digest TEXT NOT NULL, digits TEXT NOT NULL, tick INTEGER NOT NULL,
            bridge TEXT,
            PRIMARY KEY (call_id, selection_id), UNIQUE (call_id, sequence),
            FOREIGN KEY (call_id, selection_id) REFERENCES selections
        )
    ''')
    ensure_column(db, 'playback', 'bridge', 'TEXT')


def _row_to_playback(row) -> Playback:
    data = dict(row)
    raw_bridge = data.get('bridge')
    data['bridge'] = json.loads(raw_bridge) if raw_bridge else None
    return Playback(**data)


def read_playback(db: Connection, call_id: str, selection_id: int) -> Playback | None:
    row = db.execute('SELECT * FROM playback WHERE call_id = ? AND selection_id = ?', (
        call_id, selection_id,
    )).fetchone()
    return _row_to_playback(row) if row is not None else None


def list_playback(db: Connection, call_id: str) -> list[Playback]:
    rows = db.execute('SELECT * FROM playback WHERE call_id = ? ORDER BY sequence', (call_id,))
    return [_row_to_playback(row) for row in rows]


def record_playback(
    db: Connection, call_id: str, selection_id: int, version: str | None,
    recording_version: str, digits: str, tick: int, bridge: dict | None = None,
) -> Playback:
    existing = read_playback(db, call_id, selection_id)
    if existing is not None:
        if (existing.version, existing.recording_version, existing.digits, existing.tick,
                existing.bridge) != (version, recording_version, digits, tick, bridge):
            raise ValueError('selection already has a different fixed playback')
        return existing
    asset = resolve_recording_asset(db, recording_version)
    sequence = db.execute('''
        SELECT COALESCE(MAX(sequence), 0) + 1 FROM playback WHERE call_id = ?
    ''', (call_id,)).fetchone()[0]
    playback = Playback(
        call_id, selection_id, sequence, version, recording_version, asset.asset_id,
        asset.digest, digits, tick, bridge,
    )
    payload = asdict(playback)
    payload['bridge'] = (
        json.dumps(bridge, sort_keys=True, ensure_ascii=False) if bridge is not None else None
    )
    db.execute('''
        INSERT INTO playback VALUES (
            :call_id, :selection_id, :sequence, :version, :recording_version,
            :asset_id, :digest, :digits, :tick, :bridge
        )
    ''', payload)
    return playback
