from dataclasses import dataclass
import json

from accept.handover import Handover
from workshop_values import missing


@dataclass(frozen=True)
class SettlementRecord:
    request_key: str
    handover: Handover


def _handover(row):
    return Handover.from_payload(json.loads(row['payload']))


def find_settlement(db, ticket_id):
    row = db.execute('SELECT request, payload FROM handovers WHERE ticket_id = ?', (ticket_id,)).fetchone()
    return None if row is None else SettlementRecord(row['request'], _handover(row))


def get_handover(db, handover_id):
    row = db.execute('SELECT payload FROM handovers WHERE handover_id = ?', (handover_id,)).fetchone()
    if row is None:
        raise missing('Unknown handover')
    return _handover(row)


def list_shift_handovers(db, shift):
    rows = db.execute('SELECT payload FROM handovers WHERE shift = ? ORDER BY handover_id', (shift,))
    return tuple(_handover(row) for row in rows)
