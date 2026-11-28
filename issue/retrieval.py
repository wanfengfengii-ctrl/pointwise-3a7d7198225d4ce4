import json

from issue.packets import read_ticket_packet
from workshop_values import conflict, missing


def find_ticket(db, ticket_id):
    row = db.execute('SELECT payload FROM tickets WHERE ticket_id = ?', (ticket_id,)).fetchone()
    return None if row is None else read_ticket_packet(json.loads(row['payload']))


def require_ticket(db, ticket_id, *, for_settlement=False):
    ticket = find_ticket(db, ticket_id)
    if ticket is None:
        error = conflict if for_settlement else missing
        raise error('Unknown frozen ticket')
    return ticket
