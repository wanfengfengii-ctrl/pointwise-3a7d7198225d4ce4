import json
from dataclasses import dataclass

from fabric.geometry import Rect
from fabric.regions import place_region_hold
from issue.retrieval import find_ticket
from issue.split_packets import FrozenSplitTicket, canonical_split_packet, read_split_packet
from issue.split_qualify import qualify_split_region
from pattern.catalog import load_pattern
from pattern.sizing import validate_grain
from workshop_db import write_transaction
from workshop_values import conflict, fields, identifier


SPLIT_TICKET_SCHEMA = '''
CREATE TABLE IF NOT EXISTS split_tickets (
    ticket_id TEXT PRIMARY KEY NOT NULL,
    payload TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class SplitTicketRequest:
    ticket_id: str
    roll_id: str
    pattern_id: str
    region: Rect
    grain: str

    @classmethod
    def read(cls, data):
        fields(data, ('ticket_id', 'roll_id', 'pattern_id', 'region', 'grain'))
        return cls(identifier(data['ticket_id'], 'ticket_id'),
                   identifier(data['roll_id'], 'roll_id'),
                   identifier(data['pattern_id'], 'pattern_id'),
                   Rect.read(data['region'], 'region'),
                   validate_grain(data['grain']))

    def matches(self, packet):
        return (self.roll_id, self.pattern_id, self.region, self.grain) == (
            packet.roll_id, packet.pattern.pattern_id, packet.region, packet.grain)


def find_split_ticket(db, ticket_id):
    row = db.execute('SELECT payload FROM split_tickets WHERE ticket_id = ?',
                     (ticket_id,)).fetchone()
    return None if row is None else read_split_packet(json.loads(row['payload']))


def issue_split_ticket(db, request):
    with write_transaction(db):
        prior = find_split_ticket(db, request.ticket_id)
        if prior is not None:
            if not request.matches(prior):
                raise conflict('split ticket_id already has different issuance facts')
            return prior
        if find_ticket(db, request.ticket_id) is not None:
            raise conflict('ticket_id is already used by a full-width ticket')
        qualified = qualify_split_region(db, request.roll_id, request.pattern_id,
                                         request.region, request.grain)
        hold = place_region_hold(db, request.ticket_id, request.roll_id, request.region)
        pattern = load_pattern(db, request.pattern_id)
        from fabric.register import load_roll
        roll = load_roll(db, request.roll_id)
        packet = FrozenSplitTicket(2, request.ticket_id, hold.hold_id, request.roll_id,
                                   pattern, request.region, request.grain, qualified.phase,
                                   roll.stripe_period, roll.width, roll.length)
        db.execute('INSERT INTO split_tickets (ticket_id, payload) VALUES (?, ?)',
                   (packet.ticket_id, canonical_split_packet(packet)))
        return packet
