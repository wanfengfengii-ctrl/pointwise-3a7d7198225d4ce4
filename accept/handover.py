from dataclasses import dataclass

from accept.evidence import CheckedEvidence
from cut.receipts import CutReceipt
from cut.spoilage import SpoilageReceipt
from fabric.holds import ActualUse, MaterialPosting
from fabric.intervals import Span
from issue.packets import FrozenTicket, read_ticket_packet
from workshop_values import canonical_json


HANDOVER_SCHEMA = '''
CREATE TABLE IF NOT EXISTS handovers (
    handover_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT UNIQUE NOT NULL REFERENCES tickets(ticket_id),
    shift TEXT NOT NULL,
    request TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS handovers_shift ON handovers (shift, handover_id);
'''


@dataclass(frozen=True)
class Handover:
    handover_id: str
    piece_id: str | None
    shift: str
    disposition: str
    ticket: FrozenTicket
    cut_receipt: CutReceipt
    spoilage_receipt: SpoilageReceipt | None
    actual: ActualUse
    released: tuple[Span, ...]

    @classmethod
    def from_payload(cls, data):
        raw_use = data['actual_use']
        actual = ActualUse(raw_use['ticket_id'], raw_use['cut_id'], raw_use['roll_id'],
                           Span.read(raw_use['span']))
        raw_spoilage = data['spoilage_receipt']
        spoilage = None if raw_spoilage is None else SpoilageReceipt(**raw_spoilage)
        return cls(data['handover_id'], data['piece_id'], data['shift'], data['disposition'],
                   read_ticket_packet(data['ticket']), CutReceipt.from_payload(data['cut_receipt']),
                   spoilage, actual, tuple(Span.read(span) for span in data['released']))

    def to_payload(self):
        return {
            'handover_id': self.handover_id, 'piece_id': self.piece_id,
            'shift': self.shift, 'disposition': self.disposition,
            'ticket': self.ticket.to_payload(), 'cut_receipt': self.cut_receipt.to_payload(),
            'spoilage_receipt': self.spoilage_receipt.to_payload() if self.spoilage_receipt else None,
            'actual_use': self.actual.to_payload(),
            'released': [span.to_payload() for span in self.released],
        }


def seal_handover(db, evidence: CheckedEvidence, material: MaterialPosting, shift, request_key):
    ticket_id = evidence.ticket.ticket_id
    piece_id = ticket_id if evidence.disposition == 'good' else None
    handover = Handover(ticket_id, piece_id, shift, evidence.disposition, evidence.ticket,
                        evidence.receipt, evidence.spoilage, material.actual, material.released)
    db.execute('INSERT INTO handovers (handover_id, ticket_id, shift, request, payload) VALUES (?, ?, ?, ?, ?)',
               (handover.handover_id, ticket_id, shift, request_key, canonical_json(handover.to_payload())))
    return handover
