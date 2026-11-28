import argparse
from contextlib import closing
from functools import partial
from pathlib import Path

from accept.handover import HANDOVER_SCHEMA
from accept.history import get_handover
from accept.reconcile import SettlementRequest, settle_ticket
from accept.split_reconcile import (SPLIT_HANDOVER_SCHEMA, SplitSettlementRequest,
                                    get_split_handover, settle_split_ticket)
from fabric.holds import LEDGER_SCHEMA
from fabric.register import ROLL_SCHEMA, RollSpec, register_roll
from fabric.regions import REGION_LEDGER_SCHEMA, list_remnants
from issue.requests import TICKET_SCHEMA, TicketRequest, issue_ticket
from issue.retrieval import require_ticket
from issue.split_requests import (SPLIT_TICKET_SCHEMA, SplitTicketRequest,
                                  find_split_ticket, issue_split_ticket)
from pattern.catalog import PATTERN_SCHEMA, FrozenPattern, register_pattern
from workshop_db import connect, initialize
from workshop_http import JsonHandler, resource_id, serve_local
from workshop_values import identifier, missing


def open_desk(db_path):
    return initialize(db_path, (ROLL_SCHEMA, PATTERN_SCHEMA, LEDGER_SCHEMA,
                                REGION_LEDGER_SCHEMA, TICKET_SCHEMA, SPLIT_TICKET_SCHEMA,
                                HANDOVER_SCHEMA, SPLIT_HANDOVER_SCHEMA))


class DeskHandler(JsonHandler):
    def __init__(self, *args, db_path, station_db, shift, **kwargs):
        self.db_path = db_path
        self.station_db = station_db
        self.shift = shift
        super().__init__(*args, **kwargs)

    def dispatch(self, method, path, body):
        with closing(connect(self.db_path)) as db:
            if method == 'GET':
                ticket_id = resource_id(path, '/cut-tickets')
                if ticket_id is not None:
                    return require_ticket(db, ticket_id).to_payload()
                split_id = resource_id(path, '/split/cut-tickets')
                if split_id is not None:
                    return self._require_split_ticket(db, split_id).to_payload()
                handover_id = resource_id(path, '/handovers')
                if handover_id is not None:
                    return get_handover(db, handover_id).to_payload()
                split_handover = resource_id(path, '/split/handovers')
                if split_handover is not None:
                    return get_split_handover(db, split_handover)
                roll_id = resource_id(path, '/roll-remnants')
                if roll_id is not None:
                    return {'roll_id': roll_id,
                            'remnants': [rect.to_payload()
                                         for rect in list_remnants(db, roll_id)]}
            elif path == '/rolls':
                return register_roll(db, RollSpec.read(body)).to_payload()
            elif path == '/patterns':
                return register_pattern(db, FrozenPattern.read(body)).to_payload()
            elif path == '/cut-tickets':
                return issue_ticket(db, TicketRequest.read(body)).to_payload()
            elif path == '/split/cut-tickets':
                return issue_split_ticket(db, SplitTicketRequest.read(body)).to_payload()
            elif path == '/settlements':
                request = SettlementRequest.read(body)
                return settle_ticket(db, self.station_db, self.shift, request).to_payload()
            elif path == '/split/settlements':
                request = SplitSettlementRequest.read(body)
                return settle_split_ticket(db, self.station_db, self.shift, request)
        raise missing('Unknown desk endpoint')

    def _require_split_ticket(self, db, ticket_id):
        ticket = find_split_ticket(db, ticket_id)
        if ticket is None:
            raise missing('Unknown frozen split ticket')
        return ticket


def serve_desk(db_path, station_db, shift, port=0):
    db_path = Path(db_path).resolve()
    station_db = Path(station_db).resolve()
    if db_path == station_db or (db_path.exists() and station_db.exists() and db_path.samefile(station_db)):
        raise ValueError('Desk and station require two separate SQLite files')
    identifier(shift, 'shift')
    with closing(open_desk(db_path)):
        pass
    handler = partial(DeskHandler, db_path=db_path, station_db=station_db, shift=shift)
    serve_local(handler, port)


def main():
    parser = argparse.ArgumentParser(description='Run the pattern desk HTTP service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--station-db', required=True)
    parser.add_argument('--shift', required=True)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    serve_desk(args.db, args.station_db, args.shift, args.port)


if __name__ == '__main__':
    main()
