from copy import deepcopy

from tests.support import WorkshopCase, scenario


class HandoverTests(WorkshopCase):
    def test_good_piece_round_trip(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        self.workshop.stop('station')
        handover = self.settlement(ticket, receipt)
        self.workshop.restart('desk')
        original = self.get('/handovers/T1')
        self.assertEqual(original, handover)
        self.assertEqual(original['ticket'], ticket)
        self.assertEqual(original['cut_receipt'], receipt)
        self.assertEqual(original['piece_id'], 'T1')
        self.assertEqual(original['released'], [])
        self.assertEqual(self.returned(receipt), 1)
        self.ticket('T2', status=409)
        book = self.workshop.allocations()
        self.assertEqual(book.holds, ())
        self.assertEqual([row.to_payload() for row in book.spent], [original['actual_use']])
        self.assertEqual([span.to_payload() for span in book.available], [[2, 16]])

    def test_foreign_receipt(self):
        self.roll('R2')
        first = self.ticket('T1')
        second = self.ticket('T2', roll_id='R2')
        correct = self.cut(first, 'C1')
        foreign = self.cut(second, 'C2')
        self.assertEqual(foreign['placement'], correct['placement'])
        before = self.workshop.allocations()
        self.settlement(first, foreign, status=409)
        self.get('/handovers/T1', 404)
        self.assertEqual(self.workshop.allocations(), before)
        self.assertEqual(self.returned(correct), 0)
        self.assertEqual(self.returned(foreign), 0)
        result = self.settlement(first, correct)
        self.assertEqual(result['actual_use'], {'ticket_id': 'T1', 'cut_id': 'C1',
                                               'roll_id': 'R1', 'span': [0, 2]})
        self.assertEqual(self.workshop.allocations('R2').holds[0].ticket_id, 'T2')
        self.assertEqual(self.returned(foreign), 0)

    def test_spoiled_piece(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        spoiled = self.spoil(receipt)
        before = self.workshop.allocations()
        self.settlement(ticket, receipt, 'spoiled', status=409)
        self.get('/handovers/T1', 404)
        self.assertEqual(self.workshop.allocations(), before)
        self.assertEqual(self.returned(receipt), 0)
        handover = self.settlement(ticket, receipt, 'spoiled', spoiled)
        self.assertEqual(handover['piece_id'], None)
        self.assertEqual(handover['cut_receipt'], receipt)
        self.assertEqual(handover['spoilage_receipt'], spoiled)
        self.assertEqual(handover['actual_use']['span'], [0, 2])
        self.assertEqual(self.settlement(ticket, receipt, 'spoiled', spoiled), handover)
        book = self.workshop.allocations()
        self.assertEqual(book.holds, ())
        self.assertEqual(len(book.spent), 1)
        self.assertEqual(self.returned(receipt), 1)

    def test_settlement_replay(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        handover = self.settlement(ticket, receipt)
        self.workshop.restart('desk')
        self.assertEqual(self.settlement(ticket, receipt), handover)
        self.settlement(ticket, receipt, 'spoiled', status=409)
        self.get('/handovers/MISSING', 404)
        self.assertEqual(self.get('/handovers/T1'), handover)
        self.assertEqual(len(self.workshop.allocations().spent), 1)

    def test_shift_history(self):
        first = self.ticket('T1')
        first_cut = self.cut(first, 'C1')
        morning = self.settlement(first, first_cut)
        self.workshop.restart('desk', shift='Saturday-PM')
        second = self.ticket('T2', y=2)
        afternoon = self.settlement(second, self.cut(second, 'C2'))
        self.assertEqual((morning['shift'], afternoon['shift']), ('Saturday-AM', 'Saturday-PM'))
        self.assertEqual(self.workshop.history('Saturday-AM'), [morning])
        self.assertEqual(self.workshop.history('Saturday-PM'), [afternoon])
        self.assertEqual(self.get('/handovers/T1'), morning)
        self.assertEqual(self.settlement(first, first_cut), morning)

    def test_settlement_atomicity(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        self.ticket('T2', y=2)
        before = self.workshop.allocations()
        with self.workshop.failure_trigger('''
            CREATE TRIGGER reject_checkpoint BEFORE INSERT ON handovers
            WHEN NEW.ticket_id = 'T1'
              AND EXISTS (SELECT 1 FROM actual_use WHERE ticket_id = 'T1')
              AND NOT EXISTS (SELECT 1 FROM holds WHERE ticket_id = 'T1')
            BEGIN SELECT RAISE(ABORT, 'fail after posting actual use'); END
        '''):
            self.settlement(ticket, receipt, status=500)
            self.get('/handovers/T1', 404)
            self.assertEqual(self.workshop.history('Saturday-AM'), [])
            self.assertEqual(self.workshop.allocations(), before)
            self.assertEqual(self.returned(receipt), 0)
        handover = self.settlement(ticket, receipt)
        self.assertEqual(handover['actual_use']['cut_id'], 'C1')
        after = self.workshop.allocations()
        self.assertEqual([item.ticket_id for item in after.holds], ['T2'])
        self.assertEqual([item.ticket_id for item in after.spent], ['T1'])
        self.assertEqual(self.returned(receipt), 1)

    def test_receipt_content(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        before = self.workshop.allocations()
        changed = deepcopy(receipt)
        changed['placement']['x'] = 1
        self.settlement(ticket, changed, status=409)
        self.get('/handovers/T1', 404)
        self.assertEqual(self.workshop.allocations(), before)
        self.assertEqual(self.returned(receipt), 0)
        self.assertEqual(self.settlement(ticket, receipt)['cut_receipt'], receipt)

    def test_spoilage_replay(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        spoiled = self.spoil(receipt)
        self.workshop.restart('station')
        self.assertEqual(self.spoil(receipt), spoiled)
        self.spoil(receipt, reason='stained', status=409)
        self.spoil(receipt, operation_id='S2', status=409)
        self.spoil({'cut_id': 'MISSING'}, operation_id='S3', status=409)
        self.assertEqual(self.post('station', '/cuts', self.cut_request(ticket)), receipt)
        handover = self.settlement(ticket, receipt, 'spoiled', spoiled)
        self.assertEqual(self.spoil(receipt), spoiled)
        self.assertEqual(handover['cut_receipt'], receipt)
        self.assertEqual(handover['spoilage_receipt'], spoiled)

    def test_disposition_conflict(self):
        ticket = self.ticket()
        receipt = self.cut(ticket)
        spoiled = self.spoil(receipt)
        before = self.workshop.allocations()
        self.settlement(ticket, receipt, status=409)
        wrong_spoilage = {**spoiled, 'cut_id': 'OTHER'}
        self.settlement(ticket, receipt, 'spoiled', wrong_spoilage, status=409)
        self.assertEqual(self.workshop.allocations(), before)
        self.assertEqual(self.returned(receipt), 0)
        handover = self.settlement(ticket, receipt, 'spoiled', spoiled)
        self.settlement(ticket, receipt, status=409)
        self.assertEqual(self.get('/handovers/T1'), handover)
        other = self.ticket('T2', y=2)
        other_cut = self.cut(other, 'C2')
        self.settlement(other, other_cut)
        self.spoil(other_cut, operation_id='S2', status=409)

    def test_actual_usage(self):
        ticket = self.ticket()
        self.ticket('ADJACENT', y=2)
        receipt = self.cut(ticket)
        spoiled = self.spoil(receipt)
        result = self.settlement(ticket, receipt, 'spoiled', spoiled)
        self.assertEqual(self.settlement(ticket, receipt, 'spoiled', spoiled), result)
        before = self.workshop.allocations()
        self.assertEqual([(row.ticket_id, row.span.to_payload()) for row in before.spent],
                         [('T1', [0, 2])])
        self.assertEqual([item.ticket_id for item in before.holds], ['ADJACENT'])
        self.ticket('REUSE', status=409)
        spare = self.ticket('SPARE', y=4)
        self.assertEqual(spare['span'], [4, 6])
        after = self.workshop.allocations()
        self.assertEqual(after.spent, before.spent)
        self.assertEqual([item.ticket_id for item in after.holds], ['ADJACENT', 'SPARE'])
        self.assertEqual([span.to_payload() for span in after.available], [[6, 16]])
        scenario('v8.actual_usage', {'receipt': receipt, 'disposition': 'spoiled', 'adjacent': [2, 4]},
                 {'piece_id': None, 'actual': [0, 2], 'spent_count': 1},
                 {'piece_id': result['piece_id'], 'actual': result['actual_use']['span'],
                  'spent_count': len(after.spent)},
                 {'spare': [4, 6], 'available': [[6, 16]]},
                 {'spare': spare['span'], 'available': [span.to_payload() for span in after.available]},
                 ['accept/evidence.py', 'accept/materials.py', 'fabric/holds.py', 'fabric/remainders.py'],
                 'The original blade consumed [0,2). Subtract that band and the two live holds from [0,16).')
