from dataclasses import asdict, dataclass
from sqlite3 import Connection

from proofing.codebook import ProofTable, freeze_proof
from proofing.conflicts import validate_entries
from proofing.prefixes import PrefixIndex
from proofing.preview import run_preview


@dataclass(frozen=True)
class ProofDraft:
    proof_id: str
    entries: list
    previews: dict[str, list]


def submit_proof_table(
    db: Connection, catalog: Connection, draft: ProofDraft
) -> ProofTable:
    if not isinstance(draft.proof_id, str) or not draft.proof_id.strip():
        raise ValueError('proof_id must be a nonempty string')
    if not isinstance(draft.previews, dict):
        raise ValueError('previews must map names to actions')
    mapping = validate_entries(catalog, draft.entries)
    index = PrefixIndex(mapping)
    previews = {}
    for name, actions in draft.previews.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError('preview name must be a nonempty string')
        previews[name] = [asdict(result) for result in run_preview(index, actions)]
    return freeze_proof(db, ProofTable(draft.proof_id, mapping, previews))
