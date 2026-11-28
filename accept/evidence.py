from dataclasses import dataclass

from cut.intake import load_intake
from cut.receipts import CutReceipt, load_receipt
from cut.spoilage import SpoilageReceipt, find_spoilage_by_cut
from issue.packets import FrozenTicket, canonical_ticket
from workshop_values import Problem, canonical_json, conflict, identifier


@dataclass(frozen=True)
class CheckedEvidence:
    ticket: FrozenTicket
    receipt: CutReceipt
    disposition: str
    spoilage: SpoilageReceipt | None


def verify_evidence(db, ticket, supplied_cut, disposition, supplied_spoilage):
    try:
        cut_id = identifier(supplied_cut.get('cut_id'), 'cut_id')
    except Problem as exc:
        raise conflict('Provide an original cut receipt') from exc
    archived = load_receipt(db, cut_id, archived=True)
    if archived is None or archived.returned:
        raise conflict('The original cut is not available for settlement')
    receipt = archived.receipt
    if canonical_json(supplied_cut) != canonical_json(receipt.to_payload()):
        raise conflict('The submitted receipt differs from the station archive')
    intake = load_intake(db, receipt.ticket_id, archived=True)
    if (intake is None or receipt.intake_id != intake.intake_id
            or canonical_ticket(intake.packet) != canonical_ticket(ticket)):
        raise conflict('The original cut belongs to a different frozen ticket')
    if (receipt.placement, receipt.span) != (ticket.placement, ticket.span):
        raise conflict('The cut placement or material use differs from the frozen ticket')
    spoilage = find_spoilage_by_cut(db, cut_id, archived=True)
    if disposition == 'good':
        if spoilage is not None or supplied_spoilage is not None:
            raise conflict('A spoiled cut cannot be accepted as a good piece')
    elif (spoilage is None or supplied_spoilage is None
          or canonical_json(supplied_spoilage) != canonical_json(spoilage.to_payload())):
        raise conflict('The original spoilage receipt must accompany this cut')
    return CheckedEvidence(ticket, receipt, disposition, spoilage)
