import argparse
from contextlib import closing
from functools import partial
from pathlib import Path

from cut.execute import CutRequest, execute_cut
from cut.intake import INTAKE_SCHEMA, intake_ticket
from cut.receipts import RECEIPT_SCHEMA
from cut.spoilage import SPOILAGE_SCHEMA, SpoilageReceipt, register_spoilage
from cut.split_cuts import SplitCutRequest, execute_split_cut
from cut.split_manifest import build_return_manifest
from cut.split_store import SPLIT_INTAKE_SCHEMA, intake_split_ticket
from cut.split_transfer import TransferOffer, accept_transfer, offer_transfer
from issue.packets import read_ticket_packet
from workshop_db import connect, initialize
from workshop_http import JsonHandler, resource_id, serve_local
from workshop_values import missing, identifier


def open_station(db_path, station_id='MAIN'):
    return initialize(db_path, (INTAKE_SCHEMA, RECEIPT_SCHEMA, SPOILAGE_SCHEMA,
                                SPLIT_INTAKE_SCHEMA))


class StationHandler(JsonHandler):
    def __init__(self, *args, db_path, station_id, **kwargs):
        self.db_path = db_path
        self.station_id = station_id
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
                if path == '/split/intake':
                    return intake_split_ticket(db, _read_split_packet(body), self.station_id)
                if path == '/split/cuts':
                    return execute_split_cut(db, SplitCutRequest.read(body), self.station_id).to_payload()
                if path == '/split/transfers/offer':
                    return offer_transfer(db, TransferOffer.read(body), self.station_id)
                if path == '/split/transfers/accept':
                    return accept_transfer(db, body, self.station_id)
                if path == '/split/return-manifest':
                    return build_return_manifest(db, self.station_id)
        elif method == 'GET':
            with closing(connect(self.db_path)) as db:
                receipt_id = resource_id(path, '/split/cuts')
                if receipt_id is not None:
                    receipt = find_split_receipt_by_id(db, receipt_id)
                    if receipt is None:
                        raise missing('Unknown split cut')
                    return receipt.to_payload()
        raise missing('Unknown station endpoint')


def find_split_receipt_by_id(db, cut_id):
    row = db.execute('SELECT * FROM split_receipts WHERE cut_id = ?', (cut_id,)).fetchone()
    if row is None:
        return None
    from cut.split_store import _receipt_from_row
    return _receipt_from_row(row)


def _read_split_packet(body):
    from issue.split_packets import read_split_packet
    return read_split_packet(body)


def serve_station(db_path, port=0, station_id='MAIN'):
    db_path = Path(db_path).resolve()
    identifier(station_id, 'station_id')
    with closing(open_station(db_path, station_id)):
        pass
    serve_local(partial(StationHandler, db_path=db_path, station_id=station_id), port)


def main():
    parser = argparse.ArgumentParser(description='Run the offline cutting station HTTP service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--station-id', default='MAIN')
    args = parser.parse_args()
    serve_station(args.db, args.port, args.station_id)


if __name__ == '__main__':
    main()
