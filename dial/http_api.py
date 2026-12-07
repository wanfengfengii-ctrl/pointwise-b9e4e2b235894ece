import argparse
from contextlib import closing, contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from inspect import signature
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

from dial.activation import (
    commit_activation, find_activation, has_line, initialize_lines, read_current_version,
    stage_activation,
)
from dial.bridge import BRIDGE_POLICY, initialize_bridge
from dial.clock import advance_clock, initialize_clock, read_tick
from dial.operations import initialize_digit_operations, submit_digit
from dial.playout import initialize_playout, list_playback, read_playback
from dial.sessions import initialize_sessions, open_call, read_call, read_selection_result
from history.closeout import close_call
from history.lookup import get_call_history
from history.playback_log import initialize_playback_log
from history.receipts import initialize_close_receipts
from proofing.codebook import get_proof, initialize_proofs
from proofing.drafts import ProofDraft, submit_proof_table
from publication.cutover import CutoverDelivery
from publication.receipts import initialize_release_receipts, read_release_receipt
from publication.release import activate_release, release_status
from publication.versions import initialize_release_versions
from recordings.catalog import initialize_catalog
from recordings.intake import intake_recording
from recordings.lookup import get_recording

SAMPLES = Path(__file__).resolve().parents[1] / 'samples'


def _sample(name: str) -> list:
    return json.loads((SAMPLES / name).read_text(encoding='utf-8'))


def _identifier(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} must be a nonempty string')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise ValueError(f'{name} must be valid UTF-8') from error
    return value


def _selection_id(value) -> int:
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError('selection_id must be a positive integer')
    return value


class LocalCutover:
    def __init__(self, service, delivery: str = 'normal', probe: str = 'available'):
        self.service = service
        self.delivery_mode = delivery
        self.probe_mode = probe

    def send(self, receipt, version) -> CutoverDelivery:
        with self.service.transaction(self.service.phone) as db:
            stage_activation(
                db, receipt.operation_id, receipt.line_id, version.version,
                version.proof_id, version.mapping, uncertain=self.delivery_mode == 'hold_unknown',
            )
            if receipt.bridge_from_version is not None:
                db.execute('''
                    INSERT INTO bridge_transitions (
                        operation_id, line_id, from_version, to_version, bridge_policy
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (operation_id) DO NOTHING
                ''', (
                    receipt.operation_id, receipt.line_id, receipt.bridge_from_version,
                    version.version, BRIDGE_POLICY,
                ))
        if self.delivery_mode in ('hold', 'hold_unknown'):
            return CutoverDelivery(received=True)
        with self.service.transaction(self.service.phone) as db:
            outcome = commit_activation(db, receipt.operation_id, read_tick(db))
        if self.delivery_mode == 'lose_reply':
            return CutoverDelivery(received=True)
        return CutoverDelivery(received=True, outcome=outcome)

    def probe(self, operation_id: str):
        if self.probe_mode == 'blocked':
            return None
        with closing(self.service.connect(self.service.phone)) as db:
            return find_activation(db, operation_id)


