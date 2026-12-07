from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class RecordingAsset:
    asset_id: str
    content: str
    digest: str


def asset_digest(content: str) -> str:
    return sha256(content.encode('utf-8')).hexdigest()


def load_asset(asset_id: str, content: str | None) -> RecordingAsset:
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise ValueError('asset_id must be a nonempty string')
    if not isinstance(content, str) or not content.strip():
        raise ValueError('recording original is missing')
    try:
        digest = asset_digest(content)
    except UnicodeEncodeError as error:
        raise ValueError('recording original must be valid UTF-8') from error
    return RecordingAsset(asset_id, content, digest)
