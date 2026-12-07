from dataclasses import dataclass
import json
from sqlite3 import Connection


@dataclass(frozen=True)
class ProofTable:
    proof_id: str
    mapping: dict[str, str]
    previews: dict[str, list[dict]]


def initialize_proofs(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS proofs (
            proof_id TEXT PRIMARY KEY, mapping TEXT NOT NULL, previews TEXT NOT NULL
        )
    ''')


def get_proof(db: Connection, proof_id: str) -> ProofTable:
    row = db.execute('SELECT * FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise KeyError(f'unknown proof: {proof_id}')
    return ProofTable(proof_id, json.loads(row['mapping']), json.loads(row['previews']))


def freeze_proof(db: Connection, proof: ProofTable) -> ProofTable:
    snapshot = (
        json.dumps(proof.mapping, sort_keys=True), json.dumps(proof.previews, sort_keys=True)
    )
    db.execute('''
        INSERT INTO proofs VALUES (?, ?, ?) ON CONFLICT (proof_id) DO NOTHING
    ''', (proof.proof_id, *snapshot))
    stored = get_proof(db, proof.proof_id)
    if stored != proof:
        raise ValueError('proof number already identifies a different fixed proof')
    return stored
