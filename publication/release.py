from sqlite3 import Connection

from publication.cutover import (
    ActivationEvidence, CutoverTransport, deliver_cutover, reconcile_cutover,
)
from publication.receipts import (
    ReleaseReceipt, confirm_release, read_release_receipt, reserve_release,
)
from publication.versions import get_release_version, issue_version


def _finish(
    db: Connection, receipt: ReleaseReceipt, evidence: ActivationEvidence | None
) -> ReleaseReceipt:
    if evidence is None:
        return read_release_receipt(db, receipt.operation_id) or receipt
    with db:
        db.execute('BEGIN IMMEDIATE')
        return confirm_release(db, receipt.operation_id, evidence.applied_tick)


def activate_release(
    db: Connection, transport: CutoverTransport, operation_id: str, line_id: str, proof_id: str,
    bridge_from_version: str | None = None,
) -> ReleaseReceipt:
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_release_receipt(db, operation_id)
        if existing is None:
            version = issue_version(db, proof_id)
        else:
            version = get_release_version(db, existing.target_version)
        receipt = reserve_release(
            db, operation_id, line_id, proof_id, version.version,
            bridge_from_version=bridge_from_version,
        )
    if receipt.applied_tick is not None:
        return receipt
    return _finish(db, receipt, deliver_cutover(transport, receipt, version))


def release_status(db: Connection, transport: CutoverTransport, operation_id: str) -> ReleaseReceipt:
    receipt = read_release_receipt(db, operation_id)
    if receipt is None:
        raise KeyError(f'unknown activation: {operation_id}')
    if receipt.applied_tick is not None:
        return receipt
    return _finish(db, receipt, reconcile_cutover(transport, receipt))
