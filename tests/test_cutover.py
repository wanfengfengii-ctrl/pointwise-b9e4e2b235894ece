from tests.support import TourCase


class CutoverTests(TourCase):
    def test_lost_cutover_reply(self):
        self.old_table()
        self.put_proof('new')
        self.open_call('A')
        first = self.digit('one', '2', tick=10)
        self.clock(11)
        lost = self.activate('swap', 'new', 'lose_reply')
        self.assertEqual((lost['state'], lost['version']), ('pending', None))
        self.restart()
        self.assertEqual(self.status('swap', probe='blocked'), lost)
        old = self.digit('two', '3')['playback']
        self.open_call('B')
        new_first = self.digit('one', '2', call_id='B')
        new = self.digit('two', '4', call_id='B')['playback']
        self.assertEqual((old['selection_id'], old['version'], old['recording_version']), (
            first['selection']['selection_id'], 'version:old', 'rec:B',
        ))
        self.assertEqual(new_first['selection']['version'], 'version:new')
        self.assertEqual((new['selection_id'], new['version'], new['recording_version']), (
            new_first['selection']['selection_id'], 'version:new', 'rec:D',
        ))
        confirmed = self.status('swap')
        self.assertEqual((confirmed['operation_id'], confirmed['state'], confirmed['version'],
                          confirmed['applied_tick']), ('swap', 'active', 'version:new', 11))
        self.assertEqual(self.activate('swap', 'new'), confirmed)
        self.assertEqual(self.playback('A'), [old])
        self.assertEqual(self.playback('B'), [new])

    def test_before_apply(self):
        self.old_table()
        self.put_proof('new')
        self.assertEqual(self.activate('swap', 'new', 'hold')['state'], 'pending')
        self.restart()
        pending = self.status('swap')
        self.assertEqual((pending['state'], pending['version'], pending['applied_tick']), ('pending', None, None))
        self.open_call('H')
        first = self.digit('one', '2', call_id='H', tick=10)
        old = self.digit('two', '3', call_id='H')['playback']
        self.assertEqual((first['selection']['version'], old['recording_version']), ('version:old', 'rec:B'))
        confirmed = self.activate('swap', 'new')
        self.assertEqual((confirmed['state'], confirmed['applied_tick']), ('active', 10))
        self.open_call('B')
        self.digit('one', '2', call_id='B')
        self.assertEqual(self.digit('two', '4', call_id='B')['playback']['recording_version'], 'rec:D')

    def test_unknown_version(self):
        self.old_table()
        self.put_proof('new')
        for call_id in ('A', 'B', 'C'):
            self.open_call(call_id)
        old = self.digit('one', '2', tick=10)['selection']
        self.digit('one', '2', call_id='C')
        self.assertEqual(self.activate('swap', 'new', 'hold_unknown')['state'], 'pending')
        waiting = self.digit('one', '2', call_id='B')
        self.assertEqual((waiting['state'], waiting['selection'], waiting['playback']), ('pending', None, None))
        self.restart()
        with self.assertRaises(KeyError):
            self.request('selection', call_id='B', selection_id=1)
        with self.assertRaisesRegex(ValueError, 'different digit'):
            self.digit('one', '4', call_id='B')
        continued = self.digit('two', '3', tick=11)
        self.assertEqual(continued['selection']['selection_id'], old['selection_id'])
        self.assertEqual(continued['playback']['recording_version'], 'rec:B')
        self.assertEqual(self.status('swap')['state'], 'pending')
        due = self.clock(12)['settled']
        self.assertEqual([(item['selection']['call_id'], item['playback']['recording_version']) for item in due], [
            ('C', 'rec:A'),
        ])
        self.assertEqual(self.digit('one', '2', call_id='B'), waiting)
        self.activate('swap', 'new')
        resumed = self.digit('one', '2', call_id='B', tick=13)
        self.assertEqual((resumed['state'], resumed['selection']['selection_id'],
                          resumed['selection']['first_tick'], resumed['selection']['deadline']), (
            'waiting', 1, 13, 15,
        ))
        self.assertEqual(self.digit('two', '4', call_id='B', tick=14)['playback']['recording_version'], 'rec:D')

    def test_original_receipt(self):
        opening = self.old_table()
        self.put_proof('new')
        self.clock(3)
        pending = self.activate('swap', 'new', 'hold')
        self.assertEqual(self.activate('swap', 'new', 'hold'), pending)
        with self.assertRaisesRegex(ValueError, 'different parameters'):
            self.activate('swap', 'old')
        with self.assertRaisesRegex(ValueError, 'pending activation'):
            self.activate('another', 'new')
        with self.assertRaises(KeyError):
            self.status('another')
        confirmed = self.activate('swap', 'new')
        self.restart()
        self.assertEqual(self.status('swap'), confirmed)
        self.assertEqual(self.activate('opening', 'old'), opening)
        self.open_call('B')
        self.assertEqual(self.digit('one', '2', call_id='B')['selection']['version'], 'version:new')
        self.clock(4)
        back = self.activate('switch-back', 'old')
        self.assertEqual((back['version'], back['applied_tick']), ('version:old', 4))
        self.assertEqual(self.status('opening'), opening)
        self.assertEqual(self.status('swap'), confirmed)
