from tests.support import TourCase


class HistoryTests(TourCase):
    def test_history_after_reopen(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2', tick=10)
        playback = self.digit('two', '3', tick=11)['playback']
        receipt = self.close_call()
        self.put_proof('new')
        self.activate('swap', 'new')
        self.restart()
        self.assertEqual(self.close_call(), receipt)
        history = self.history()
        self.assertEqual(history, {'state': 'closed', 'receipt': receipt, 'playback': [playback]})
        self.assertEqual((playback['selection_id'], playback['version'], playback['recording_version'],
                          playback['sequence'], playback['tick']), (1, 'version:old', 'rec:B', 1, 11))
        self.open_call('B')
        self.assertEqual(self.digit('one', '2', call_id='B')['selection']['version'], 'version:new')

    def test_playback_order(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2', tick=10)
        long = self.digit('two', '3', tick=11)['playback']
        self.digit('short', '2', tick=12)
        short = self.clock(14)['settled'][0]['playback']
        self.close_call()
        self.restart()
        history = self.history()['playback']
        self.assertEqual(history, [long, short])
        self.assertEqual([(item['sequence'], item['digits'], item['recording_version']) for item in history], [
            (1, '23', 'rec:B'), (2, '2', 'rec:A'),
        ])

    def test_pending_selection(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2', tick=10)
        long = self.digit('two', '3', tick=11)['playback']
        pending = self.digit('short', '2', tick=12)
        receipt = self.close_call()
        self.assertEqual(receipt['playback_count'], 1)
        self.assertEqual(self.clock(14)['settled'], [])
        stopped = self.request('selection', call_id='A', selection_id=pending['selection']['selection_id'])
        self.assertEqual((stopped['state'], stopped['playback']), ('closed', None))
        self.assertEqual(self.playback(), [long])
        self.assertEqual(self.history()['playback'], [long])
        with self.assertRaisesRegex(ValueError, 'call is closed'):
            self.digit('short', '2')

    def test_query_before_close(self):
        self.open_call()
        self.assertEqual(self.history(), {'state': 'not_ready', 'call_id': 'A'})
        with self.assertRaises(KeyError):
            self.close_call('unknown')
        first = self.close_call()
        self.clock(5)
        self.assertEqual(self.close_call(), first)
        self.assertEqual(self.history(), {'state': 'closed', 'receipt': first, 'playback': []})

    def test_repeated_init(self):
        self.old_table()
        user = self.request('intake', recording_id='X', title='访谈', asset_id='visitor', content='自存访谈')
        proof = self.request('proof_table', proof_id='custom', entries=[['7', 'rec:X']])
        self.open_call('sealed')
        self.digit('one', '2', call_id='sealed', tick=7)
        self.digit('two', '3', call_id='sealed', tick=8)
        self.close_call('sealed')
        sealed = self.history('sealed')
        self.open_call('A')
        self.digit('one', '2', tick=8)
        self.digit('two', '3')
        waiting = self.digit('three', '2', tick=9)
        pending = self.activate('custom-release', 'custom', 'hold')
        self.restart()
        self.restart()
        self.assertEqual(self.request('recording', version='rec:X'), user)
        self.assertEqual(self.request('proof_query', proof_id='custom'), proof)
        self.assertEqual(self.history('sealed'), sealed)
        self.assertEqual(self.status('custom-release'), pending)
        self.assertEqual(self.digit('three', '2'), waiting)
        with self.assertRaisesRegex(ValueError, 'cannot move back'):
            self.clock(8)
        confirmed = self.activate('custom-release', 'custom')
        self.assertEqual(confirmed['applied_tick'], 9)
        self.digit('new', '7', tick=11)
        self.assertEqual([(item['sequence'], item['recording_version']) for item in self.playback()], [
            (1, 'rec:B'), (2, 'rec:A'), (3, 'rec:X'),
        ])

    def test_changed_digit_replay(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2')
        original = self.digit('two', '3')['playback']
        with self.assertRaisesRegex(ValueError, 'different digit'):
            self.digit('two', '2')
        self.assertEqual(self.close_call()['playback_count'], 1)
        self.assertEqual(self.history()['playback'], [original])

    def test_same_operation(self):
        self.old_table()
        self.open_call()
        self.digit('one', '2', tick=10)
        result = self.digit('two', '3', tick=11)
        self.restart()
        self.assertEqual(self.digit('two', '3', tick=11), result)
        with self.assertRaisesRegex(ValueError, 'different digit'):
            self.digit('two', '2', tick=11)
        self.close_call()
        self.assertEqual(self.history()['playback'], [result['playback']])
