from dataclasses import dataclass

from cut.intake import load_intake
from cut.receipts import CutReceipt, find_by_operation, find_by_ticket, save_receipt
from pattern.placement import Placement
from workshop_db import write_transaction
from workshop_values import conflict, fields, identifier


@dataclass(frozen=True)
class CutRequest:
    operation_id: str
    ticket_id: str
    placement: Placement

    @classmethod
    def read(cls, data):
        fields(data, ('operation_id', 'ticket_id', 'placement'))
        return cls(identifier(data['operation_id'], 'operation_id'),
                   identifier(data['ticket_id'], 'ticket_id'), Placement.read(data['placement']))


def execute_cut(db, request):
    with write_transaction(db):
        prior = find_by_operation(db, request.operation_id)
        if prior is not None:
            receipt = prior.receipt
            if (receipt.ticket_id, receipt.placement) != (request.ticket_id, request.placement):
                raise conflict('operation_id already identifies a different cut request')
            return receipt
        intake = load_intake(db, request.ticket_id)
        if intake is None:
            raise conflict('The frozen ticket has not been received')
        if find_by_ticket(db, request.ticket_id) is not None:
            raise conflict('This ticket has already been cut')
        if request.placement != intake.packet.placement:
            raise conflict('The actual placement differs from the complete frozen placement')
        receipt = CutReceipt(request.operation_id, request.operation_id, request.ticket_id,
                             intake.intake_id, request.placement, request.placement.span)
        return save_receipt(db, receipt)
