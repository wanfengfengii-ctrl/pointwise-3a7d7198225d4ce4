import json
from dataclasses import dataclass

from fabric.geometry import Rect, contains_rect, subtract_rect
from fabric.seams import any_seam_crosses, seams_for_cut
from cut.split_store import (all_seams, available_pieces, find_split_receipt,
                             holding_station, load_split_intake)
from pattern.placement import Placement
from pattern.stripe import require_stripe_match
from workshop_db import write_transaction
from workshop_values import conflict, fields, identifier


@dataclass(frozen=True)
class SplitCutReceipt:
    cut_id: str
    operation_id: str
    ticket_id: str
    intake_id: str
    station_id: str
    rect: Rect
    placement: dict
    seams: tuple
    returned: bool = False

    def to_payload(self):
        return {
            'kind': 'split-cut',
            'cut_id': self.cut_id, 'operation_id': self.operation_id,
            'ticket_id': self.ticket_id, 'intake_id': self.intake_id,
            'station_id': self.station_id, 'rect': self.rect.to_payload(),
            'placement': self.placement,
            'seams': [seam.to_payload() for seam in self.seams],
            'returned': self.returned,
        }


class SplitCutRequest:
    def __init__(self, operation_id, ticket_id, placement):
        self.operation_id = operation_id
        self.ticket_id = ticket_id
        self.placement = placement

    @classmethod
    def read(cls, data):
        fields(data, ('operation_id', 'ticket_id', 'placement'))
        operation_id = identifier(data['operation_id'], 'operation_id')
        ticket_id = identifier(data['ticket_id'], 'ticket_id')
        placement = Placement.read(data['placement'])
        return cls(operation_id, ticket_id, placement.to_payload())


def _validate_placement(packet, placement_payload):
    placement = Placement.read(placement_payload)
    pattern = packet.pattern
    if placement.grain != pattern.size.grain or placement.grain != packet.grain:
        raise conflict('The cut grain must match the frozen pattern')
    from pattern.sizing import oriented_extent
    if placement.extent != oriented_extent(pattern.size):
        raise conflict('The cut dimensions differ from the oriented frozen pattern')
    cut_rect = Rect(placement.x, placement.y, placement.width, placement.length)
    if not contains_rect(packet.region, cut_rect):
        raise conflict('The cut lies outside the frozen split region')
    require_stripe_match(placement.y, _period(packet), pattern.stripe_offset)
    return placement, cut_rect


def _period(packet):
    return packet.stripe_period


def execute_split_cut(db, request, station_id):
    with write_transaction(db):
        prior = find_split_receipt(db, request.operation_id)
        if prior is not None:
            if (prior.ticket_id, prior.placement, prior.station_id) != (
                    request.ticket_id, request.placement, station_id):
                raise conflict('operation_id already identifies a different split cut')
            return prior
        intake = load_split_intake(db, request.ticket_id)
        if intake is None:
            raise conflict('The frozen split ticket has not been received')
        intake_id, packet = intake
        held = holding_station(db, request.ticket_id)
        if held is None or held[0] != station_id:
            raise conflict('This station does not currently hold the ticket')
        placement, cut_rect = _validate_placement(packet, request.placement)
        seams = all_seams(db, request.ticket_id)
        if any_seam_crosses(seams, cut_rect):
            raise conflict('The cut would merge pieces already separated by a blade seam')
        candidate = None
        for _piece_id, piece in available_pieces(db, request.ticket_id):
            if contains_rect(piece, cut_rect):
                candidate = piece
                break
        if candidate is None:
            raise conflict('No whole available piece contains the requested cut')
        new_seams = seams_for_cut(candidate, cut_rect)
        _apply_cut(db, request.ticket_id, candidate, cut_rect, new_seams)
        receipt = SplitCutReceipt(
            request.operation_id, request.operation_id, request.ticket_id,
            intake_id, station_id, cut_rect, request.placement, new_seams)
        db.execute('''INSERT INTO split_receipts
                      (cut_id, operation_id, ticket_id, intake_id, station_id,
                       rect, placement, seams) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                   (receipt.cut_id, receipt.operation_id, receipt.ticket_id, receipt.intake_id,
                    receipt.station_id, json.dumps(cut_rect.to_payload()),
                    json.dumps(request.placement),
                    json.dumps([seam.to_payload() for seam in new_seams])))
        return receipt


def _apply_cut(db, ticket_id, piece, cut_rect, new_seams):
    db.execute('UPDATE split_pieces SET available = 0 WHERE ticket_id = ? AND rect = ?',
               (ticket_id, json.dumps(piece.to_payload())))
    for remnant in subtract_rect(piece, cut_rect):
        piece_id = _next_piece_id(db, ticket_id)
        db.execute('INSERT INTO split_pieces (piece_id, ticket_id, rect, available) VALUES (?, ?, ?, 1)',
                   (piece_id, ticket_id, json.dumps(remnant.to_payload())))
    for seam in new_seams:
        seam_id = _next_seam_id(db, ticket_id)
        db.execute('INSERT INTO split_seams (seam_id, ticket_id, payload) VALUES (?, ?, ?)',
                   (seam_id, ticket_id, json.dumps(seam.to_payload())))


def _next_piece_id(db, ticket_id):
    count = db.execute('SELECT count(*) AS n FROM split_pieces WHERE ticket_id = ?',
                       (ticket_id,)).fetchone()['n']
    return f'{ticket_id}.P{count}'


def _next_seam_id(db, ticket_id):
    count = db.execute('SELECT count(*) AS n FROM split_seams WHERE ticket_id = ?',
                       (ticket_id,)).fetchone()['n']
    return f'{ticket_id}.SEAM{count}'
