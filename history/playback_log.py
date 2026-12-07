from dataclasses import asdict
import json
from sqlite3 import Connection

from dial.bridge import ensure_column
from dial.playout import Playback, list_playback

HistoryPlayback = Playback


def initialize_playback_log(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS history_playback (
            call_id TEXT NOT NULL REFERENCES close_receipts, selection_id INTEGER NOT NULL,
            sequence INTEGER NOT NULL, version TEXT, recording_version TEXT NOT NULL,
            asset_id TEXT NOT NULL, digest TEXT NOT NULL, digits TEXT NOT NULL, tick INTEGER NOT NULL,
            bridge TEXT,
            PRIMARY KEY (call_id, sequence), UNIQUE (call_id, selection_id)
        )
    ''')
    ensure_column(db, 'history_playback', 'bridge', 'TEXT')


def _snapshot_row(entry: HistoryPlayback) -> dict:
    row = asdict(entry)
    row['bridge'] = (
        json.dumps(entry.bridge, sort_keys=True, ensure_ascii=False)
        if entry.bridge is not None else None
    )
    return row


def freeze_playback_log(db: Connection, call_id: str, entries: list[HistoryPlayback]) -> None:
    if any(entry.call_id != call_id for entry in entries):
        raise ValueError('playback snapshot contains another call')
    db.executemany('''
        INSERT INTO history_playback (
            call_id, selection_id, sequence, version, recording_version,
            asset_id, digest, digits, tick, bridge
        ) VALUES (
            :call_id, :selection_id, :sequence, :version, :recording_version,
            :asset_id, :digest, :digits, :tick, :bridge
        )
    ''', (_snapshot_row(entry) for entry in entries))


def read_playback_log(db: Connection, call_id: str) -> list[HistoryPlayback]:
    rows = db.execute('SELECT * FROM history_playback WHERE call_id = ? ORDER BY sequence', (call_id,))
    entries = []
    for row in rows:
        data = dict(row)
        raw_bridge = data.get('bridge')
        data['bridge'] = json.loads(raw_bridge) if raw_bridge else None
        entries.append(HistoryPlayback(**data))
    return entries


def collect_playback_log(db: Connection, call_id: str) -> list[HistoryPlayback]:
    return list_playback(db, call_id)
