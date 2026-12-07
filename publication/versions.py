from dataclasses import dataclass
import json
from sqlite3 import Connection

from proofing.codebook import get_proof


@dataclass(frozen=True)
class ReleaseVersion:
    version: str
    proof_id: str
    mapping: dict[str, str]


def initialize_release_versions(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS release_versions (
            version TEXT PRIMARY KEY, proof_id TEXT NOT NULL UNIQUE REFERENCES proofs,
            mapping TEXT NOT NULL
        )
    ''')


def get_release_version(db: Connection, version: str) -> ReleaseVersion:
    row = db.execute('SELECT * FROM release_versions WHERE version = ?', (version,)).fetchone()
    if row is None:
        raise KeyError(f'unknown release version: {version}')
    return ReleaseVersion(version, row['proof_id'], json.loads(row['mapping']))


def issue_version(db: Connection, proof_id: str) -> ReleaseVersion:
    try:
        proof = get_proof(db, proof_id)
    except KeyError as error:
        raise ValueError(f'activation requires a fixed proof: {proof_id}') from error
    version = f'version:{proof_id}'
    db.execute('''
        INSERT INTO release_versions VALUES (?, ?, ?) ON CONFLICT (version) DO NOTHING
    ''', (version, proof_id, json.dumps(proof.mapping, sort_keys=True)))
    return get_release_version(db, version)
