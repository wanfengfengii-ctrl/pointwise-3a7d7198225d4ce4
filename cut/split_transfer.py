import json

from fabric.geometry import Rect, contains_rect, overlaps_rect
from fabric.seams import Seam, any_seam_crosses
from cut.split_store import (all_seams, available_pieces, holding_station,
                             load_split_intake)
from issue.split_packets import canonical_split_packet, read_split_packet
from workshop_db import write_transaction
from workshop_values import canonical_json, conflict, fields, identifier, invalid


class TransferOffer:
    def __init__(self, transfer_id, ticket_id, rect):
        self.transfer_id = transfer_id
        self.ticket_id = ticket_id
        self.rect = rect

    @classmethod
    def read(cls, data):
        fields(data, ('transfer_id', 'ticket_id', 'rect'))
        return cls(identifier(data['transfer_id'], 'transfer_id'),
                   identifier(data['ticket_id'], 'ticket_id'),
                   Rect.read(data['rect'], 'rect'))


def offer_transfer(db, request, station_id):
    with write_transaction(db):
        prior = _prior_transfer(db, request.transfer_id)
        if prior is not None:
            return prior
        held = holding_station(db, request.ticket_id)
        if held is None or held[0] != station_id:
            raise conflict('This station does not hold the requested ticket')
        intake = load_split_intake(db, request.ticket_id)
        if intake is None:
            raise conflict('The frozen split ticket has not been received')
        _intake_id, packet = intake
        if not contains_rect(packet.region, request.rect):
            raise conflict('The offered rect is outside the original split region')
        seams = all_seams(db, request.ticket_id)
        if any_seam_crosses(seams, request.rect):
            raise conflict('Adjacent pieces separated by a blade seam cannot be handed over as one whole piece')
        matched = None
        for _piece_id, piece in available_pieces(db, request.ticket_id):
            if piece == request.rect:
                matched = piece
                break
        if matched is None:
            raise conflict('Only a currently available whole piece can be transferred')
        retained = [piece.to_payload() for _id, piece in available_pieces(db, request.ticket_id)
                    if piece != matched]
        db.execute('UPDATE split_pieces SET available = 0 WHERE ticket_id = ? AND rect = ?',
                   (request.ticket_id, json.dumps(matched.to_payload())))
        payload = {
            'kind': 'split-transfer', 'version': 1,
            'transfer_id': request.transfer_id, 'ticket_id': request.ticket_id,
            'from_station': station_id, 'rect': matched.to_payload(),
            'packet': packet.to_payload(),
            'seams': [seam.to_payload() for seam in seams],
            'retained_pieces': retained,
        }
        db.execute('INSERT INTO split_transfers (transfer_id, ticket_id, rect, payload) VALUES (?, ?, ?, ?)',
                   (request.transfer_id, request.ticket_id,
                    json.dumps(matched.to_payload()), canonical_json(payload)))
        return payload


def accept_transfer(db, payload, station_id):
    _validate_transfer_payload(payload)
    transfer_id = identifier(payload['transfer_id'], 'transfer_id')
    with write_transaction(db):
        prior = _prior_transfer(db, transfer_id)
        if prior is not None:
            if canonical_json(prior) != canonical_json(payload):
                raise conflict('transfer_id already identifies a different handover')
            prior_packet = read_split_packet(prior['packet'])
            # An identical replay only returns the original when this station is
            # the recorded receiver; otherwise the region would be double counted.
            if _station_holds_piece(db, prior_packet.ticket_id,
                                    Rect.read(prior['rect'], 'rect')):
                return {'transfer_id': transfer_id, 'ticket_id': prior_packet.ticket_id,
                        'intake_id': prior_packet.ticket_id, 'rect': prior['rect']}
            raise conflict('The handed region is already counted on this station')
        packet = read_split_packet(payload['packet'])
        rect = Rect.read(payload['rect'], 'rect')
        if not contains_rect(packet.region, rect):
            raise conflict('The handed rect is outside the original roll phase region')
        seams = tuple(Seam.read(item) for item in payload['seams'])
        if any_seam_crosses(seams, rect):
            raise conflict('Adjacent pieces separated by a blade seam cannot be accepted as one whole piece')
        if _overlaps_any_available(db, rect):
            raise conflict('The handed region is already counted on this station')
        _ensure_intake_and_holding(db, packet, station_id)
        db.execute('INSERT INTO split_pieces (piece_id, ticket_id, rect, available) VALUES (?, ?, ?, 1)',
                   (f'{packet.ticket_id}.T.{transfer_id}', packet.ticket_id,
                    json.dumps(rect.to_payload())))
        db.execute('INSERT INTO split_transfers (transfer_id, ticket_id, rect, payload) VALUES (?, ?, ?, ?)',
                   (transfer_id, packet.ticket_id, json.dumps(rect.to_payload()),
                    canonical_json(payload)))
        return {'transfer_id': transfer_id, 'ticket_id': packet.ticket_id,
                'intake_id': packet.ticket_id, 'rect': rect.to_payload()}


def _validate_transfer_payload(payload):
    if not isinstance(payload, dict):
        raise invalid('The transfer payload must be an object')
    fields(payload, ('kind', 'version', 'transfer_id', 'ticket_id', 'from_station',
                     'rect', 'packet', 'seams', 'retained_pieces'))
    if payload['kind'] != 'split-transfer' or payload['version'] != 1:
        raise invalid('Unsupported transfer payload')
    if not isinstance(payload['seams'], list) or not isinstance(payload['retained_pieces'], list):
        raise invalid('The transfer payload has malformed seam or piece lists')


def _ensure_intake_and_holding(db, packet, station_id):
    encoded = canonical_split_packet(packet)
    db.execute('INSERT OR IGNORE INTO split_intakes (intake_id, ticket_id, packet) VALUES (?, ?, ?)',
               (packet.ticket_id, packet.ticket_id, encoded))
    held = holding_station(db, packet.ticket_id)
    if held is None:
        db.execute('INSERT INTO split_holdings (ticket_id, intake_id, station_id) VALUES (?, ?, ?)',
                   (packet.ticket_id, packet.ticket_id, station_id))
    elif held[0] != station_id:
        raise conflict('The ticket is held by another station')


def _overlaps_any_available(db, rect):
    rows = db.execute('SELECT ticket_id, rect FROM split_pieces WHERE available = 1')
    for row in rows:
        if overlaps_rect(rect, Rect.read(json.loads(row['rect']), 'rect')):
            return True
    return False


def _station_holds_piece(db, ticket_id, rect):
    rows = db.execute(
        'SELECT rect FROM split_pieces WHERE ticket_id = ? AND available = 1', (ticket_id,))
    target = json.dumps(rect.to_payload())
    return any(row['rect'] == target for row in rows)


def _prior_transfer(db, transfer_id):
    row = db.execute('SELECT payload FROM split_transfers WHERE transfer_id = ?',
                     (transfer_id,)).fetchone()
    return None if row is None else json.loads(row['payload'])
