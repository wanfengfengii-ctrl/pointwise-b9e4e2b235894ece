"""Common-selection (bridge) rules for a code switch caught between editions.

A bridge transition is designated on ``/activate`` with
``bridge_from_version``: the edition the telephone line actually publishes at
intake time (``from_version``) and the newly received proof edition
(``to_version``, determined by ``proof_id``).  While the new edition has been
received but the phone-side cutover has not committed, first keys may open a
common round only when the two fixed tables agree on the current-beat result
in the sense described by BRIDGE.md:

* both tables are still waiting and share the same deadline beat;
* both play the same fixed recording version at the current beat; or
* both select nothing.

Continuation keys of a common round are checked against both tables with the
same comparison; a disagreement rejects the key with :class:`BridgeDivergence`
(HTTP 422) and leaves the round untouched.  At the deadline beat the round is
settled first and plays only when both tables resolve to the same fixed
recording version; otherwise it ends ``unselected``.

The museum publishes one uniform policy.  ``joint`` keeps every common round
on both tables until its own settlement, even if the bridge cutover commits
mid-round.  The alternative ``target`` policy is not selected by this service;
the announced ``bridge_policy`` field is the single source clients and drills
branch on.
"""

from dataclasses import dataclass
from sqlite3 import Connection

from proofing.prefixes import PrefixIndex, WAIT_TICKS

#: The single bridge policy adopted by this service.
BRIDGE_POLICY = 'joint'


class BridgeDivergence(ValueError):
    """The two fixed tables give incompatible current-beat results."""


def ensure_column(db: Connection, table: str, column: str, declaration: str) -> None:
    """Add a column to an older database that was created before bridging."""
    columns = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
    if column not in columns:
        db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')


def initialize_bridge(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS bridge_transitions (
            operation_id TEXT PRIMARY KEY REFERENCES activation_inbox(operation_id),
            line_id TEXT NOT NULL REFERENCES lines(line_id),
            from_version TEXT NOT NULL,
            to_version TEXT NOT NULL,
            bridge_policy TEXT NOT NULL
        )
    ''')


@dataclass(frozen=True)
class BridgeTransition:
    operation_id: str
    line_id: str
    from_version: str
    to_version: str
    bridge_policy: str

    def info(self) -> dict:
        """The bridge object carried by rounds, selections and receipts."""
        return {
            'operation_id': self.operation_id,
            'from_version': self.from_version,
            'to_version': self.to_version,
        }


def _transition(row) -> BridgeTransition:
    return BridgeTransition(**dict(row))


def find_open_bridge(db: Connection, line_id: str) -> BridgeTransition | None:
    """Return the line's bridge whose phone cutover has not committed yet.

    A bridge row exists as soon as the bridge activation is delivered to the
    phone inbox.  Once ``activations`` records the actual cutover beat the new
    edition is live and later first keys are ordinary single-version rounds.
    """
    row = db.execute('''
        SELECT b.* FROM bridge_transitions b
        WHERE b.line_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM activations a WHERE a.operation_id = b.operation_id
          )
        ORDER BY b.rowid DESC
        LIMIT 1
    ''', (line_id,)).fetchone()
    return _transition(row) if row is not None else None


def find_bridge(db: Connection, operation_id: str) -> BridgeTransition | None:
    row = db.execute(
        'SELECT * FROM bridge_transitions WHERE operation_id = ?',
        (operation_id,),
    ).fetchone()
    return _transition(row) if row is not None else None


@dataclass(frozen=True)
class JointVerdict:
    kind: str  # 'waiting' | 'played' | 'unselected'
    deadline: int | None
    recording_version: str | None


def prospective(index: PrefixIndex, digits: str, tick: int, deadline: int | None) -> tuple:
    """Mirror ``dial.selection._resolve`` without persisting anything."""
    match = index.classify(digits)
    if match.longer:
        return ('waiting', deadline if deadline is not None else tick + WAIT_TICKS)
    return ('terminal', match.complete)


def joint_verdict(
    index_from: PrefixIndex,
    index_to: PrefixIndex,
    digits: str,
    tick: int,
    deadline: int | None = None,
) -> JointVerdict | None:
    """Compare the two tables' current-beat result for ``digits``.

    Returns ``None`` when the tables diverge and the key must not be accepted
    as a common-round key.
    """
    left = prospective(index_from, digits, tick, deadline)
    right = prospective(index_to, digits, tick, deadline)
    if left[0] == 'waiting' and right[0] == 'waiting':
        if left[1] != right[1]:
            return None
        return JointVerdict('waiting', left[1], None)
    if left[0] == 'terminal' and right[0] == 'terminal' and left[1] == right[1]:
        if left[1] is None:
            return JointVerdict('unselected', deadline, None)
        return JointVerdict('played', deadline, left[1])
    return None


def deadline_joint_recording(index_from: PrefixIndex, index_to: PrefixIndex, digits: str) -> str | None:
    """Settle a common round at its deadline beat using complete codes only."""
    recording_from = index_from.classify(digits).complete
    recording_to = index_to.classify(digits).complete
    if recording_from is not None and recording_from == recording_to:
        return recording_from
    return None
