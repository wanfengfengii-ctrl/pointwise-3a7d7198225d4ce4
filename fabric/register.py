from dataclasses import dataclass
import json

from fabric.intervals import Span
from fabric.marks import normalize_flaws
from pattern.sizing import validate_grain
from workshop_db import write_transaction
from workshop_values import canonical_json, conflict, fields, grid, identifier


ROLL_SCHEMA = '''
CREATE TABLE IF NOT EXISTS rolls (
    roll_id TEXT PRIMARY KEY NOT NULL,
    payload TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class RollSpec:
    roll_id: str
    width: int
    length: int
    grain: str
    stripe_period: int
    flaws: tuple[Span, ...]

    @classmethod
    def read(cls, data):
        fields(data, ('roll_id', 'width', 'length', 'grain', 'stripe_period', 'flaws'))
        length = grid(data['length'], 'length', 1)
        return cls(
            identifier(data['roll_id'], 'roll_id'),
            grid(data['width'], 'width', 1),
            length,
            validate_grain(data['grain']),
            grid(data['stripe_period'], 'stripe_period', 1),
            normalize_flaws(data['flaws'], length),
        )

    def to_payload(self):
        return {
            'roll_id': self.roll_id, 'width': self.width, 'length': self.length,
            'grain': self.grain, 'stripe_period': self.stripe_period,
            'flaws': [flaw.to_payload() for flaw in self.flaws],
        }


def load_roll(db, roll_id):
    row = db.execute('SELECT payload FROM rolls WHERE roll_id = ?', (roll_id,)).fetchone()
    return None if row is None else RollSpec.read(json.loads(row['payload']))


def register_roll(db, roll):
    with write_transaction(db):
        prior = load_roll(db, roll.roll_id)
        if prior is not None:
            if prior != roll:
                raise conflict('roll_id is already registered with different measurements')
            return prior
        db.execute('INSERT INTO rolls (roll_id, payload) VALUES (?, ?)',
                   (roll.roll_id, canonical_json(roll.to_payload())))
        return roll
