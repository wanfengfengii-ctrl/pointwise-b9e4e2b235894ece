import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dial.http_api import initialize_service

SAMPLES = Path(__file__).resolve().parents[1] / 'samples'


class TourCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='yuqiao-test-')
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.restart()
        self.proofs = {
            item['proof_id']: item
            for item in json.loads((SAMPLES / 'proofs.json').read_text(encoding='utf-8'))
        }

    def restart(self):
        self.service = initialize_service(self.directory, allow_drill=True)

    def request(self, route, **payload):
        return self.service.request(route, payload)

    def put_proof(self, proof_id):
        return self.request('proof_table', **self.proofs[proof_id])

    def activate(self, operation, proof, transport='normal'):
        return self.request(
            'activate', operation_id=operation, line_id='museum', proof_id=proof, transport=transport,
        )

    def status(self, operation, probe='available'):
        return self.request('status', operation_id=operation, probe=probe)

    def old_table(self):
        self.put_proof('old')
        result = self.activate('opening', 'old')
        self.assertEqual((result['state'], result['version']), ('active', 'version:old'))
        return result

    def open_call(self, call_id='A'):
        return self.request('open_call', call_id=call_id, line_id='museum')

    def digit(self, operation, digit, *, call_id='A', tick=None):
        return self.request('digit', call_id=call_id, operation_id=operation, digit=digit, tick=tick)

    def clock(self, tick):
        return self.request('clock', tick=tick)

    def playback(self, call_id='A'):
        return self.request('playback', call_id=call_id)['playback']

    def close_call(self, call_id='A'):
        return self.request('close_call', call_id=call_id)

    def history(self, call_id='A'):
        return self.request('history_query', call_id=call_id)
