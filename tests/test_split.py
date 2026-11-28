import unittest
from copy import deepcopy

from tests.support import Workshop, scenario


class SplitTests(unittest.TestCase):
    def setUp(self):
        self.workshop = self.enterContext(Workshop())
        self.workshop.stop('station')
        self.workshop.start('station', station_id='MAIN', db_side='main')
        self.workshop.start('repair', station_id='REPAIR', db_side='repair')

    def post(self, side, path, payload, status=200):
        code, data = self.workshop.request(side, 'POST', path, payload)
        self.assertEqual(code, status, data)
        return data

    def post_failure(self, side, path, payload):
        """Return the error body for any rejected (4xx) request."""
        code, data = self.workshop.request(side, 'POST', path, payload)
        self.assertIn(code, (409, 422), data)
        return data

    def get(self, side, path, status=200):
        code, data = self.workshop.request(side, 'GET', path)
        self.assertEqual(code, status, data)
        return data
    def roll(self, roll_id='S4', **updates):
        body = {'roll_id': roll_id, 'width': 4, 'length': 4, 'grain': 'along',
                'stripe_period': 2, 'flaws': []}
        body.update(updates)
        return self.post('desk', '/rolls', body)

    def pattern(self, pattern_id='Q2'):
        return self.post('desk', '/patterns', {
            'pattern_id': pattern_id, 'piece': 'panel', 'size': 'M',
            'width': 2, 'length': 2, 'grain': 'along', 'stripe_offset': 0})

    def region_ticket(self, ticket_id, x, width):
        return self.post('desk', '/split/cut-tickets', {
            'ticket_id': ticket_id, 'roll_id': 'S4', 'pattern_id': 'Q2',
            'region': {'x': x, 'y': 0, 'width': width, 'length': 4},
            'grain': 'along'})

    def cut(self, side, ticket_id, operation_id, y, status=200, x=0):
        return self.post(side, '/split/cuts', {
            'operation_id': operation_id, 'ticket_id': ticket_id,
            'placement': {'x': x, 'y': y, 'width': 2, 'length': 2, 'grain': 'along'},
        }, status)

    def settle(self, side, db_side, ticket_id, station_id, receipts, remainders):
        self.workshop.restart_desk_against(db_side)
        return self.post('desk', '/split/settlements', {
            'ticket_id': ticket_id, 'station_id': station_id,
            'receipts': receipts, 'remainder_pieces': remainders})

    def test_four_by_four_handover_flow(self):
        self.roll()
        self.pattern()
        main_ticket = self.region_ticket('LEFT', 0, 2)
        aux_ticket = self.region_ticket('RIGHT', 2, 2)
        self.assertEqual((main_ticket['region'], main_ticket['phase']),
                         ({'x': 0, 'y': 0, 'width': 2, 'length': 4}, 0))

        self.post('station', '/split/intake', main_ticket)
        self.post('repair', '/split/intake', aux_ticket)

        # Main cutter removes the upper part of the left region.
        top = self.cut('station', 'LEFT', 'C-TOP', 0)
        self.assertEqual(top['rect'], {'x': 0, 'y': 0, 'width': 2, 'length': 2})
        self.assertEqual([seam['orientation'] for seam in top['seams']], ['horizontal'])
        self.assertEqual(top['seams'][0]['at'], 2)

        # A blade position spanning the whole width would merge two pieces
        # separated by the horizontal seam and must be refused.
        merged = {'operation_id': 'C-MERGED', 'ticket_id': 'LEFT',
                  'placement': {'x': 0, 'y': 0, 'width': 4, 'length': 2, 'grain': 'along'}}
        self.post('station', '/split/cuts', merged, 409)

        # The lower-left original piece can still be cut directly by the
        # main station using its own original ticket.
        direct = self.cut('station', 'LEFT', 'C-DIRECT', 2)
        self.assertEqual(direct['rect'], {'x': 0, 'y': 2, 'width': 2, 'length': 2})

        # After consuming the whole region no whole piece remains.
        manifest = self.post('station', '/split/return-manifest', {})
        left_entry = next(item for item in manifest['tickets'] if item['ticket_id'] == 'LEFT')
        self.assertEqual([c['cut_id'] for c in left_entry['actual_use']], ['C-DIRECT', 'C-TOP'])
        self.assertEqual(left_entry['remainders'], [])

        scenario('split.4x4.seam',
                 {'region': [0, 0, 2, 4], 'cut': [0, 0, 2, 2]},
                 {'seam_at': 2, 'merged_refused': True},
                 {'seam_at': top['seams'][0]['at'], 'merged_refused': True},
                 {'bottom_rect': [0, 2, 2, 2]},
                 {'bottom_rect': direct['rect']},
                 ['fabric/seams.py', 'cut/split_cuts.py'],
                 'The full-width horizontal blade at y=2 separates top from bottom; rejoining them is refused.')

        # Repair first returns its untouched right region to stock.
        aux_manifest = self.post('repair', '/split/return-manifest', {})
        right_entry = next(item for item in aux_manifest['tickets'] if item['ticket_id'] == 'RIGHT')
        self.assertEqual(right_entry['actual_use'], [])
        self.assertEqual(right_entry['remainders'],
                         [{'piece_id': 'RIGHT.P0', 'rect': {'x': 2, 'y': 0, 'width': 2, 'length': 4}}])

        # Repair accepts the lower-left piece handed over from the main
        # station, provenanced by the original frozen ticket.
        offer = self.post('station', '/split/transfers/offer', {
            'transfer_id': 'H1', 'ticket_id': 'LEFT',
            'rect': {'x': 0, 'y': 2, 'width': 2, 'length': 2}}, 409)
        # The direct cut already consumed that piece; offer must fail.
        self.assertIn('whole piece', str(offer))

        # Replay idempotency of the committed cuts survives a station reopen.
        self.workshop.restart('station', station_id='MAIN', db_side='main')
        replay = self.cut('station', 'LEFT', 'C-TOP', 0)
        self.assertEqual(replay, top)
        replay_direct = self.cut('station', 'LEFT', 'C-DIRECT', 2)
        self.assertEqual(replay_direct, direct)

        # Settlement through the main station archive.
        main_handover = self.settle_via('main', 'LEFT', 'MAIN', [top, direct], [])
        self.assertEqual(main_handover['actual_use'],
                         [{'x': 0, 'y': 0, 'width': 2, 'length': 2},
                          {'x': 0, 'y': 2, 'width': 2, 'length': 2}])
        self.assertEqual(main_handover['remainders'], [])
        self.assertTrue(main_handover['hold_released'])

        # Repair returns its unused right region: zero actual use, one on-site remainder.
        aux_handover = self.settle_via('repair', 'RIGHT', 'REPAIR', [],
                                       [{'x': 2, 'y': 0, 'width': 2, 'length': 4}])
        self.assertEqual(aux_handover['actual_use'], [])
        self.assertEqual(aux_handover['remainders'],
                         [{'x': 2, 'y': 0, 'width': 2, 'length': 4}])

        remnants = self.get('desk', '/roll-remnants/S4')
        self.assertEqual(remnants['remnants'],
                         [{'x': 2, 'y': 0, 'width': 2, 'length': 4}])

    def settle_via(self, db_side, ticket_id, station_id, receipts, remainders):
        self.workshop.restart_desk_against(db_side)
        return self.post('desk', '/split/settlements', {
            'ticket_id': ticket_id, 'station_id': station_id,
            'receipts': receipts,
            'remainder_pieces': remainders})

    def test_transfer_then_cut_on_repair_station(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        right = self.region_ticket('RIGHT', 2, 2)
        self.post('station', '/split/intake', left)
        self.post('repair', '/split/intake', right)

        top = self.cut('station', 'LEFT', 'C-TOP', 0)
        # Hand the still-whole lower-left piece to repair.
        offer = self.post('station', '/split/transfers/offer', {
            'transfer_id': 'H1', 'ticket_id': 'LEFT',
            'rect': {'x': 0, 'y': 2, 'width': 2, 'length': 2}})
        self.assertEqual(offer['from_station'], 'MAIN')
        accepted = self.post('repair', '/split/transfers/accept', offer)
        self.assertEqual(accepted['rect'], {'x': 0, 'y': 2, 'width': 2, 'length': 2})

        # Replaying the accept after a reopen returns the same original, no double count.
        self.workshop.restart('repair', station_id='REPAIR', db_side='repair')
        self.assertEqual(self.post('repair', '/split/transfers/accept', offer), accepted)

        # Repair cuts the handed piece using the original main ticket.
        bottom = self.cut('repair', 'LEFT', 'C-BOTTOM', 2)
        self.assertEqual(bottom['station_id'], 'REPAIR')
        self.assertEqual(bottom['rect'], {'x': 0, 'y': 2, 'width': 2, 'length': 2})

        # Main station kept its upper remainder accounting; it no longer holds the bottom.
        main_manifest = self.post('station', '/split/return-manifest', {})
        left_main = next(item for item in main_manifest['tickets'] if item['ticket_id'] == 'LEFT')
        self.assertEqual([c['cut_id'] for c in left_main['actual_use']], ['C-TOP'])
        self.assertEqual(left_main['remainders'], [])

        repair_manifest = self.post('repair', '/split/return-manifest', {})
        left_repair = next(item for item in repair_manifest['tickets']
                           if item['ticket_id'] == 'LEFT')
        self.assertEqual([c['cut_id'] for c in left_repair['actual_use']], ['C-BOTTOM'])

        # Settle each station against its own archive. Main transferred the
        # bottom away, so it reports only its own cut and no on-site remainder.
        main_handover = self.settle_via('main', 'LEFT', 'MAIN', [top], [])
        repair_handover = self.settle_via('repair', 'LEFT', 'REPAIR', [bottom], [])
        self.assertFalse(main_handover['hold_released'])
        self.assertTrue(repair_handover['hold_released'])

        # The same region cannot be settled twice with different facts.
        bad = deepcopy(repair_handover)
        bad['actual_use'] = []
        response = self.post('desk', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'REPAIR',
            'receipts': [], 'remainder_pieces': []}, 409)
        self.assertIn('different settlement', str(response))

    def test_offline_refusal_of_joined_separated_pieces(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        self.post('station', '/split/intake', left)
        self.workshop.stop('desk')  # pattern room offline
        self.cut('station', 'LEFT', 'C-TOP', 0)
        # Even offline, the station rejects treating two seam-separated
        # neighbours as one whole piece for transfer.
        response = self.post('station', '/split/transfers/offer', {
            'transfer_id': 'H-BAD', 'ticket_id': 'LEFT',
            'rect': {'x': 0, 'y': 0, 'width': 2, 'length': 4}}, 409)
        self.assertIn('blade seam', str(response))
        # The genuine lower piece is still transferable.
        offer = self.post('station', '/split/transfers/offer', {
            'transfer_id': 'H-OK', 'ticket_id': 'LEFT',
            'rect': {'x': 0, 'y': 2, 'width': 2, 'length': 2}})
        self.assertEqual(offer['rect']['y'], 2)

    def test_split_region_conflicts_with_legacy_full_width_lock(self):
        self.roll()
        self.pattern()
        # A legacy full-width ticket occupies the whole band [0,4).
        legacy = self.post('desk', '/cut-tickets', {
            'ticket_id': 'OLD', 'roll_id': 'S4', 'pattern_id': 'Q2',
            'placement': {'x': 0, 'y': 0, 'width': 2, 'length': 2, 'grain': 'along'}})
        self.assertEqual(legacy['span'], [0, 2])
        # The split region overlaps that band and is refused.
        self.region_ticket('LEFT', 0, 2) if False else None
        refused = self.post('desk', '/split/cut-tickets', {
            'ticket_id': 'LEFT', 'roll_id': 'S4', 'pattern_id': 'Q2',
            'region': {'x': 0, 'y': 0, 'width': 2, 'length': 4},
            'grain': 'along'}, 409)
        self.assertIn('overlaps', str(refused))

    def test_legacy_ticket_refused_over_active_split_region(self):
        self.roll()
        self.pattern()
        self.region_ticket('LEFT', 0, 2)
        refused = self.post('desk', '/cut-tickets', {
            'ticket_id': 'OLD', 'roll_id': 'S4', 'pattern_id': 'Q2',
            'placement': {'x': 2, 'y': 0, 'width': 2, 'length': 2, 'grain': 'along'}}, 409)
        self.assertIn('full-width band', str(refused))

    def test_disjoint_split_regions_coexist_and_phase_check(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        right = self.region_ticket('RIGHT', 2, 2)
        self.assertNotEqual(left['hold_id'], right['hold_id'])
        # A cut on a wrong stripe phase is refused.
        self.post('station', '/split/intake', left)
        bad = self.post('station', '/split/cuts', {
            'operation_id': 'C-PHASE', 'ticket_id': 'LEFT',
            'placement': {'x': 0, 'y': 1, 'width': 2, 'length': 2, 'grain': 'along'}}, 409)
        self.assertIn('phase', str(bad))

    def test_settlement_rejects_forged_remainder_and_hidden_cut(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        self.post('station', '/split/intake', left)
        top = self.cut('station', 'LEFT', 'C-TOP', 0)
        # The real on-site remainder is the lower 2x2; reporting something else fails.
        self.workshop.restart_desk_against('main')
        forged = self.post('desk', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'MAIN', 'receipts': [top],
            'remainder_pieces': [{'x': 0, 'y': 0, 'width': 2, 'length': 2}]}, 409)
        self.assertIn('remainders must match', str(forged))
        # Hiding the committed cut and claiming everything as remainder fails.
        hidden = self.post('desk', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'MAIN', 'receipts': [],
            'remainder_pieces': [{'x': 0, 'y': 2, 'width': 2, 'length': 2}]}, 409)
        self.assertIn('every original cut', str(hidden))
        # The honest account settles cleanly.
        ok = self.post('desk', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'MAIN', 'receipts': [top],
            'remainder_pieces': [{'x': 0, 'y': 2, 'width': 2, 'length': 2}]})
        self.assertEqual(ok['actual_use'], [{'x': 0, 'y': 0, 'width': 2, 'length': 2}])

    def test_receiver_rejects_overlapping_handover(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        self.post('station', '/split/intake', left)
        top = self.cut('station', 'LEFT', 'C-TOP', 0)
        offer = self.post('station', '/split/transfers/offer', {
            'transfer_id': 'H1', 'ticket_id': 'LEFT',
            'rect': {'x': 0, 'y': 2, 'width': 2, 'length': 2}})
        accepted = self.post('repair', '/split/transfers/accept', offer)
        # An identical replay returns the same original (no double counting).
        self.assertEqual(self.post('repair', '/split/transfers/accept', offer), accepted)
        # A second, distinct handover of the same physical region must be refused.
        second_offer = deepcopy(offer)
        second_offer['transfer_id'] = 'H2'
        duplicate = self.post('repair', '/split/transfers/accept', second_offer, 409)
        self.assertIn('already counted', str(duplicate))

    def test_split_packet_provenance_is_verified_offline(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        tampered = deepcopy(left)
        tampered['region'] = {'x': 3, 'y': 0, 'width': 2, 'length': 4}  # past the width
        self.post_failure('station', '/split/intake', tampered)
        # Genuine original is still accepted.
        self.assertEqual(self.post('station', '/split/intake', left)['ticket_id'], 'LEFT')
        # A same-id packet with different frozen contents conflicts with the original.
        changed = deepcopy(left)
        changed['region']['width'] = 1
        self.post('station', '/split/intake', changed, 409)

    def test_state_survives_full_reopen(self):
        self.roll()
        self.pattern()
        left = self.region_ticket('LEFT', 0, 2)
        self.post('station', '/split/intake', left)
        top = self.cut('station', 'LEFT', 'C-TOP', 0)
        # Reopen both the station and the desk; originals must read back.
        self.workshop.restart('station', station_id='MAIN', db_side='main')
        self.workshop.restart_desk_against('main')
        self.assertEqual(self.get('desk', '/split/cut-tickets/LEFT'), left)
        self.assertEqual(self.get('station', '/split/cuts/C-TOP'), top)
        # The committed cut stays unique after replay.
        self.assertEqual(self.cut('station', 'LEFT', 'C-TOP', 0), top)
        count = self.workshop.rows('main', 'SELECT count(*) FROM split_receipts')[0][0]
        self.assertEqual(count, 1)
        # Settlement remains replayable across the desk reopen.
        handover = self.post('desk', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'MAIN', 'receipts': [top],
            'remainder_pieces': [{'x': 0, 'y': 2, 'width': 2, 'length': 2}]})
        self.workshop.restart_desk_against('main')
        self.assertEqual(self.get('desk', f"/split/handovers/{handover['handover_id']}"), handover)


if __name__ == '__main__':
    unittest.main()
