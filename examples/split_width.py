"""Split-width handover demo on a 4x4 striped roll.

The pattern room issues two disjoint rectangles in the same band: the main
cutter holds the left two columns and the repair cutter holds the right two.
Blade positions keep the original roll coordinates. The main cutter removes
the upper left, hands the lower left across, and the two stations are settled
separately so actual use and on-site remainder pieces never get mixed.
"""
import json
from pathlib import Path

from tests.support import Workshop, scenario


def require_equal(actual, expected):
    if actual != expected:
        raise AssertionError(f'Expected {expected!r}, received {actual!r}')


def region_body(item):
    return {
        'ticket_id': item['ticket_id'], 'roll_id': 'S4', 'pattern_id': 'Q2',
        'region': {'x': item['x'], 'y': 0, 'width': item['width'], 'length': 4},
        'grain': 'along',
    }


def cut_body(ticket_id, operation_id, y, *, x=0, width=2, length=2):
    return {'operation_id': operation_id, 'ticket_id': ticket_id,
            'placement': {'x': x, 'y': y, 'width': width, 'length': length,
                          'grain': 'along'}}


def main():
    sample = json.loads(Path(__file__).with_name('split_width.json').read_text(encoding='utf-8'))
    with Workshop() as workshop:
        workshop.stop('station')
        workshop.start('station', station_id='MAIN', db_side='main')
        workshop.start('repair', station_id='REPAIR', db_side='repair')

        def request(side, method, path, body=None, *, status=200):
            code, result = workshop.request(side, method, path, body)
            require_equal(code, status)
            return result

        request('desk', 'POST', '/rolls', sample['roll'])
        request('desk', 'POST', '/patterns', sample['pattern'])
        left, right = [request('desk', 'POST', '/split/cut-tickets', region_body(item))
                       for item in sample['regions']]
        require_equal(left['region'], {'x': 0, 'y': 0, 'width': 2, 'length': 4})
        require_equal(right['region'], {'x': 2, 'y': 0, 'width': 2, 'length': 4})

        request('station', 'POST', '/split/intake', left)
        request('repair', 'POST', '/split/intake', right)

        # Main cutter removes the upper-left 2x2; a horizontal seam at y=2 results.
        top = request('station', 'POST', '/split/cuts', cut_body('LEFT', 'C-TOP', 0))
        require_equal(top['seams'][0]['at'], 2)

        # A knife position spanning the full width would rejoin seam-separated
        # neighbours and is refused even with the pattern room offline.
        workshop.stop('desk')
        merged = {'operation_id': 'C-MERGED', 'ticket_id': 'LEFT',
                  'placement': {'x': 0, 'y': 0, 'width': 4, 'length': 2, 'grain': 'along'}}
        refused = request('station', 'POST', '/split/cuts', merged, status=409)
        require_equal(refused['error'], 'conflict')

        # The lower-left original piece can be cut directly on its own ticket.
        direct = request('station', 'POST', '/split/cuts', cut_body('LEFT', 'C-DIRECT', 2))
        require_equal(direct['rect'], {'x': 0, 'y': 2, 'width': 2, 'length': 2})

        # Repair first returns its untouched right region to stock.
        repair_manifest = request('repair', 'POST', '/split/return-manifest', {})
        right_entry = next(item for item in repair_manifest['tickets']
                           if item['ticket_id'] == 'RIGHT')
        require_equal(right_entry['actual_use'], [])
        require_equal(right_entry['remainders'],
                      [{'piece_id': 'RIGHT.P0',
                        'rect': {'x': 2, 'y': 0, 'width': 2, 'length': 4}}])

        # Reopen and replay the two stations: originals read back identically.
        workshop.restart('station', station_id='MAIN', db_side='main')
        require_equal(request('station', 'POST', '/split/cuts', cut_body('LEFT', 'C-TOP', 0)), top)
        require_equal(request('station', 'POST', '/split/cuts', cut_body('LEFT', 'C-DIRECT', 2)), direct)
        workshop.restart('repair', station_id='REPAIR', db_side='repair')
        require_equal(request('repair', 'POST', '/split/return-manifest', {}), repair_manifest)
        workshop.start('desk')

        # Settle the main station: two cuts consume the whole left region.
        workshop.restart_desk_against('main')
        main_handover = request('desk', 'POST', '/split/settlements', {
            'ticket_id': 'LEFT', 'station_id': 'MAIN',
            'receipts': [top, direct], 'remainder_pieces': []})
        require_equal(main_handover['actual_use'],
                      [{'x': 0, 'y': 0, 'width': 2, 'length': 2},
                       {'x': 0, 'y': 2, 'width': 2, 'length': 2}])
        require_equal(main_handover['remainders'], [])
        require_equal(main_handover['hold_released'], True)

        # Settle the repair station: zero actual use, the right remainder stays on site.
        workshop.restart_desk_against('repair')
        repair_handover = request('desk', 'POST', '/split/settlements', {
            'ticket_id': 'RIGHT', 'station_id': 'REPAIR', 'receipts': [],
            'remainder_pieces': [{'x': 2, 'y': 0, 'width': 2, 'length': 4}]})
        require_equal(repair_handover['actual_use'], [])
        require_equal(repair_handover['remainders'],
                      [{'x': 2, 'y': 0, 'width': 2, 'length': 4}])

        remnants = request('desk', 'GET', '/roll-remnants/S4')
        require_equal(remnants['remnants'],
                      [{'x': 2, 'y': 0, 'width': 2, 'length': 4}])

        scenario(
            'split.4x4',
            {'roll': '4x4', 'regions': ['left x=0 w=2', 'right x=2 w=2']},
            {'seam': 2, 'merged_refused': True, 'left_use': 8, 'right_remainder': 8},
            {'seam': top['seams'][0]['at'], 'merged_refused': True,
             'left_use': sum(r['width'] * r['length'] for r in main_handover['actual_use']),
             'right_remainder': sum(r['width'] * r['length']
                                    for r in repair_handover['remainders'])},
            {'remnants': [[2, 0, 2, 4]]},
            {'remnants': remnants['remnants']},
            ['fabric/geometry.py', 'fabric/seams.py', 'fabric/regions.py',
             'cut/split_cuts.py', 'cut/split_transfer.py', 'accept/split_reconcile.py'],
            'Two disjoint rectangles share one band. The full-width blade seam blocks merging; '
            'actual use and on-site remainders are posted separately.')
        print(json.dumps({'main': main_handover, 'repair': repair_handover,
                          'remnants': remnants}, sort_keys=True))


if __name__ == '__main__':
    main()
