from dataclasses import dataclass
import json
from sqlite3 import Connection


@dataclass(frozen=True)
class ActivationOutcome:
    operation_id: str
    line_id: str
    version: str
    applied_tick: int


@dataclass(frozen=True)
class InstalledVersion:
    version: str
    proof_id: str
    mapping: dict[str, str]


def initialize_lines(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS installed_versions (
            version TEXT PRIMARY KEY, proof_id TEXT NOT NULL, mapping TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS lines (
            line_id TEXT PRIMARY KEY, active_version TEXT REFERENCES installed_versions,
            uncertain_operation TEXT
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS activation_inbox (
            operation_id TEXT PRIMARY KEY, line_id TEXT NOT NULL REFERENCES lines,
            version TEXT NOT NULL, proof_id TEXT NOT NULL, mapping TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS activations (
            operation_id TEXT PRIMARY KEY REFERENCES activation_inbox,
            line_id TEXT NOT NULL REFERENCES lines,
            version TEXT NOT NULL REFERENCES installed_versions, applied_tick INTEGER NOT NULL
        )
    ''')
    db.execute("INSERT INTO lines (line_id) VALUES ('museum') ON CONFLICT DO NOTHING")


def has_line(db: Connection, line_id: str) -> bool:
    return db.execute('SELECT 1 FROM lines WHERE line_id = ?', (line_id,)).fetchone() is not None


def find_activation(db: Connection, operation_id: str) -> ActivationOutcome | None:
    row = db.execute('SELECT * FROM activations WHERE operation_id = ?', (operation_id,)).fetchone()
    return ActivationOutcome(**dict(row)) if row is not None else None


def stage_activation(
    db: Connection, operation_id: str, line_id: str, version: str,
    proof_id: str, mapping: dict[str, str], *, uncertain: bool = False,
) -> None:
    payload = (operation_id, line_id, version, proof_id, json.dumps(mapping, sort_keys=True))
    db.execute('''
        INSERT INTO activation_inbox VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (operation_id) DO NOTHING
    ''', payload)
    staged = db.execute('''
        SELECT * FROM activation_inbox WHERE operation_id = ?
    ''', (operation_id,)).fetchone()
    if tuple(staged) != payload:
        raise ValueError('telephone receipt has different activation parameters')
    if uncertain and find_activation(db, operation_id) is None:
        db.execute('UPDATE lines SET uncertain_operation = ? WHERE line_id = ?', (
            operation_id, line_id,
        ))


def commit_activation(db: Connection, operation_id: str, tick: int) -> ActivationOutcome:
    existing = find_activation(db, operation_id)
    if existing is not None:
        return existing
    staged = db.execute('''
        SELECT * FROM activation_inbox WHERE operation_id = ?
    ''', (operation_id,)).fetchone()
    if staged is None:
        raise KeyError(f'telephone has no receipt for activation: {operation_id}')
    line_id, version = staged['line_id'], staged['version']
    current = db.execute('SELECT uncertain_operation FROM lines WHERE line_id = ?', (line_id,)).fetchone()
    if current['uncertain_operation'] not in (None, operation_id):
        raise ValueError('line is awaiting another activation')
    db.execute('''
        INSERT INTO installed_versions VALUES (?, ?, ?) ON CONFLICT (version) DO NOTHING
    ''', (version, staged['proof_id'], staged['mapping']))
    installed = read_installed_version(db, version)
    if (installed.proof_id, installed.mapping) != (staged['proof_id'], json.loads(staged['mapping'])):
        raise ValueError('installed version conflicts with the delivered version')
    db.execute('UPDATE lines SET active_version = ?, uncertain_operation = NULL WHERE line_id = ?', (
        version, line_id,
    ))
    db.execute('INSERT INTO activations VALUES (?, ?, ?, ?)', (operation_id, line_id, version, tick))
    return ActivationOutcome(operation_id, line_id, version, tick)


def read_installed_version(db: Connection, version: str) -> InstalledVersion:
    row = db.execute('SELECT * FROM installed_versions WHERE version = ?', (version,)).fetchone()
    if row is None:
        raise KeyError(f'telephone version is not installed: {version}')
    return InstalledVersion(version, row['proof_id'], json.loads(row['mapping']))


def read_current_version(db: Connection, line_id: str) -> InstalledVersion | None:
    row = db.execute('SELECT * FROM lines WHERE line_id = ?', (line_id,)).fetchone()
    if row is None:
        raise KeyError(f'unknown line: {line_id}')
    if row['uncertain_operation'] is not None or row['active_version'] is None:
        return None
    return read_installed_version(db, row['active_version'])
