import json
from dataclasses import dataclass

from fabric.geometry import Rect, contains_rect, total_area
from fabric.regions import (list_remnants, load_region_hold, load_region_uses,
                            post_region_use, record_remnants, release_region_hold)
from cut.split_store import (load_archived_split_intake, load_split_receipt,
                             mark_split_receipt_returned)
from issue.split_packets import canonical_split_packet
from issue.split_requests import find_split_ticket
from workshop_db import attached_station, write_transaction
from workshop_values import canonical_json, conflict, fields, identifier, invalid


SPLIT_HANDOVER_SCHEMA = '''
CREATE TABLE IF NOT EXISTS split_handovers (
    handover_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    station_id TEXT NOT NULL,
    shift TEXT NOT NULL,
    request TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE (ticket_id, station_id)
);
'''


@dataclass(frozen=True)
class SplitSettlementRequest:
    ticket_id: str
    station_id: str
    receipts: tuple
    remainder_pieces: tuple

    @classmethod
    def read(cls, data):
        fields(data, ('ticket_id', 'station_id', 'receipts', 'remainder_pieces'))
        if not isinstance(data['receipts'], list):
            raise invalid('receipts must be an array')
        if not isinstance(data['remainder_pieces'], list):
            raise invalid('remainder_pieces must be an array')
        receipts = tuple(_require_receipt(item, index) for index, item in enumerate(data['receipts']))
        remainders = tuple(Rect.read(item, f'remainder_pieces[{index}]')
                           for index, item in enumerate(data['remainder_pieces']))
        return cls(identifier(data['ticket_id'], 'ticket_id'),
                   identifier(data['station_id'], 'station_id'), receipts, remainders)

    def key(self):
        return canonical_json({
            'ticket_id': self.ticket_id, 'station_id': self.station_id,
            'receipts': self.receipts, 'remainder_pieces':
                [rect.to_payload() for rect in self.remainder_pieces],
        })


def _require_receipt(item, index):
    if not isinstance(item, dict):
        raise invalid(f'receipts[{index}] must be an object')
    if 'cut_id' not in item:
        raise invalid(f'receipts[{index}] is missing cut_id')
    if item.get('kind', 'split-cut') != 'split-cut':
        raise invalid(f'receipts[{index}] is not a split-cut original')
    identifier(item['cut_id'], 'cut_id')
    return item


def find_split_handover(db, ticket_id, station_id):
    row = db.execute('SELECT request, payload FROM split_handovers WHERE ticket_id = ? AND station_id = ?',
                     (ticket_id, station_id)).fetchone()
    return None if row is None else (row['request'], json.loads(row['payload']))


def get_split_handover(db, handover_id):
    row = db.execute('SELECT payload FROM split_handovers WHERE handover_id = ?',
                     (handover_id,)).fetchone()
    from workshop_values import missing
    if row is None:
        raise missing('Unknown split handover')
    return json.loads(row['payload'])


def settle_split_ticket(db, station_db, shift, request):
    key = request.key()
    prior = find_split_handover(db, request.ticket_id, request.station_id)
    if prior is not None:
        if prior[0] != key:
            raise conflict('The split ticket already has a different settlement for this station')
        return prior[1]
    with attached_station(db, station_db), write_transaction(db):
        prior = find_split_handover(db, request.ticket_id, request.station_id)
        if prior is not None:
            if prior[0] != key:
                raise conflict('The split ticket already has a different settlement for this station')
            return prior[1]
        ticket = find_split_ticket(db, request.ticket_id)
        if ticket is None:
            raise conflict('Unknown frozen split ticket')
        verified = _verify_against_archive(db, request, ticket)
        archive_remainders = _archive_remainders(db, request.ticket_id)
        station_area = _station_held_area(db, request.ticket_id, request.station_id)
        _check_coverage(ticket.region, station_area, verified['cut_rects'],
                        request.remainder_pieces, archive_remainders)
        for cut_id in verified['cut_ids']:
            mark_split_receipt_returned(db, cut_id)
        for cut_id, rect in zip(verified['cut_ids'], verified['cut_rects']):
            post_region_use(db, request.ticket_id, ticket.roll_id, rect, cut_id)
        record_remnants(db, request.ticket_id, ticket.roll_id,
                        request.station_id, request.remainder_pieces)
        finished = _region_fully_accounted(db, ticket)
        if finished:
            release_region_hold(db, request.ticket_id)
        handover_id = f'{request.ticket_id}.{request.station_id}'
        handover = {
            'kind': 'split-handover', 'handover_id': handover_id,
            'ticket_id': request.ticket_id, 'station_id': request.station_id,
            'shift': shift, 'roll_id': ticket.roll_id,
            'cut_receipts': verified['receipts'],
            'actual_use': [rect.to_payload() for rect in verified['cut_rects']],
            'remainders': [rect.to_payload() for rect in request.remainder_pieces],
            'hold_released': finished,
        }
        db.execute('''INSERT INTO split_handovers
                      (handover_id, ticket_id, station_id, shift, request, payload)
                      VALUES (?, ?, ?, ?, ?, ?)''',
                   (handover_id, request.ticket_id, request.station_id, shift, key,
                    canonical_json(handover)))
        return handover


