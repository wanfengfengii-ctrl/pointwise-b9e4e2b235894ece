from hashlib import sha256
import json

from tests.support import TourCase


class ProofingTests(TourCase):
    def test_preview_short_and_long(self):
        proof = self.put_proof('old')
        previews = proof['previews']
        waiting = previews['short'][0]
        self.assertEqual((waiting['state'], waiting['deadline'], waiting['short_match'], waiting['longer']), (
            'waiting', 2, 'rec:A', ['23'],
        ))
        actual = [
            [previews[name][-1][key] for key in ('tick', 'state', 'recording_version')]
            for name in ('short', 'long', 'empty')
        ]
        expected = [[2, 'played', 'rec:A'], [1, 'played', 'rec:B'], [0, 'unselected', None]]
        self.assertEqual(actual, expected)
        self.assertEqual(self.request('proof_query', proof_id='old'), proof)
        self.activate('opening', 'old')
        self.open_call()
        self.digit('one', '2', tick=10)
        playback = self.digit('two', '3', tick=11)['playback']
        downstream = [playback['version'], playback['recording_version'], playback['tick']]
        self.assertEqual(downstream, ['version:old', 'rec:B', 11])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'p1', 'input': self.proofs['old'], 'expected': expected, 'actual': actual,
            'downstream_expected': ['version:old', 'rec:B', 11], 'downstream_actual': downstream,
            'code_paths': ['proofing/preview.py', 'proofing/codebook.py', 'dial/selection.py'],
            'oracle': '按旧表手查短码 2、长码 23 和空码 9，再核对实际通话的长码。',
        }, ensure_ascii=False))

    def test_fixed_recording(self):
        proof = self.put_proof('old')
        recording_id = proof['previews']['short'][-1]['recording_version']
        recording = self.request('recording', version=recording_id)
        content = '甲：老榆桥早班渡口的铃声。'
        digest = sha256(content.encode('utf-8')).hexdigest()
        self.assertEqual((recording_id, recording['asset_id'], recording['content'], recording['digest']), (
            'rec:A', 'bridge', content, digest,
        ))
        self.restart()
        self.assertEqual(self.request('recording', version='rec:A'), recording)
        self.assertEqual(self.request('proof_query', proof_id='old'), proof)

    def test_preview_isolation(self):
        self.old_table()
        self.open_call()
        original = self.digit('one', '2', tick=10)['selection']
        preview = self.put_proof('new')
        self.assertEqual(preview['previews']['short'][-1]['recording_version'], 'rec:C')
        self.assertEqual(self.playback(), [])
        self.assertEqual(self.clock(10)['settled'], [])
        selection = self.request('selection', call_id='A', selection_id=1)
        self.assertEqual(selection['selection'], original)
        self.assertEqual(selection['state'], 'waiting')
        playback = self.digit('two', '3', tick=11)['playback']
        self.assertEqual(playback['recording_version'], 'rec:B')

    def test_duplicate_code_rejected(self):
        self.old_table()
        with self.assertRaisesRegex(ValueError, 'different recording targets'):
            self.request('proof_table', proof_id='bad', entries=[['2', 'rec:A'], ['2', 'rec:C']])
        with self.assertRaises(KeyError):
            self.request('proof_query', proof_id='bad')
        self.open_call()
        self.digit('one', '2')
        self.assertEqual(self.digit('two', '3')['playback']['recording_version'], 'rec:B')

    def test_recording_conflict(self):
        old = self.put_proof('old')
        with self.assertRaisesRegex(ValueError, 'original is missing'):
            self.request('intake', recording_id='Z', title='缺件', asset_id='missing')
        with self.assertRaisesRegex(ValueError, 'conflicts with its fixed original'):
            self.request('intake', recording_id='A', title='甲', asset_id='market')
        same = self.request('intake', recording_id='A', title='甲', asset_id='bridge')
        self.assertEqual(same['asset_id'], 'bridge')
        self.assertEqual(same['version'], 'rec:A')
        self.assertEqual(self.request('proof_query', proof_id='old'), old)

    def test_missing_recording(self):
        with self.assertRaisesRegex(ValueError, 'unknown recording version'):
            self.request('proof_table', proof_id='bad', entries=[['23', 'rec:Z']])
        with self.assertRaises(KeyError):
            self.request('proof_query', proof_id='bad')
        with self.assertRaisesRegex(ValueError, 'requires a fixed proof'):
            self.activate('bad-release', 'bad')
        with self.assertRaises(KeyError):
            self.status('bad-release')

    def test_leading_zero_and_duplicate_same_target(self):
        proof = self.request('proof_table', proof_id='zeros', entries=[
            ['02', 'rec:A'], ['02', 'rec:A'], ['2', 'rec:B'],
        ])
        self.assertEqual(proof['mapping'], {'02': 'rec:A', '2': 'rec:B'})
        self.activate('zeros-release', 'zeros')
        self.open_call()
        self.assertEqual(self.digit('zero', '0')['state'], 'waiting')
        self.assertEqual(self.digit('two', '2')['playback']['recording_version'], 'rec:A')
