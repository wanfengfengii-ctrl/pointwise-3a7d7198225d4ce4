from cut.split_store import available_pieces, find_split_receipts_by_ticket


def build_return_manifest(db, station_id):
    """Separate actual fabric use from remainder pieces still on site.

    The manifest never counts a region twice: every committed cut is listed
    under ``actual_use`` and only still-available whole pieces under
    ``remainders``. The same facts are re-derived on every call so a replay
    after a reopen returns the identical original.
    """
    rows = db.execute('SELECT DISTINCT ticket_id FROM split_holdings WHERE station_id = ? ORDER BY ticket_id',
                      (station_id,))
    tickets = []
    for row in rows:
        ticket_id = row['ticket_id']
        cuts = [receipt.to_payload() for receipt in find_split_receipts_by_ticket(db, ticket_id)]
        pieces = [{'piece_id': piece_id, 'rect': rect.to_payload()}
                  for piece_id, rect in available_pieces(db, ticket_id)]
        tickets.append({'ticket_id': ticket_id, 'actual_use': cuts, 'remainders': pieces})
    return {'kind': 'split-return-manifest', 'station_id': station_id, 'tickets': tickets}
