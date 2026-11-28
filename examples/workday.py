import json
from pathlib import Path

from tests.support import Workshop, scenario


def require_equal(actual, expected):
    if actual != expected:
        raise AssertionError(f'Expected {expected!r}, received {actual!r}')


def main():
    sample = json.loads(Path(__file__).with_name('workday.json').read_text(encoding='utf-8'))
    with Workshop() as workshop:
        def request(side, method, path, body=None, *, status=200):
            observed, result = workshop.request(side, method, path, body)
            require_equal(observed, status)
            return result

        request('desk', 'POST', '/rolls', sample['roll'])
        request('desk', 'POST', '/patterns', sample['pattern'])
        tickets = [request('desk', 'POST', '/cut-tickets', body) for body in sample['tickets']]
        require_equal([(ticket['phase'], ticket['span']) for ticket in tickets], [(2, [2, 4]), (2, [6, 8])])
        for ticket in tickets:
            request('station', 'POST', '/intake/cut-tickets', ticket)
        workshop.stop('desk')
        first, second = tickets
        first_cut = {'operation_id': 'BLADE-1', 'ticket_id': first['ticket_id'], 'placement': first['placement']}
        lost = workshop.drop_after_cut_commits(first_cut)
        workshop.restart('station')
        good_cut = request('station', 'POST', '/cuts', first_cut)
        require_equal(good_cut, lost)
        bad_cut = request('station', 'POST', '/cuts', {
            'operation_id': 'BLADE-2', 'ticket_id': second['ticket_id'], 'placement': second['placement'],
        })
        bad_reason = request('station', 'POST', '/spoilages', {
            'operation_id': 'SPOIL-2', 'cut_id': bad_cut['cut_id'], 'reason': 'frayed edge',
        })
        workshop.stop('station')
        workshop.start('desk')
        good = request('desk', 'POST', '/settlements', {
            'ticket_id': 'FIRST', 'cut_receipt': good_cut, 'disposition': 'good',
        })
        bad = request('desk', 'POST', '/settlements', {
            'ticket_id': 'SECOND', 'cut_receipt': bad_cut, 'disposition': 'spoiled',
            'spoilage_receipt': bad_reason,
        })
        workshop.restart('desk', shift='Saturday-PM')
        original = request('desk', 'GET', '/handovers/FIRST')
        require_equal(original, good)
        require_equal(original['ticket'], first)
        require_equal(original['cut_receipt'], good_cut)
        require_equal(original['piece_id'], 'FIRST')
        require_equal(original['shift'], 'Saturday-AM')
        require_equal(bad['piece_id'], None)
        require_equal(bad['actual_use']['span'], [6, 8])
        require_equal(bad['spoilage_receipt'], bad_reason)
        reuse = {**sample['tickets'][1], 'ticket_id': 'REUSE'}
        request('desk', 'POST', '/cut-tickets', reuse, status=409)
        book = workshop.allocations('ROLL-SAT')
        spent = [entry.span.to_payload() for entry in book.spent]
        available = [span.to_payload() for span in book.available]
        require_equal(spent, [[2, 4], [6, 8]])
        require_equal(available, [[4, 6], [8, 16]])
        require_equal(book.holds, ())
        lot = {'piece_id': original['piece_id'], 'cut_id': original['cut_receipt']['cut_id'],
               'span': original['actual_use']['span']}
        require_equal(lot, {'piece_id': 'FIRST', 'cut_id': 'BLADE-1', 'span': [2, 4]})
        scenario('v6', sample['tickets'][0], {'piece_id': 'FIRST', 'cut_id': 'BLADE-1', 'span': [2, 4]},
                 lot, {'spent': [[2, 4], [6, 8]], 'available': [[4, 6], [8, 16]]},
                 {'spent': spent, 'available': available},
                 ['issue/requests.py', 'cut/execute.py', 'accept/reconcile.py', 'accept/history.py'],
                 'The first cut uses y=2 with length 2. The flaw and the two actual cuts occupy [0,4) and [6,8).')
        print(json.dumps({'good': good, 'spoiled': bad, 'available': available}, sort_keys=True))


if __name__ == '__main__':
    main()