class TourService:
    def __init__(self, directory: Path, assets: dict[str, str], allow_drill: bool):
        self.editorial = directory / 'editorial.sqlite3'
        self.phone = directory / 'telephone.sqlite3'
        self.assets = assets
        self.allow_drill = allow_drill
        self.routes = {
            'intake': self.intake,
            'recording': self.recording,
            'proof_table': self.proof_table,
            'proof_query': self.proof_query,
            'activate': self.activate,
            'status': self.status,
            'open_call': self.open_call,
            'digit': self.digit,
            'clock': self.clock,
            'selection': self.selection,
            'playback': self.playback,
            'close_call': self.close_call,
            'history_query': self.history_query,
        }

    @staticmethod
    def connect(path: Path) -> sqlite3.Connection:
        db = sqlite3.connect(path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db

    @contextmanager
    def transaction(self, path: Path, *, write: bool = True):
        with closing(self.connect(path)) as db, db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db

    def request(self, route: str, payload: dict) -> dict:
        handler = self.routes.get(route)
        if handler is None:
            raise KeyError(f'unknown route: {route}')
        if not isinstance(payload, dict):
            raise ValueError('request body must be a JSON object')
        try:
            parameters = signature(handler).bind(**payload)
        except TypeError as error:
            raise ValueError(str(error)) from error
        return handler(*parameters.args, **parameters.kwargs)

    def intake(self, recording_id, title, asset_id, content=None):
        _identifier(recording_id, 'recording_id')
        _identifier(title, 'title')
        _identifier(asset_id, 'asset_id')
        if content is None:
            content = self.assets.get(asset_id)
        with self.transaction(self.phone) as db:
            return asdict(intake_recording(db, recording_id, title, asset_id, content))

    def recording(self, version):
        with self.transaction(self.phone, write=False) as db:
            return asdict(get_recording(db, _identifier(version, 'version')))

    def proof_table(self, proof_id, entries, previews=None):
        draft = ProofDraft(_identifier(proof_id, 'proof_id'), entries, {} if previews is None else previews)
        with self.transaction(self.editorial) as db, self.transaction(self.phone, write=False) as catalog:
            return asdict(submit_proof_table(db, catalog, draft))

    def proof_query(self, proof_id):
        with self.transaction(self.editorial, write=False) as db:
            return asdict(get_proof(db, _identifier(proof_id, 'proof_id')))

    @staticmethod
    def _receipt_payload(receipt) -> dict:
        payload = receipt.response()
        if receipt.bridge_from_version is not None:
            payload['bridge'] = {
                'operation_id': receipt.operation_id,
                'from_version': receipt.bridge_from_version,
                'to_version': receipt.target_version,
            }
            payload['bridge_policy'] = BRIDGE_POLICY
        return payload

    def activate(
        self, operation_id, line_id, proof_id, transport='normal', bridge_from_version=None,
    ):
        _identifier(operation_id, 'operation_id')
        _identifier(line_id, 'line_id')
        _identifier(proof_id, 'proof_id')
        if bridge_from_version is not None:
            bridge_from_version = _identifier(bridge_from_version, 'bridge_from_version')
        if transport not in ('normal', 'hold', 'hold_unknown', 'lose_reply'):
            raise ValueError('unknown delivery mode')
        if transport != 'normal' and not self.allow_drill:
            raise ValueError('delivery controls require drill mode')
        with self.transaction(self.phone, write=False) as phone:
            if not has_line(phone, line_id):
                raise KeyError(f'unknown line: {line_id}')
        with closing(self.connect(self.editorial)) as db:
            existing = read_release_receipt(db, operation_id)
            if bridge_from_version is not None and existing is None:
                # The duty officer designates the edition actually published on
                # the phone line at intake.  A mismatch rejects the request
                # before any receipt or bridge state is created, so the line
                # keeps serving its current table and later legal swaps are
                # not blocked.  Replays of an already bound operation are
                # handled by the release receipt's parameter binding.
                with self.transaction(self.phone, write=False) as phone:
                    current = read_current_version(phone, line_id)
                if current is None:
                    raise ValueError(
                        'bridge activation requires an enabled published version on the line'
                    )
                if current.version != bridge_from_version:
                    raise ValueError(
                        f'bridge source version mismatch: line actually publishes '
                        f'{current.version}, not {bridge_from_version}'
                    )
            adapter = LocalCutover(self, delivery=transport)
            receipt = activate_release(
                db, adapter, operation_id, line_id, proof_id,
                bridge_from_version=bridge_from_version,
            )
            return self._receipt_payload(receipt)

    def status(self, operation_id, probe='available'):
        _identifier(operation_id, 'operation_id')
        if probe not in ('available', 'blocked'):
            raise ValueError('unknown probe mode')
        if probe == 'blocked' and not self.allow_drill:
            raise ValueError('probe controls require drill mode')
        with closing(self.connect(self.editorial)) as db:
            receipt = release_status(db, LocalCutover(self, probe=probe), operation_id)
            return self._receipt_payload(receipt)

    def open_call(self, call_id, line_id):
        _identifier(call_id, 'call_id')
        _identifier(line_id, 'line_id')
        with self.transaction(self.phone) as db:
            return asdict(open_call(db, call_id, line_id, read_tick(db)))

    def digit(self, call_id, operation_id, digit, tick=None):
        _identifier(call_id, 'call_id')
        _identifier(operation_id, 'operation_id')
        with self.transaction(self.phone) as db:
            return submit_digit(db, call_id, operation_id, digit, tick)

    def clock(self, tick):
        with self.transaction(self.phone) as db:
            return {'tick': tick, 'settled': advance_clock(db, tick)}

    def selection(self, call_id, selection_id):
        _identifier(call_id, 'call_id')
        with self.transaction(self.phone, write=False) as db:
            return read_selection_result(db, call_id, _selection_id(selection_id))

    def playback(self, call_id, selection_id=None):
        _identifier(call_id, 'call_id')
        with self.transaction(self.phone, write=False) as db:
            read_call(db, call_id)
            if selection_id is None:
                entries = list_playback(db, call_id)
            else:
                entry = read_playback(db, call_id, _selection_id(selection_id))
                entries = [entry] if entry is not None else []
            return {'playback': [asdict(entry) for entry in entries]}

    def close_call(self, call_id):
        _identifier(call_id, 'call_id')
        with self.transaction(self.phone) as db:
            return asdict(close_call(db, call_id, read_tick(db)))

    def history_query(self, call_id):
        _identifier(call_id, 'call_id')
        with self.transaction(self.phone, write=False) as db:
            return get_call_history(db, call_id)


def initialize_service(data_dir: str | Path, *, allow_drill: bool = False) -> TourService:
    directory = Path(data_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    recordings = _sample('recordings.json')
    assets = {item['asset_id']: item['content'] for item in recordings}
    service = TourService(directory, assets, allow_drill)
    with service.transaction(service.phone) as db:
        for initialize in (
            initialize_catalog, initialize_lines, initialize_bridge, initialize_sessions,
            initialize_playout, initialize_clock, initialize_digit_operations,
            initialize_close_receipts, initialize_playback_log,
        ):
            initialize(db)
    with service.transaction(service.editorial) as db:
        initialize_proofs(db)
        initialize_release_versions(db)
        initialize_release_receipts(db)
    for item in recordings:
        service.request('intake', item)
    return service


class TourRequestHandler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        try:
            length = int(self.headers['Content-Length'])
            if length < 0:
                raise ValueError('negative content length')
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except (TypeError, ValueError):
            self._json(400, {'error': 'invalid_json', 'message': 'expected a JSON request body'})
            return
        try:
            result = self.server.service.request(self.path.removeprefix('/'), payload)
        except KeyError as error:
            self._json(404, {'error': 'not_found', 'message': error.args[0]})
        except ValueError as error:
            self._json(422, {'error': 'invalid_request', 'message': str(error)})
        else:
            self._json(200, result)


def build_http_server(service: TourService, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(('127.0.0.1', port), TourRequestHandler)
    server.service = service
    return server


def _demo(port: int) -> None:
    def request(route, **body):
        url = f'http://127.0.0.1:{port}/{route}'
        data = json.dumps(body).encode('utf-8')
        with urlopen(Request(url, data=data, headers={'Content-Type': 'application/json'}), timeout=5) as response:
            return json.load(response)

    def activate(number, proof, mode='normal'):
        return request('activate', operation_id=number, line_id='museum', proof_id=proof, transport=mode)

    def press(call, operation, digit):
        return request('digit', call_id=call, operation_id=operation, digit=digit)

    for proof in _sample('proofs.json'):
        request('proof_table', **proof)
    original = activate('opening', 'old')
    request('clock', tick=10)
    request('open_call', call_id='A', line_id='museum')
    first = press('A', 'first', '2')
    activate('change', 'new', 'hold')
    before = request('status', operation_id='change')
    request('clock', tick=11)
    activate('change', 'new', 'lose_reply')
    lost = request('status', operation_id='change', probe='blocked')
    old = press('A', 'second', '3')['playback']
    request('open_call', call_id='B', line_id='museum')
    press('B', 'first', '2')
    new = press('B', 'second', '4')['playback']
    confirmed = request('status', operation_id='change')
    request('close_call', call_id='A')
    history = request('history_query', call_id='A')['playback']
    expected = {
        'before': 'pending', 'lost': 'pending', 'deadline': 12,
        'old': ['version:old', 'rec:B'], 'new': ['version:new', 'rec:D'],
    }
    actual = {
        'before': before['state'], 'lost': lost['state'], 'deadline': first['selection']['deadline'],
        'old': [old['version'], old['recording_version']],
        'new': [new['version'], new['recording_version']],
    }
    downstream_expected = {'confirmed': ['active', 'version:new', 11], 'history': [[1, 'version:old', 'rec:B']]}
    downstream_actual = {
        'confirmed': [confirmed['state'], confirmed['version'], confirmed['applied_tick']],
        'history': [[item['sequence'], item['version'], item['recording_version']] for item in history],
    }
    if original['state'] != 'active' or actual != expected or downstream_actual != downstream_expected:
        raise RuntimeError(f'demo business result differs: {actual}, {downstream_actual}')
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'l3',
        'input': {'old': {'2': 'rec:A', '23': 'rec:B'}, 'new': {'2': 'rec:C', '24': 'rec:D'}, 'first': 10, 'apply': 11},
        'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['publication/cutover.py', 'dial/activation.py', 'dial/sessions.py', 'history/closeout.py'],
        'oracle': '手算 10+2=12，11 拍补旧 3 查旧表，实切后从新表查 24，再按实播顺序核对封存。',
    }, ensure_ascii=False))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description='Yuqiao oral-history telephone tour')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--data-dir', required=True)
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--allow-drill', action='store_true')
    commands.add_parser('demo')
    args = parser.parse_args(argv)
    if args.command == 'serve':
        service = initialize_service(args.data_dir, allow_drill=args.allow_drill)
        with build_http_server(service, args.port) as server:
            print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return
    else:
        with TemporaryDirectory(prefix='yuqiao-tour-') as directory:
            service = initialize_service(directory, allow_drill=True)
            with build_http_server(service) as server:
                thread = Thread(target=server.serve_forever)
                thread.start()
                try:
                    _demo(server.server_port)
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == '__main__':
    main()
