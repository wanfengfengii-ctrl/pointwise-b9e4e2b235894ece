import json

from tests.support import TourCase


class DialTests(TourCase):
    def test_single_version(self):
        self.old_table()
        self.open_call()
        first = self.digit('one', '2', tick=10)
        self.assertEqual(first['state'], 'waiting')
        self.assertIsNone(first['playback'])
        self.assertEqual(first['selection']['deadline'], 12)
        result = self.digit('two', '3', tick=11)
        self.assertEqual(result['selection']['selection_id'], first['selection']['selection_id'])
        playback = result['playback']
        self.assertEqual((playback['digits'], playback['recording_version'], playback['sequence']), (
            '23', 'rec:B', 1,
        ))
        self.assertEqual(self.playback(), [playback])

    def test_prefix_wait(self):
        self.request('proof_table', proof_id='deep-prefix', entries=[
            ['2', 'rec:A'], ['23', 'rec:B'], ['234', 'rec:C'],
        ])
        self.activate('opening', 'deep-prefix')
        self.open_call()
        first = self.digit('one', '2', tick=10)
        continued = self.digit('two', '3', tick=11)
        self.assertEqual((continued['state'], continued['selection']['deadline']), ('waiting', 12))
        self.assertEqual(first['selection']['selection_id'], continued['selection']['selection_id'])
        self.assertEqual(self.playback(), [])
        self.digit('late', '4', tick=12)
        self.assertEqual([item['recording_version'] for item in self.playback()], ['rec:B'])

    def test_timeout_wins_tie(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2', tick=10)
        late = self.digit('late', '3', tick=12)
        old = self.request('selection', call_id='A', selection_id=1)
        expected = ['played', 'rec:A', 12, 'unselected', 2]
        actual = [old['state'], old['playback']['recording_version'], old['resolved_tick'],
                  late['state'], late['selection']['selection_id']]
        self.assertEqual(actual, expected)
        self.assertEqual(self.clock(12)['settled'], [])
        self.assertEqual(self.playback(), [old['playback']])
        self.close_call()
        downstream = [item['recording_version'] for item in self.history()['playback']]
        self.assertEqual(downstream, ['rec:A'])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'l2', 'input': {'digits': ['2', '3'], 'ticks': [10, 12]},
            'expected': expected, 'actual': actual,
            'downstream_expected': ['rec:A'], 'downstream_actual': downstream,
            'code_paths': ['dial/clock.py', 'dial/operations.py', 'dial/sessions.py', 'history/closeout.py'],
            'oracle': '10+2 的同拍先按完整短码 2 结算，3 另起为空，封存只有甲。',
        }, ensure_ascii=False))

    def test_reopen_on_deadline(self):
        self.old_table()
        self.open_call()
        first = self.digit('one', '2', tick=10)
        self.put_proof('new')
        self.activate('swap', 'new')
        self.restart()
        late = self.digit('late', '3', tick=12)
        self.assertEqual(late['selection']['version'], 'version:new')
        old = self.digit('one', '2', tick=10)
        self.assertEqual(old['selection']['selection_id'], first['selection']['selection_id'])
        self.assertEqual((old['selection']['deadline'], old['playback']['version'],
                          old['playback']['recording_version'], old['playback']['tick']), (
            12, 'version:old', 'rec:A', 12,
        ))
        self.assertEqual(self.digit('late', '3', tick=12), late)
        self.assertEqual(self.playback(), [old['playback']])

    def test_prefix_without_short_code(self):
        self.request('proof_table', proof_id='long-only', entries=[['23', 'rec:B']])
        self.activate('opening', 'long-only')
        self.open_call()
        self.assertEqual(self.digit('one', '2', tick=10)['state'], 'waiting')
        settled = self.clock(19)['settled']
        self.assertEqual([(item['state'], item['resolved_tick'], item['playback']) for item in settled], [
            ('unselected', 12, None),
        ])
        self.assertEqual(self.playback(), [])
        self.assertEqual(self.clock(19)['settled'], [])
        with self.assertRaisesRegex(ValueError, 'cannot move back'):
            self.clock(18)

    def test_same_tick_has_stable_call_order(self):
        self.old_table()
        for call_id in ('B', 'A'):
            self.open_call(call_id)
            self.digit('one', '2', call_id=call_id, tick=10)
        due = self.clock(12)['settled']
        self.assertEqual([(item['selection']['call_id'], item['selection']['selection_id'],
                           item['playback']['recording_version']) for item in due], [
            ('A', 1, 'rec:A'), ('B', 1, 'rec:A'),
        ])
