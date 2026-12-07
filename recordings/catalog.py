from dataclasses import asdict, dataclass
from sqlite3 import Connection

from recordings.assets import RecordingAsset


@dataclass(frozen=True)
class RecordingVersion:
    version: str
    recording_id: str
    title: str
    asset_id: str
    content: str
    digest: str
    available: bool


def initialize_catalog(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS recordings (
            version TEXT PRIMARY KEY, recording_id TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL, asset_id TEXT NOT NULL, content TEXT NOT NULL,
            digest TEXT NOT NULL, available INTEGER NOT NULL CHECK (available IN (0, 1))
        )
    ''')


def read_version(db: Connection, version: str) -> RecordingVersion | None:
    row = db.execute('SELECT * FROM recordings WHERE version = ?', (version,)).fetchone()
    if row is None:
        return None
    return RecordingVersion(**{**dict(row), 'available': bool(row['available'])})


def register_version(
    db: Connection, recording_id: str, title: str, asset: RecordingAsset
) -> RecordingVersion:
    version = f'rec:{recording_id}'
    candidate = RecordingVersion(
        version, recording_id, title, asset.asset_id, asset.content, asset.digest, True
    )
    existing = read_version(db, version)
    if existing is None:
        db.execute('''
            INSERT INTO recordings VALUES (
                :version, :recording_id, :title, :asset_id, :content, :digest, :available
            )
        ''', asdict(candidate))
        return candidate
    if existing != candidate:
        raise ValueError('recording version conflicts with its fixed original')
    return existing
