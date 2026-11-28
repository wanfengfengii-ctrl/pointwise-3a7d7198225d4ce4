from dataclasses import dataclass
import json

from cut.receipts import load_receipt
from workshop_db import write_transaction
from workshop_values import canonical_json, conflict, fields, identifier, text


SPOILAGE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS spoilages (
    operation_id TEXT PRIMARY KEY NOT NULL,
    cut_id TEXT UNIQUE NOT NULL REFERENCES receipts(cut_id),
    payload TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class SpoilageReceipt:
    spoilage_id: str
    operation_id: str
    cut_id: str
    reason: str

    @classmethod
    def read_request(cls, data):
        fields(data, ('operation_id', 'cut_id', 'reason'))
        operation_id = identifier(data['operation_id'], 'operation_id')
        return cls(operation_id, operation_id, identifier(data['cut_id'], 'cut_id'),
                   text(data['reason'], 'reason', 500))

    def to_payload(self):
        return {
            'spoilage_id': self.spoilage_id, 'operation_id': self.operation_id,
            'cut_id': self.cut_id, 'reason': self.reason,
        }


def find_spoilage_by_cut(db, cut_id, *, archived=False):
    schema = 'returned' if archived else 'main'
    row = db.execute(f'SELECT payload FROM {schema}.spoilages WHERE cut_id = ?', (cut_id,)).fetchone()
    return None if row is None else SpoilageReceipt(**json.loads(row['payload']))


def register_spoilage(db, request):
    with write_transaction(db):
        row = db.execute('SELECT payload FROM spoilages WHERE operation_id = ?',
                         (request.operation_id,)).fetchone()
        if row is not None:
            prior = SpoilageReceipt(**json.loads(row['payload']))
            if prior != request:
                raise conflict('operation_id already identifies a different spoilage request')
            return prior
        cut = load_receipt(db, request.cut_id)
        if cut is None:
            raise conflict('Unknown original cut')
        if cut.returned or find_spoilage_by_cut(db, request.cut_id) is not None:
            raise conflict('The cut is already returned or has a spoilage record')
        db.execute('INSERT INTO spoilages (operation_id, cut_id, payload) VALUES (?, ?, ?)',
                   (request.operation_id, request.cut_id, canonical_json(request.to_payload())))
        return request
