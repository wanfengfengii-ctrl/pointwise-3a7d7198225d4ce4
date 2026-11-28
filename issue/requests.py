from dataclasses import dataclass

from fabric.holds import place_hold
from issue.packets import canonical_ticket, freeze_ticket
from issue.qualify import qualify_ticket
from issue.retrieval import find_ticket
from pattern.placement import Placement
from workshop_db import write_transaction
from workshop_values import conflict, fields, identifier


TICKET_SCHEMA = '''
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY NOT NULL,
    payload TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class TicketRequest:
    ticket_id: str
    roll_id: str
    pattern_id: str
    placement: Placement

    @classmethod
    def read(cls, data):
        fields(data, ('ticket_id', 'roll_id', 'pattern_id', 'placement'))
        return cls(identifier(data['ticket_id'], 'ticket_id'), identifier(data['roll_id'], 'roll_id'),
                   identifier(data['pattern_id'], 'pattern_id'), Placement.read(data['placement']))

    def matches(self, packet):
        return (self.roll_id, self.pattern_id, self.placement) == (
            packet.roll_id, packet.pattern.pattern_id, packet.placement)


def issue_ticket(db, request):
    with write_transaction(db):
        prior = find_ticket(db, request.ticket_id)
        if prior is not None:
            if not request.matches(prior):
                raise conflict('ticket_id already has different issuance facts')
            return prior
        qualified = qualify_ticket(db, request.roll_id, request.pattern_id, request.placement)
        held = place_hold(db, request.ticket_id, request.roll_id, qualified.span)
        packet = freeze_ticket(request.ticket_id, held.hold_id, qualified)
        db.execute('INSERT INTO tickets (ticket_id, payload) VALUES (?, ?)',
                   (packet.ticket_id, canonical_ticket(packet)))
        return packet
