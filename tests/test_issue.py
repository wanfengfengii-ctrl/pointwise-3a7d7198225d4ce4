from tests.support import WorkshopCase, scenario


class IssueTests(WorkshopCase):
    def test_touching_intervals(self):
        first = self.ticket('T1')
        second = self.ticket('T2', y=2)
        packets = [first, second]
        actual = [{'span': item['span'], 'phase': item['phase'], 'y': item['placement']['y']}
                  for item in packets]
        expected = [{'span': [0, 2], 'phase': 0, 'y': 0}, {'span': [2, 4], 'phase': 0, 'y': 2}]
        self.assertEqual(actual, expected)
        for packet in packets:
            self.assertEqual(self.get(f"/cut-tickets/{packet['ticket_id']}"), packet)
        book = self.workshop.allocations()
        holds = [item.span.to_payload() for item in book.holds]
        self.assertEqual(holds, [[0, 2], [2, 4]])
        self.assertEqual([span.to_payload() for span in book.available], [[4, 16]])
        scenario('v1', {'period': 2, 'y': [0, 2], 'length': 2}, expected, actual,
                 {'holds': [[0, 2], [2, 4]]}, {'holds': holds},
                 ['fabric/intervals.py', 'pattern/stripe.py', 'fabric/holds.py', 'issue/requests.py'],
                 '2 is an excluded end and an included start. Both starts are even.')

    def test_flaw_refusal(self):
        self.roll('F1', flaws=[[1, 2]])
        before = self.workshop.allocations('F1')
        self.ticket(roll_id='F1', status=409)
        self.get('/cut-tickets/T1', 404)
        after = self.workshop.allocations('F1')
        self.assertEqual(after, before)
        self.assertEqual(after.holds, ())
        self.assertEqual([span.to_payload() for span in after.available], [[0, 1], [2, 16]])
        adjacent = self.ticket('T2', roll_id='F1', y=2)
        self.assertEqual(adjacent['span'], [2, 4])

    def test_overlap_refusal(self):
        self.pattern('P2', stripe_offset=1)
        first = self.ticket('T1', y=4)
        self.ticket('T2', y=5, pattern_id='P2', status=409)
        self.assertEqual(self.get('/cut-tickets/T1'), first)
        self.get('/cut-tickets/T2', 404)
        book = self.workshop.allocations()
        self.assertEqual([(hold.ticket_id, hold.span.to_payload()) for hold in book.holds],
                         [('T1', [4, 6])])

    def test_roll_registration(self):
        original = self.roll('R2', flaws=[[9, 10], [5, 6], [5, 6]])
        self.assertEqual(original['flaws'], [[5, 6], [9, 10]])
        self.ticket(roll_id='R2')
        before = self.workshop.allocations('R2')
        self.assertEqual(self.roll('R2', flaws=[[5, 6], [9, 10]]), original)
        self.roll('R2', width=5, flaws=[[5, 6], [9, 10]], status=409)
        self.roll('R2', flaws=[[3, 3]], status=422)
        self.roll('R2', flaws=[[15, 17]], status=422)
        self.roll('R2', flaws=[[None, 2]], status=422)
        self.roll('R2', stripe_period=None, status=422)
        self.roll('R2', width=True, status=422)
        self.assertEqual(self.workshop.allocations('R2'), before)

    def test_pattern_snapshot(self):
        old = self.ticket()
        revised = self.pattern('P2', size='L', width=2)
        self.pattern('P1', width=2, status=409)
        self.pattern('BAD', width=0, status=422)
        self.pattern('BAD', stripe_offset=-1, status=422)
        self.pattern('BAD', length=None, status=422)
        self.assertEqual(self.workshop.rows('desk', "SELECT pattern_id FROM patterns WHERE pattern_id = 'BAD'"), [])
        self.assertEqual(self.get('/cut-tickets/T1'), old)
        self.assertEqual(self.ticket(), old)
        self.assertEqual((old['pattern']['pattern_id'], old['pattern']['size'], old['placement']['width']),
                         ('P1', 'M', 1))
        self.assertEqual(self.ticket('T2', y=2, pattern_id='P2', width=2)['pattern'], revised)

    def test_placement_limits(self):
        for changes in ({'x': 4}, {'width': 2}, {'grain': 'across'}, {'y': 16}, {'x': -1}):
            with self.subTest(changes=changes):
                self.ticket(status=409, **changes)
                self.assertEqual(self.workshop.allocations().holds, ())
        self.ticket(x=None, status=422)
        self.ticket(x=True, status=422)
        edge = self.ticket(x=3, y=14)
        self.assertEqual(edge['span'], [14, 16])
        self.roll('ACROSS', grain='across')
        self.pattern('CROSS', grain='across')
        cross = self.ticket('T2', roll_id='ACROSS', pattern_id='CROSS', x=2,
                            width=2, length=1, grain='across')
        self.assertEqual(cross['span'], [0, 1])

    def test_stripe_cycle(self):
        self.roll('R4', stripe_period=4)
        self.pattern('P2', stripe_offset=2)
        first = self.ticket(y=2, roll_id='R4', pattern_id='P2')
        second = self.ticket('T2', y=6, roll_id='R4', pattern_id='P2')
        self.assertEqual([(item['placement']['y'], item['phase']) for item in (first, second)],
                         [(2, 2), (6, 2)])
        self.ticket('T3', y=7, roll_id='R4', pattern_id='P2', status=409)
        self.pattern('WIDE-OFFSET', stripe_offset=6)
        self.ticket('T4', y=10, roll_id='R4', pattern_id='WIDE-OFFSET', status=409)
        self.assertEqual([hold.span.to_payload() for hold in self.workshop.allocations('R4').holds],
                         [[2, 4], [6, 8]])

    def test_issue_replay(self):
        first = self.ticket()
        self.assertEqual(self.ticket(), first)
        self.ticket(x=1, status=409)
        self.assertEqual(self.get('/cut-tickets/T1'), first)
        self.assertEqual(len(self.workshop.allocations().holds), 1)

    def test_issue_atomicity(self):
        with self.workshop.failure_trigger('''
            CREATE TRIGGER reject_checkpoint BEFORE INSERT ON tickets
            WHEN NEW.ticket_id = 'T1' AND EXISTS (SELECT 1 FROM holds WHERE ticket_id = 'T1')
            BEGIN SELECT RAISE(ABORT, 'fail after placing the hold'); END
        '''):
            self.ticket(status=500)
            self.get('/cut-tickets/T1', 404)
            self.assertEqual(self.workshop.allocations().holds, ())
        self.assertEqual(self.ticket()['span'], [0, 2])
        self.assertEqual(len(self.workshop.allocations().holds), 1)
