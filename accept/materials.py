from accept.evidence import CheckedEvidence
from fabric.holds import MaterialPosting, post_actual_use


def post_settlement_materials(db, evidence: CheckedEvidence) -> MaterialPosting:
    ticket = evidence.ticket
    cut = evidence.receipt
    return post_actual_use(db, ticket.hold_id, ticket.ticket_id, ticket.roll_id,
                           cut.cut_id, cut.span)
