from sqlite3 import Connection

from recordings.assets import RecordingAsset
from recordings.catalog import RecordingVersion, read_version


def get_recording(db: Connection, version: str) -> RecordingVersion:
    recording = read_version(db, version)
    if recording is None or not recording.available:
        raise KeyError(f'recording version unavailable: {version}')
    return recording


def resolve_recording_asset(db: Connection, version: str) -> RecordingAsset:
    recording = get_recording(db, version)
    return RecordingAsset(recording.asset_id, recording.content, recording.digest)
