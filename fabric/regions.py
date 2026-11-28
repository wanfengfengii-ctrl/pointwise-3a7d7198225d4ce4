import json
from dataclasses import dataclass

from fabric.geometry import Rect, as_band_rect, contains_rect, overlaps_rect
from fabric.holds import load_roll_allocations
from fabric.register import RollSpec, load_roll
from workshop_values import canonical_json, conflict


REGION_LEDGER_SCHEMA = '''
CREATE TABLE IF NOT EXISTS region_holds (
    hold_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT UNIQUE NOT NULL,
    roll_id TEXT NOT NULL REFERENCES rolls(roll_id),
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    width INTEGER NOT NULL,
    length INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS region_holds_roll ON region_holds (roll_id, ticket_id);
CREATE TABLE IF NOT EXISTS region_use (
    cut_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    roll_id TEXT NOT NULL REFERENCES rolls(roll_id),
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    width INTEGER NOT NULL,
    length INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS region_use_roll ON region_use (roll_id, ticket_id);
CREATE TABLE IF NOT EXISTS region_remnants (
    remnant_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT NOT NULL,
    station_id TEXT NOT NULL,
    roll_id TEXT NOT NULL REFERENCES rolls(roll_id),
    payload TEXT NOT NULL,
    UNIQUE (ticket_id, station_id, remnant_id)
);
CREATE INDEX IF NOT EXISTS region_remnants_roll ON region_remnants (roll_id, ticket_id);
'''


@dataclass(frozen=True)
class RegionHold:
    hold_id: str
    ticket_id: str
    roll_id: str
    rect: Rect

    @classmethod
    def from_row(cls, row):
        return cls(row['hold_id'], row['ticket_id'], row['roll_id'],
                   Rect(row['x'], row['y'], row['width'], row['length']))


@dataclass(frozen=True)
class RegionUse:
    cut_id: str
    ticket_id: str
    roll_id: str
    rect: Rect

    @classmethod
    def from_row(cls, row):
        return cls(row['cut_id'], row['ticket_id'], row['roll_id'],
                   Rect(row['x'], row['y'], row['width'], row['length']))

    def to_payload(self):
        return {'cut_id': self.cut_id, 'ticket_id': self.ticket_id,
                'roll_id': self.roll_id, 'rect': self.rect.to_payload()}


def _region_rows(db, roll_id):
    holds = db.execute('SELECT * FROM region_holds WHERE roll_id = ? ORDER BY ticket_id', (roll_id,))
    uses = db.execute('SELECT * FROM region_use WHERE roll_id = ? ORDER BY cut_id', (roll_id,))
    return tuple(RegionHold.from_row(row) for row in holds), \
        tuple(RegionUse.from_row(row) for row in uses)


def region_conflicts(db, roll: RollSpec, rect: Rect):
    """Return every active material region that overlaps ``rect``.

    Old full-width tickets keep occupying the whole band; new split tickets
    occupy only their rectangles. The two ledgers must never double-count the
    same physical area, so both directions are checked here.
    """
    allocations = load_roll_allocations(db, roll.roll_id)
    blocked = [as_band_rect(entry.span, roll.width)
               for entry in (*allocations.holds, *allocations.spent)]
    region_holds, region_uses = _region_rows(db, roll.roll_id)
    blocked.extend(entry.rect for entry in (*region_holds, *region_uses))
    return tuple(entry for entry in blocked if overlaps_rect(rect, entry))


def load_region_hold(db, ticket_id):
    row = db.execute('SELECT * FROM region_holds WHERE ticket_id = ?', (ticket_id,)).fetchone()
    return None if row is None else RegionHold.from_row(row)


def require_region_hold(db, ticket_id):
    hold = load_region_hold(db, ticket_id)
    if hold is None:
        raise conflict('The split ticket region hold is not active')
    return hold


def place_region_hold(db, ticket_id, roll_id, rect):
    if not db.in_transaction:
        raise RuntimeError('Placing a region hold requires an issuance transaction')
    roll = load_roll(db, roll_id)
    if roll is None:
        raise conflict('Split issuance requires a registered roll')
    if region_conflicts(db, roll, rect):
        raise conflict('The proposed region overlaps an active hold or actual use')
    hold = RegionHold(ticket_id, ticket_id, roll_id, rect)
    db.execute('''INSERT INTO region_holds
                  (hold_id, ticket_id, roll_id, x, y, width, length)
                  VALUES (?, ?, ?, ?, ?, ?, ?)''',
               (hold.hold_id, hold.ticket_id, roll_id, rect.x, rect.y, rect.width, rect.length))
    return hold


def load_region_uses(db, ticket_id):
    rows = db.execute('SELECT * FROM region_use WHERE ticket_id = ? ORDER BY cut_id',
                      (ticket_id,))
    return tuple(RegionUse.from_row(row) for row in rows)


def post_region_use(db, ticket_id, roll_id, rect, cut_id):
    if not db.in_transaction:
        raise RuntimeError('Posting region use requires a settlement transaction')
    hold = require_region_hold(db, ticket_id)
    if hold.roll_id != roll_id:
        raise conflict('The region use belongs to a different roll')
    if not contains_rect(hold.rect, rect):
        raise conflict('The actual cut lies outside the frozen split region')
    if any(overlaps_rect(rect, use.rect) for use in load_region_uses(db, ticket_id)):
        raise conflict('The same region cannot be counted twice')
    db.execute('''INSERT INTO region_use (cut_id, ticket_id, roll_id, x, y, width, length)
                  VALUES (?, ?, ?, ?, ?, ?, ?)''',
               (cut_id, ticket_id, roll_id, rect.x, rect.y, rect.width, rect.length))


def release_region_hold(db, ticket_id):
    db.execute('DELETE FROM region_holds WHERE ticket_id = ?', (ticket_id,))


def record_remnants(db, ticket_id, roll_id, station_id, rects):
    existing = db.execute(
        'SELECT count(*) FROM region_remnants WHERE ticket_id = ? AND station_id = ?',
        (ticket_id, station_id)).fetchone()[0]
    if existing:
        return
    for index, rect in enumerate(rects):
        remnant_id = f'{ticket_id}.{station_id}.R{index}'
        db.execute('''INSERT INTO region_remnants
                      (remnant_id, ticket_id, station_id, roll_id, payload)
                      VALUES (?, ?, ?, ?, ?)''',
                   (remnant_id, ticket_id, station_id, roll_id,
                    canonical_json(rect.to_payload())))


def list_remnants(db, roll_id):
    rows = db.execute('SELECT payload FROM region_remnants WHERE roll_id = ? ORDER BY remnant_id',
                      (roll_id,))
    return tuple(Rect.read(json.loads(row['payload']), 'remnant') for row in rows)


def list_split_ticket_ids(db):
    rows = db.execute('SELECT ticket_id FROM region_holds UNION SELECT ticket_id FROM region_use '
                      'UNION SELECT ticket_id FROM region_remnants ORDER BY ticket_id')
    return tuple(row[0] for row in rows)
