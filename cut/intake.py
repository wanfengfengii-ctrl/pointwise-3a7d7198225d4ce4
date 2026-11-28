from dataclasses import dataclass
import json

from issue.packets import FrozenTicket, canonical_ticket, read_ticket_packet
from workshop_db import write_transaction
from workshop_values import conflict


INTAKE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS intakes (
    ticket_id TEXT PRIMARY KEY NOT NULL,
    intake_id TEXT UNIQUE NOT NULL,
    packet TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class IntakeRecord:
    intake_id: str
    packet: FrozenTicket

    def to_payload(self):
        return {'intake_id': self.intake_id, 'ticket_id': self.packet.ticket_id}


def load_intake(db, ticket_id, *, archived=False):
    schema = 'returned' if archived else 'main'
    row = db.execute(f'SELECT intake_id, packet FROM {schema}.intakes WHERE ticket_id = ?',
                     (ticket_id,)).fetchone()
    if row is None:
        return None
    return IntakeRecord(row['intake_id'], read_ticket_packet(json.loads(row['packet'])))


def intake_ticket(db, packet):
    encoded = canonical_ticket(packet)
    with write_transaction(db):
        prior = load_intake(db, packet.ticket_id)
        if prior is not None:
            if canonical_ticket(prior.packet) != encoded:
                raise conflict('The station already holds different frozen contents for this ticket')
            return prior
        record = IntakeRecord(packet.ticket_id, packet)
        db.execute('INSERT INTO intakes (ticket_id, intake_id, packet) VALUES (?, ?, ?)',
                   (packet.ticket_id, record.intake_id, encoded))
        return record
