import json

from fabric.geometry import Rect
from fabric.seams import Seam
from issue.split_packets import canonical_split_packet, read_split_packet
from workshop_db import write_transaction
from workshop_values import conflict


SPLIT_INTAKE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS split_intakes (
    intake_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT UNIQUE NOT NULL,
    packet TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS split_holdings (
    ticket_id TEXT PRIMARY KEY NOT NULL,
    intake_id TEXT NOT NULL,
    station_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS split_pieces (
    piece_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    rect TEXT NOT NULL,
    available INTEGER NOT NULL CHECK (available IN (0, 1))
);
CREATE INDEX IF NOT EXISTS split_pieces_ticket ON split_pieces (ticket_id);
CREATE TABLE IF NOT EXISTS split_receipts (
    cut_id TEXT PRIMARY KEY NOT NULL,
    operation_id TEXT UNIQUE NOT NULL,
    ticket_id TEXT NOT NULL,
    intake_id TEXT NOT NULL,
    station_id TEXT NOT NULL,
    rect TEXT NOT NULL,
    placement TEXT NOT NULL,
    seams TEXT NOT NULL,
    returned INTEGER NOT NULL DEFAULT 0 CHECK (returned IN (0, 1))
);
CREATE INDEX IF NOT EXISTS split_receipts_ticket ON split_receipts (ticket_id);
CREATE TABLE IF NOT EXISTS split_seams (
    seam_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS split_seams_ticket ON split_seams (ticket_id);
CREATE TABLE IF NOT EXISTS split_transfers (
    transfer_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    rect TEXT NOT NULL,
    payload TEXT NOT NULL
);
'''


def load_split_intake(db, ticket_id, *, archived=False):
    schema = 'returned' if archived else 'main'
    row = db.execute(f'SELECT intake_id, packet FROM {schema}.split_intakes WHERE ticket_id = ?',
                     (ticket_id,)).fetchone()
    if row is None:
        return None
    return row['intake_id'], read_split_packet(json.loads(row['packet']))


def _validate_packet_facts(packet):
    # Offline integrity check against the roll facts carried in the original.
    region = packet.region
    if (region.x < 0 or region.y < 0
            or region.x_stop > packet.roll_width or region.y_stop > packet.roll_length):
        raise conflict('The split region lies outside the frozen roll')
    from pattern.sizing import oriented_extent
    width, length = oriented_extent(packet.pattern.size)
    if region.width < width or region.length < length:
        raise conflict('The split region cannot contain the frozen pattern')
    if region.y % packet.stripe_period != packet.pattern.stripe_offset:
        raise conflict('The split region phase is inconsistent with the frozen pattern')


def intake_split_ticket(db, packet, station_id):
    _validate_packet_facts(packet)
    encoded = canonical_split_packet(packet)
    with write_transaction(db):
        prior = load_split_intake(db, packet.ticket_id)
        if prior is not None:
            prior_intake, prior_packet = prior
            if canonical_split_packet(prior_packet) != encoded:
                raise conflict('The station already holds different split contents for this ticket')
            return {'intake_id': prior_intake, 'ticket_id': packet.ticket_id}
        intake_id = packet.ticket_id
        db.execute('INSERT INTO split_intakes (intake_id, ticket_id, packet) VALUES (?, ?, ?)',
                   (intake_id, packet.ticket_id, encoded))
        db.execute('INSERT INTO split_holdings (ticket_id, intake_id, station_id) VALUES (?, ?, ?)',
                   (packet.ticket_id, intake_id, station_id))
        db.execute('INSERT INTO split_pieces (piece_id, ticket_id, rect, available) VALUES (?, ?, ?, 1)',
                   (f'{packet.ticket_id}.P0', packet.ticket_id,
                    json.dumps(packet.region.to_payload())))
        return {'intake_id': intake_id, 'ticket_id': packet.ticket_id}


def _rect(value):
    return Rect.read(json.loads(value), 'rect')


def available_pieces(db, ticket_id):
    rows = db.execute('SELECT piece_id, rect FROM split_pieces WHERE ticket_id = ? AND available = 1',
                      (ticket_id,))
    return tuple((row['piece_id'], _rect(row['rect'])) for row in rows)


def all_seams(db, ticket_id):
    rows = db.execute('SELECT payload FROM split_seams WHERE ticket_id = ? ORDER BY seam_id',
                      (ticket_id,))
    return tuple(Seam.read(json.loads(row['payload'])) for row in rows)


def find_split_receipt(db, operation_id):
    row = db.execute('SELECT * FROM split_receipts WHERE operation_id = ?',
                     (operation_id,)).fetchone()
    return None if row is None else _receipt_from_row(row)


def find_split_receipts_by_ticket(db, ticket_id):
    rows = db.execute('SELECT * FROM split_receipts WHERE ticket_id = ? ORDER BY cut_id',
                      (ticket_id,))
    return tuple(_receipt_from_row(row) for row in rows)


def load_split_receipt(db, cut_id, *, archived=False):
    schema = 'returned' if archived else 'main'
    row = db.execute(f'SELECT * FROM {schema}.split_receipts WHERE cut_id = ?',
                     (cut_id,)).fetchone()
    return None if row is None else _receipt_from_row(row)


def _receipt_from_row(row):
    from cut.split_cuts import SplitCutReceipt
    return SplitCutReceipt(
        cut_id=row['cut_id'], operation_id=row['operation_id'], ticket_id=row['ticket_id'],
        intake_id=row['intake_id'], station_id=row['station_id'],
        rect=_rect(row['rect']),
        placement=json.loads(row['placement']),
        seams=tuple(Seam.read(item) for item in json.loads(row['seams'])),
        returned=bool(row['returned']))


def holding_station(db, ticket_id):
    row = db.execute('SELECT station_id, intake_id FROM split_holdings WHERE ticket_id = ?',
                     (ticket_id,)).fetchone()
    return None if row is None else (row['station_id'], row['intake_id'])


def mark_split_receipt_returned(db, cut_id):
    changed = db.execute(
        'UPDATE returned.split_receipts SET returned = 1 WHERE cut_id = ? AND returned = 0',
        (cut_id,)).rowcount
    if changed != 1:
        raise conflict('The original split cut is not awaiting return')


def load_archived_split_intake(db, ticket_id):
    return load_split_intake(db, ticket_id, archived=True)
