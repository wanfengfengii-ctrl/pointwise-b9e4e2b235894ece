from dataclasses import dataclass
from typing import Protocol

from publication.receipts import ReleaseReceipt
from publication.versions import ReleaseVersion


class ActivationEvidence(Protocol):
    operation_id: str
    line_id: str
    version: str
    applied_tick: int


@dataclass(frozen=True)
class CutoverDelivery:
    received: bool
    outcome: ActivationEvidence | None = None


class CutoverTransport(Protocol):
    def send(self, receipt: ReleaseReceipt, version: ReleaseVersion) -> CutoverDelivery: ...

    def probe(self, operation_id: str) -> ActivationEvidence | None: ...


def _verified(receipt: ReleaseReceipt, outcome: ActivationEvidence | None) -> ActivationEvidence | None:
    if outcome is None:
        return None
    if (outcome.operation_id, outcome.line_id, outcome.version) != (
        receipt.operation_id, receipt.line_id, receipt.target_version
    ):
        return None
    return outcome


def deliver_cutover(
    transport: CutoverTransport, receipt: ReleaseReceipt, version: ReleaseVersion
) -> ActivationEvidence | None:
    delivery = transport.send(receipt, version)
    return _verified(receipt, delivery.outcome)


def reconcile_cutover(
    transport: CutoverTransport, receipt: ReleaseReceipt
) -> ActivationEvidence | None:
    return _verified(receipt, transport.probe(receipt.operation_id))
