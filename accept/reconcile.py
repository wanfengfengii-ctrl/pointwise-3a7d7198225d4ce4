from dataclasses import dataclass

from accept.evidence import verify_evidence
from accept.handover import seal_handover
from accept.history import find_settlement
from accept.materials import post_settlement_materials
from cut.receipts import mark_receipt_returned
from issue.retrieval import require_ticket
from workshop_db import attached_station, write_transaction
from workshop_values import canonical_json, conflict, fields, identifier, invalid


@dataclass(frozen=True)
class SettlementRequest:
    ticket_id: str
    cut_receipt: dict
    disposition: str
    spoilage_receipt: dict | None

    @classmethod
    def read(cls, data):
        fields(data, ('ticket_id',), ('cut_receipt', 'disposition', 'spoilage_receipt'))
        ticket_id = identifier(data['ticket_id'], 'ticket_id')
        cut = data.get('cut_receipt')
        disposition = data.get('disposition')
        spoilage = data.get('spoilage_receipt')
        if not isinstance(cut, dict) or disposition is None:
            raise conflict('Settlement requires the original cut and a disposition')
        if disposition not in ('good', 'spoiled'):
            raise invalid('disposition must be good or spoiled')
        if spoilage is not None and not isinstance(spoilage, dict):
            raise conflict('Expected an original spoilage receipt')
        return cls(ticket_id, cut, disposition, spoilage)

    def key(self):
        return canonical_json({
            'ticket_id': self.ticket_id, 'cut_receipt': self.cut_receipt,
            'disposition': self.disposition, 'spoilage_receipt': self.spoilage_receipt,
        })


def _replay(db, ticket_id, request_key):
    prior = find_settlement(db, ticket_id)
    if prior is None:
        return None
    if prior.request_key != request_key:
        raise conflict('The ticket already has a different settlement')
    return prior.handover


def settle_ticket(db, station_db, shift, request):
    request_key = request.key()
    prior = _replay(db, request.ticket_id, request_key)
    if prior is not None:
        return prior
    require_ticket(db, request.ticket_id, for_settlement=True)
    with attached_station(db, station_db), write_transaction(db):
        prior = _replay(db, request.ticket_id, request_key)
        if prior is not None:
            return prior
        ticket = require_ticket(db, request.ticket_id, for_settlement=True)
        evidence = verify_evidence(db, ticket, request.cut_receipt, request.disposition,
                                   request.spoilage_receipt)
        mark_receipt_returned(db, evidence.receipt.cut_id)
        material = post_settlement_materials(db, evidence)
        return seal_handover(db, evidence, material, shift, request_key)
