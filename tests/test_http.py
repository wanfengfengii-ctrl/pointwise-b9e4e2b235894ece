import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from dial.http_api import build_http_server
from tests.support import TourCase


class HttpTests(TourCase):
    def test_public_cutover_through_history(self):
        with build_http_server(self.service) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                self.exercise_http(server.server_port)
            finally:
                server.shutdown()
                thread.join()

    def exercise_http(self, port):
        def send(route, **body):
            url = f'http://127.0.0.1:{port}/{route}'
            data = json.dumps(body).encode('utf-8')
            request = Request(url, data=data, headers={'Content-Type': 'application/json'})
            with urlopen(request, timeout=5) as response:
                self.assertEqual(response.headers.get_content_type(), 'application/json')
                return json.load(response)

        def activate(number, proof, transport='normal'):
            return send('activate', operation_id=number, proof_id=proof, line_id='museum', transport=transport)

        for proof_id in ('old', 'new'):
            send('proof_table', **self.proofs[proof_id])
        self.assertEqual(activate('opening', 'old')['state'], 'active')
        send('open_call', call_id='A', line_id='museum')
        start = send('digit', call_id='A', operation_id='one', digit='2', tick=10)
        self.assertEqual((start['state'], start['selection']['deadline']), ('waiting', 12))
        self.assertEqual(activate('swap', 'new', 'hold')['state'], 'pending')
        self.assertEqual(send('status', operation_id='swap')['version'], None)
        send('clock', tick=11)
        self.assertEqual(activate('swap', 'new', 'lose_reply')['state'], 'pending')
        self.assertEqual(send('status', operation_id='swap', probe='blocked')['state'], 'pending')
        old = send('digit', call_id='A', operation_id='two', digit='3')['playback']
        self.assertEqual((old['version'], old['recording_version'], old['sequence']), ('version:old', 'rec:B', 1))
        send('open_call', call_id='B', line_id='museum')
        send('digit', call_id='B', operation_id='one', digit='2')
        new = send('digit', call_id='B', operation_id='two', digit='4')['playback']
        self.assertEqual((new['version'], new['recording_version']), ('version:new', 'rec:D'))
        with self.assertRaises(HTTPError) as rejected:
            send('digit', call_id='A', operation_id='two', digit='2')
        with rejected.exception as response:
            self.assertEqual(response.code, 422)
            self.assertIn('different digit', json.load(response)['message'])
        receipt = send('status', operation_id='swap')
        self.assertEqual((receipt['state'], receipt['version'], receipt['applied_tick']), ('active', 'version:new', 11))
        closed = send('close_call', call_id='A')
        self.assertEqual(send('history_query', call_id='A'), {
            'state': 'closed', 'receipt': closed, 'playback': [old],
        })
        with self.assertRaises(HTTPError) as missing:
            send('status', operation_id='unregistered')
        with missing.exception as response:
            self.assertEqual(response.code, 404)
            self.assertEqual(json.load(response)['error'], 'not_found')
