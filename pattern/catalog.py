from dataclasses import dataclass
import json

from pattern.sizing import SizeSpec, validate_size
from pattern.stripe import validate_requested_offset
from workshop_db import write_transaction
from workshop_values import canonical_json, conflict, fields, identifier, text


PATTERN_SCHEMA = '''
CREATE TABLE IF NOT EXISTS patterns (
    pattern_id TEXT PRIMARY KEY NOT NULL,
    payload TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class FrozenPattern:
    pattern_id: str
    piece: str
    size: SizeSpec
    stripe_offset: int

    @classmethod
    def read(cls, data):
        fields(data, ('pattern_id', 'piece', 'size', 'width', 'length', 'grain', 'stripe_offset'))
        size = validate_size(data['size'], data['width'], data['length'], data['grain'])
        return cls(identifier(data['pattern_id'], 'pattern_id'), text(data['piece'], 'piece'),
                   size, validate_requested_offset(data['stripe_offset']))

    def to_payload(self):
        return {
            'pattern_id': self.pattern_id, 'piece': self.piece, 'size': self.size.label,
            'width': self.size.width, 'length': self.size.length, 'grain': self.size.grain,
            'stripe_offset': self.stripe_offset,
        }


def load_pattern(db, pattern_id):
    row = db.execute('SELECT payload FROM patterns WHERE pattern_id = ?', (pattern_id,)).fetchone()
    return None if row is None else FrozenPattern.read(json.loads(row['payload']))


def register_pattern(db, pattern):
    with write_transaction(db):
        prior = load_pattern(db, pattern.pattern_id)
        if prior is not None:
            if prior != pattern:
                raise conflict('pattern_id is already frozen with a different pattern')
            return prior
        db.execute('INSERT INTO patterns (pattern_id, payload) VALUES (?, ?)',
                   (pattern.pattern_id, canonical_json(pattern.to_payload())))
        return pattern
