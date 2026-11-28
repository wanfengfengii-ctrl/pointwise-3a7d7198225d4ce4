from contextlib import closing
from copy import deepcopy

from cut.station import open_station
from issue.desk import open_desk
from tests.support import WorkshopCase, scenario


class CutTests(WorkshopCase):
    def test_offline_retry(self):
        ticket = self.ticket()
        self.intake(ticket)
        self.workshop.stop('desk')
        request = self.cut_request(ticket)
        committed = self.workshop.drop_after_cut_commits(request)
        self.workshop.restart('station')
        replay = self.post('station', '/cuts', request)
        self.assertEqual(replay, committed)
        self.assertEqual(replay['placement'], ticket['placement'])
        self.assertEqual(replay['span'], [0, 2])
        count = self.cut_count()
        self.assertEqual(count, 1)
        self.workshop.start('desk')
        handover = self.settlement(ticket, replay)
        use = self.workshop.allocations().spent
        self.assertEqual(handover['cut_receipt'], replay)
        self.assertEqual([(row.cut_id, row.span.to_payload()) for row in use], [('C1', [0, 2])])
        scenario('v4', request, {'cut_id': 'C1', 'span': [0, 2], 'count': 1},
                 {'cut_id': replay['cut_id'], 'span': replay['span'], 'count': count},
                 {'cut_id': 'C1', 'span': [0, 2]},
                 {'cut_id': use[0].cut_id, 'span': use[0].span.to_payload()},
                 ['cut/intake.py', 'cut/execute.py', 'cut/receipts.py', 'accept/reconcile.py'],
                 'Read the committed original independently before closing the response. Count cuts and posted use.')

    def test_wrong_placement(self):
        ticket = self.ticket()
        self.post('station', '/cuts', self.cut_request(ticket), 409)
        self.intake(ticket)
        self.post('station', '/cuts', self.cut_request(ticket, y=2), 409)
        self.assertEqual(self.cut_count(), 0)
        receipt = self.post('station', '/cuts', self.cut_request(ticket))
        self.assertEqual(receipt['cut_id'], 'C1')
        self.assertEqual(receipt['span'], [0, 2])

    def test_intake_conflict(self):
        ticket = self.ticket()
        initial = self.intake(ticket)
        self.workshop.stop('desk')
        self.workshop.restart('station')
        self.assertEqual(self.intake(ticket), initial)
        changed = deepcopy(ticket)
        changed['placement']['x'] = 2
        self.intake(changed, 409)
        self.assertEqual(self.intake(ticket), initial)
        self.post('station', '/cuts', self.cut_request(changed), 409)
        receipt = self.post('station', '/cuts', self.cut_request(ticket))
        self.assertEqual(receipt['placement'], ticket['placement'])
        self.assertEqual(receipt['intake_id'], initial['intake_id'])

    def test_operation_conflict(self):
        ticket = self.ticket()
        self.intake(ticket)
        self.workshop.stop('desk')
        request = self.cut_request(ticket)
        committed = self.workshop.drop_after_cut_commits(request)
        self.workshop.restart('station')
        self.assertEqual(self.post('station', '/cuts', request), committed)
        self.post('station', '/cuts', self.cut_request(ticket, x=1), 409)
        self.post('station', '/cuts', self.cut_request(ticket, 'C2'), 409)
        self.assertEqual(self.post('station', '/cuts', request), committed)
        self.assertEqual(self.cut_count(), 1)

    def test_full_placement(self):
        ticket = self.ticket(x=1)
        self.intake(ticket)
        self.post('station', '/cuts', self.cut_request(ticket, x=0), 409)
        self.assertEqual(self.cut_count(), 0)
        receipt = self.post('station', '/cuts', self.cut_request(ticket))
        self.assertEqual((receipt['placement']['x'], receipt['span']), (1, [0, 2]))

    def test_reinitialize(self):
        self.roll('CUSTOM', width=6, flaws=[[10, 12]])
        ticket = self.ticket(roll_id='CUSTOM', x=5, y=4)
        receipt = self.cut(ticket)
        before = self.workshop.allocations('CUSTOM')
        self.workshop.stop('desk')
        self.workshop.stop('station')
        with closing(open_desk(self.workshop.db_path('desk'))) as desk:
            self.assertEqual(desk.execute('SELECT count(*) FROM holds').fetchone()[0], 1)
        with closing(open_station(self.workshop.db_path('station'))) as station:
            self.assertEqual(station.execute('SELECT count(*) FROM receipts').fetchone()[0], 1)
        self.workshop.start('station')
        self.assertEqual(self.post('station', '/cuts', self.cut_request(ticket)), receipt)
        self.workshop.start('desk')
        self.assertEqual(self.get('/cut-tickets/T1'), ticket)
        self.assertEqual(self.workshop.allocations('CUSTOM'), before)
        handover = self.settlement(ticket, receipt)
        self.assertEqual(handover['actual_use']['span'], [4, 6])
        self.assertEqual(self.workshop.allocations('CUSTOM').holds, ())
