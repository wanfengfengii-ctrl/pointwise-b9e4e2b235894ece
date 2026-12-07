from sqlite3 import Connection

from recordings.assets import load_asset
from recordings.catalog import RecordingVersion, register_version


def intake_recording(
    db: Connection, recording_id: str, title: str, asset_id: str, content: str | None
) -> RecordingVersion:
    if not isinstance(recording_id, str) or not recording_id.strip():
        raise ValueError('recording_id must be a nonempty string')
    if not isinstance(title, str) or not title.strip():
        raise ValueError('title must be a nonempty string')
    return register_version(db, recording_id, title, load_asset(asset_id, content))
