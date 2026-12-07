"""Common-selection (bridge) behavior for a code switch not yet cut over."""

from tests.support import TourCase

WEST = 'version:west'
EAST = 'version:east'
BRIDGE = {'operation_id': 'swap', 'from_version': WEST, 'to_version': EAST}

DRILL_OLD = {'2': 'rec:A', '23': 'rec:B', '6': 'rec:A', '63': 'rec:B'}
DRILL_NEW = {'2': 'rec:A', '24': 'rec:B', '6': 'rec:C', '64': 'rec:B'}


class BridgeTests(TourCase):
    def prepare_tables(self, old=None, new=None):
        old = DRILL_OLD if old is None else old
        new = DRILL_NEW if new is None else new
        self.request('proof_table', proof_id='west',
                     entries=[list(item) for item in old.items()])
        self.request('proof_table', proof_id='east',
                     entries=[list(item) for item in new.items()])
        opening = self.activate('opening', 'west')
        self.assertEqual((opening['state'], opening['version']), ('active', WEST))
        return opening

    def bridge_swap(self, transport='hold_unknown', from_version=WEST, operation_id='swap', **extra):
        return self.request(
            'activate', operation_id=operation_id, line_id='museum', proof_id='east',
            transport=transport, bridge_from_version=from_version, **extra,
        )

    def test_receipt_announces_uniform_joint_policy(self):
        self.prepare_tables()
        receipt = self.bridge_swap('hold_unknown')
        self.assertEqual(receipt['state'], 'pending')
        self.assertEqual(receipt['bridge'], BRIDGE)
        self.assertEqual(receipt['bridge_policy'], 'joint')
        status = self.status('swap')
        self.assertEqual((status['state'], status['bridge'], status['bridge_policy']),
                         ('pending', BRIDGE, 'joint'))

    def test_joint_round_waits_then_plays_shared_recording_once(self):
        self.prepare_tables()
        self.bridge_swap('hold_unknown')
        self.open_call('joint')
        first = self.digit('first', '2', call_id='joint', tick=10)
        selection = first['selection']
        self.assertEqual((first['state'], first['playback']), ('waiting', None))
        self.assertEqual(
            (selection['version'], selection['first_tick'], selection['deadline'],
             selection['bridge']),
            (None, 10, 12, BRIDGE),
        )
        with self.assertRaisesRegex(ValueError, 'disagree'):
            self.digit('rejected', '4', call_id='joint', tick=11)
        with self.assertRaisesRegex(ValueError, 'different digit'):
            self.digit('first', '3', call_id='joint')
        # Accepted same-number/same-digit key is reclaimed read-only.
        replay = self.digit('first', '2', call_id='joint', tick=11)
        self.assertEqual(replay['selection'], selection)
        settled = self.clock(12)['settled']
        self.assertEqual([item['selection']['call_id'] for item in settled], ['joint'])
        playback = self.playback('joint')[0]
        self.assertEqual(
            (playback['selection_id'], playback['version'], playback['recording_version'],
             playback['tick'], playback['sequence'], playback['bridge']),
            (1, None, 'rec:A', 12, 1, {**BRIDGE, 'basis': 'joint'}),
        )
        self.close_call('joint')
        self.assertEqual(self.history('joint')['playback'], [playback])

    def test_joint_round_different_target_at_deadline_is_unselected(self):
        self.prepare_tables()
        self.bridge_swap('hold')
        self.open_call('divergent')
        first = self.digit('first', '6', call_id='divergent', tick=10)
        self.assertEqual((first['state'], first['selection']['bridge']), ('waiting', BRIDGE))
        self.clock(12)
        result = self.request('selection', call_id='divergent', selection_id=1)
        self.assertEqual(
            (result['state'], result['resolved_tick'], result['playback']),
            ('unselected', 12, None),
        )
        self.assertEqual(self.playback('divergent'), [])

    def test_wrong_source_rejected_without_blocking_later_swap(self):
        self.prepare_tables()
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.request('activate', operation_id='wrong-source', line_id='museum',
                         proof_id='east', transport='hold', bridge_from_version=EAST)
        pending = self.bridge_swap('hold')
        self.assertEqual(pending['state'], 'pending')
        with self.assertRaisesRegex(ValueError, 'different bridge source version'):
            self.bridge_swap('hold', from_version=EAST)
        self.assertEqual(self.bridge_swap('hold'), pending)

    def test_bridge_requires_an_actual_enabled_version(self):
        self.request('proof_table', proof_id='east', entries=[['2', 'rec:A']])
        with self.assertRaisesRegex(ValueError, 'enabled published version'):
            self.request('activate', operation_id='bridge', line_id='museum',
                         proof_id='east', bridge_from_version=WEST)
        # The rejected request left the ordinary line usable.
        self.old_table()
        self.open_call()
        self.assertEqual(self.digit('one', '2', tick=10)['selection']['version'], 'version:old')

    def test_same_content_different_fixed_versions_remain_pending(self):
        original = self.request('recording', version='rec:A')
        self.request('intake', recording_id='copy', title=original['title'],
                     asset_id=original['asset_id'], content=original['content'])
        old = {'2': 'rec:A', '5': 'rec:A'}
        new = {'2': 'rec:A', '24': 'rec:B', '5': 'rec:copy'}
        self.request('proof_table', proof_id='west',
                     entries=[list(item) for item in old.items()])
        self.request('proof_table', proof_id='east',
                     entries=[list(item) for item in new.items()])
        self.activate('opening', 'west')
        self.bridge_swap('hold_unknown')
        self.open_call('retry')
        for operation, digit in (('timing', '2'), ('origin', '5')):
            result = self.digit(operation, digit, call_id='retry', tick=10)
            self.assertEqual((result['state'], result['selection'], result['playback']),
                             ('pending', None, None))
        self.assertEqual(self.playback('retry'), [])
        self.clock(12)
        confirmed = self.bridge_swap('normal')
        self.assertEqual(confirmed['state'], 'active')
        selection = self.digit('timing', '2', call_id='retry')['selection']
        self.assertEqual((selection['version'], selection['first_tick'], selection['deadline']),
                         (EAST, 12, 14))
        self.assertIsNone(selection['bridge'])

    def test_joint_policy_cutover_does_not_take_over_waiting_round(self):
        self.prepare_tables()
        self.bridge_swap('hold')
        self.open_call('crossing')
        original = self.digit('first', '2', call_id='crossing', tick=10)['selection']
        self.clock(11)
        lost = self.bridge_swap('lose_reply')
        self.assertEqual(lost['state'], 'pending')
        with self.assertRaisesRegex(ValueError, 'disagree'):
            self.digit('tail', '4', call_id='crossing', tick=11)
        receipt = self.status('swap')
        self.assertEqual(
            (receipt['state'], receipt['version'], receipt['applied_tick'],
             receipt['bridge'], receipt['bridge_policy']),
            ('active', EAST, 11, BRIDGE, 'joint'),
        )
        self.clock(12)
        playback = self.playback('crossing')[0]
        self.assertEqual(
            (playback['version'], playback['recording_version'], playback['tick'],
             playback['bridge']),
            (None, 'rec:A', 12, {**BRIDGE, 'basis': 'joint'}),
        )
        resumed = self.digit('first', '2', call_id='crossing', tick=13)['selection']
        self.assertEqual(
            (resumed['selection_id'], resumed['first_tick'], resumed['deadline']),
            (original['selection_id'], 10, 12),
        )
        self.close_call('crossing')
        self.assertEqual(self.history('crossing')['playback'], [playback])
        # Re-activating the same bridge number with identical parameters
        # returns the verified receipt unchanged.
        self.assertEqual(self.bridge_swap('normal'), receipt)

    def test_new_round_after_cutover_uses_target_version_without_bridge(self):
        self.prepare_tables()
        receipt = self.bridge_swap('normal')
        self.assertEqual((receipt['state'], receipt['version']), ('active', EAST))
        self.open_call('after')
        first = self.digit('one', '2', call_id='after')
        self.assertEqual((first['selection']['version'], first['selection']['bridge']),
                         (EAST, None))
        played = self.digit('two', '4', call_id='after')['playback']
        self.assertEqual(
            (played['version'], played['recording_version'], played['bridge']),
            (EAST, 'rec:B', None),
        )

    def test_joint_continuation_agrees_early_and_records_one_play(self):
        table = [['2', 'rec:A'], ['23', 'rec:B']]
        self.request('proof_table', proof_id='west', entries=table)
        self.request('proof_table', proof_id='east', entries=table)
        self.activate('opening', 'west')
        self.bridge_swap('hold_unknown')
        self.open_call('same')
        self.assertEqual(self.digit('first', '2', call_id='same', tick=10)['state'], 'waiting')
        result = self.digit('tail', '3', call_id='same', tick=11)
        self.assertEqual(result['state'], 'played')
        playback = result['playback']
        self.assertEqual(
            (playback['digits'], playback['version'], playback['recording_version'],
             playback['tick'], playback['sequence'], playback['bridge']),
            ('23', None, 'rec:B', 11, 1, {**BRIDGE, 'basis': 'joint'}),
        )
        self.assertEqual(len(self.playback('same')), 1)

    def test_joint_first_key_both_unselected(self):
        self.prepare_tables()
        self.bridge_swap('hold')
        self.open_call('none')
        result = self.digit('first', '9', call_id='none', tick=10)
        self.assertEqual((result['state'], result['playback']), ('unselected', None))
        selection = result['selection']
        self.assertEqual((selection['version'], selection['bridge']), (None, BRIDGE))
        self.assertEqual(self.playback('none'), [])
        checked = self.request('selection', call_id='none', selection_id=selection['selection_id'])
        self.assertEqual(checked['state'], 'unselected')

    def test_bridge_receipt_round_and_history_survive_restart(self):
        self.prepare_tables()
        self.bridge_swap('hold_unknown')
        self.open_call('j')
        first = self.digit('first', '2', call_id='j', tick=10)
        selection_id = first['selection']['selection_id']
        self.clock(12)
        self.close_call('j')
        self.restart()
        receipt = self.status('swap')
        self.assertEqual((receipt['state'], receipt['bridge']), ('pending', BRIDGE))
        history = self.history('j')
        self.assertEqual(history['state'], 'closed')
        playback = history['playback'][0]
        self.assertEqual((playback['version'], playback['bridge']),
                         (None, {**BRIDGE, 'basis': 'joint'}))
        selection = self.request('selection', call_id='j', selection_id=selection_id)
        self.assertEqual(selection['selection']['bridge'], BRIDGE)