def _verify_against_archive(db, request, ticket):
    intake = load_archived_split_intake(db, request.ticket_id)
    if intake is None:
        raise conflict('The station never received this split ticket')
    intake_id, archived_packet = intake
    if canonical_split_packet(archived_packet) != canonical_split_packet(ticket):
        raise conflict('The station archive differs from the frozen split ticket')
    cut_rects = []
    cut_ids = []
    receipts = []
    for supplied in request.receipts:
        cut_id = identifier(supplied['cut_id'], 'cut_id')
        stored = load_split_receipt(db, cut_id, archived=True)
        if stored is None or stored.returned:
            raise conflict('An original split cut is not available for settlement')
        if stored.ticket_id != request.ticket_id or stored.station_id != request.station_id:
            raise conflict('A split cut belongs to another ticket or station')
        if stored.intake_id != intake_id:
            raise conflict('A split cut belongs to a different frozen intake')
        if canonical_json(supplied) != canonical_json(stored.to_payload()):
            raise conflict('The submitted split receipt differs from the station archive')
        cut_ids.append(cut_id)
        cut_rects.append(stored.rect)
        receipts.append(stored.to_payload())
    # Every committed blade on this station must be returned; none can be hidden.
    archived_rows = db.execute(
        'SELECT cut_id FROM returned.split_receipts WHERE ticket_id = ? AND station_id = ? ORDER BY cut_id',
        (request.ticket_id, request.station_id))
    archived_ids = tuple(row['cut_id'] for row in archived_rows)
    if sorted(archived_ids) != sorted(cut_ids):
        raise conflict('The settlement must account for every original cut on this station')
    return {'cut_ids': tuple(cut_ids), 'cut_rects': tuple(cut_rects), 'receipts': tuple(receipts)}


def _archive_remainders(db, ticket_id):
    rows = db.execute(
        'SELECT rect FROM returned.split_pieces WHERE ticket_id = ? AND available = 1 ORDER BY piece_id',
        (ticket_id,))
    return tuple(Rect.read(json.loads(row['rect']), 'remainder') for row in rows)


def _check_coverage(region, station_area, cut_rects, remainders, archive_remainders):
    if sorted((r.x, r.y, r.width, r.length) for r in remainders) != \
            sorted((r.x, r.y, r.width, r.length) for r in archive_remainders):
        raise conflict('The reported remainders must match the whole pieces still on site')
    pieces = (*cut_rects, *remainders)
    for rect in pieces:
        if not contains_rect(region, rect):
            raise conflict('A cut or remainder lies outside the frozen split region')
    from fabric.geometry import all_disjoint
    if not all_disjoint(pieces):
        raise conflict('The same region cannot be counted twice in a settlement')
    if total_area(cut_rects) + total_area(remainders) != station_area:
        raise conflict('Cuts and remainders do not account for the pieces held by this station')


def _station_held_area(db, ticket_id, station_id):
    """Area the station is accountable for: available pieces plus local cuts."""
    available_rows = db.execute(
        'SELECT rect FROM returned.split_pieces WHERE ticket_id = ? AND available = 1',
        (ticket_id,))
    available = tuple(Rect.read(json.loads(row['rect']), 'available') for row in available_rows)
    cut_rows = db.execute(
        'SELECT rect FROM returned.split_receipts WHERE ticket_id = ? AND station_id = ?',
        (ticket_id, station_id))
    cuts = tuple(Rect.read(json.loads(row['rect']), 'cut') for row in cut_rows)
    return total_area(available) + total_area(cuts)


def _region_fully_accounted(db, ticket):
    hold = load_region_hold(db, ticket.ticket_id)
    if hold is None:
        return True
    uses = load_region_uses(db, ticket.ticket_id)
    remaining = [use.rect for use in uses]
    remaining_area = total_area(remaining)
    known_remnants = list_remnants(db, ticket.ticket_id)
    return remaining_area + total_area(known_remnants) >= ticket.region.area
