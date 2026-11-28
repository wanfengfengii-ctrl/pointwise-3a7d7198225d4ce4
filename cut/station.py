import argparse
from contextlib import closing
from functools import partial
from pathlib import Path

from cut.execute import CutRequest, execute_cut
from cut.intake import INTAKE_SCHEMA, intake_ticket
from cut.receipts import RECEIPT_SCHEMA
from cut.spoilage import SPOILAGE_SCHEMA, SpoilageReceipt, register_spoilage
from issue.packets import read_ticket_packet
from workshop_db import connect, initialize
from workshop_http import JsonHandler, serve_local
from workshop_values import missing


def open_station(db_path):
    return initialize(db_path, (INTAKE_SCHEMA, RECEIPT_SCHEMA, SPOILAGE_SCHEMA))


class StationHandler(JsonHandler):
    def __init__(self, *args, db_path, **kwargs):
        self.db_path = db_path
        super().__init__(*args, **kwargs)

    def dispatch(self, method, path, body):
        if method == 'POST':
            with closing(connect(self.db_path)) as db:
                if path == '/intake/cut-tickets':
                    return intake_ticket(db, read_ticket_packet(body)).to_payload()
                if path == '/cuts':
                    return execute_cut(db, CutRequest.read(body)).to_payload()
                if path == '/spoilages':
                    return register_spoilage(db, SpoilageReceipt.read_request(body)).to_payload()
        raise missing('Unknown station endpoint')


def serve_station(db_path, port=0):
    db_path = Path(db_path).resolve()
    with closing(open_station(db_path)):
        pass
    serve_local(partial(StationHandler, db_path=db_path), port)


def main():
    parser = argparse.ArgumentParser(description='Run the offline cutting station HTTP service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    serve_station(args.db, args.port)


if __name__ == '__main__':
    main()
