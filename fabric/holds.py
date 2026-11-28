from dataclasses import dataclass

from fabric.geometry import Rect, as_band_rect, overlaps_rect
from fabric.intervals import Span, contains_span, overlaps
from fabric.register import RollSpec, load_roll
from fabric.remainders import unspent_spans, usable_spans
from workshop_values import conflict, missing


LEDGER_SCHEMA = '''
CREATE TABLE IF NOT EXISTS holds (
    hold_id TEXT PRIMARY KEY NOT NULL,
    ticket_id TEXT UNIQUE NOT NULL,
    roll_id TEXT NOT NULL REFERENCES rolls(roll_id),
    start INTEGER NOT NULL,
    stop INTEGER NOT NULL CHECK (start >= 0 AND stop > start)
);
CREATE INDEX IF NOT EXISTS holds_roll ON holds (roll_id, start, stop);
CREATE TABLE IF NOT EXISTS actual_use (
    ticket_id TEXT PRIMARY KEY NOT NULL,
    cut_id TEXT UNIQUE NOT NULL,
    roll_id TEXT NOT NULL REFERENCES rolls(roll_id),
    start INTEGER NOT NULL,
    stop INTEGER NOT NULL CHECK (start >= 0 AND stop > start)
);
CREATE INDEX IF NOT EXISTS actual_use_roll ON actual_use (roll_id, start, stop);
'''


@dataclass(frozen=True)
class Hold:
    hold_id: str
    ticket_id: str
    roll_id: str
    span: Span

    @classmethod
    def from_row(cls, row):
        return cls(row['hold_id'], row['ticket_id'], row['roll_id'],
                   Span(row['start'], row['stop']))


@dataclass(frozen=True)
class ActualUse:
    ticket_id: str
    cut_id: str
    roll_id: str
    span: Span

    @classmethod
    def from_row(cls, row):
        return cls(row['ticket_id'], row['cut_id'], row['roll_id'],
                   Span(row['start'], row['stop']))

    def to_payload(self):
        return {
            'ticket_id': self.ticket_id, 'cut_id': self.cut_id,
            'roll_id': self.roll_id, 'span': self.span.to_payload(),
        }


@dataclass(frozen=True)
class RollAllocations:
    roll: RollSpec
    holds: tuple[Hold, ...]
    spent: tuple[ActualUse, ...]

    @property
    def available(self):
        return usable_spans(self.roll.length, self.roll.flaws,
                            (hold.span for hold in self.holds),
                            (use.span for use in self.spent))


@dataclass(frozen=True)
class MaterialPosting:
    actual: ActualUse
    released: tuple[Span, ...]


def load_hold(db, hold_id):
    row = db.execute('SELECT * FROM holds WHERE hold_id = ?', (hold_id,)).fetchone()
    return None if row is None else Hold.from_row(row)


def load_roll_allocations(db, roll_id):
    roll = load_roll(db, roll_id)
    if roll is None:
        raise missing('Unknown roll')
    holds = db.execute('SELECT * FROM holds WHERE roll_id = ? ORDER BY start, stop, ticket_id',
                       (roll_id,))
    spent = db.execute('SELECT * FROM actual_use WHERE roll_id = ? ORDER BY start, stop, ticket_id',
                       (roll_id,))
    return RollAllocations(roll, tuple(map(Hold.from_row, holds)),
                           tuple(map(ActualUse.from_row, spent)))


def place_hold(db, ticket_id, roll_id, span):
    if not db.in_transaction:
        raise RuntimeError('Placing a hold requires an issuance transaction')
    allocations = load_roll_allocations(db, roll_id)
    if any(overlaps(span, entry.span) for entry in (*allocations.holds, *allocations.spent)):
        raise conflict('The proposed span overlaps a hold or actual use')
    band = as_band_rect(span, allocations.roll.width)
    if any(overlaps_rect(band, rect) for rect in _active_region_rects(db, roll_id)):
        raise conflict('The full-width band overlaps an active split region')
    hold = Hold(ticket_id, ticket_id, roll_id, span)
    db.execute('INSERT INTO holds (hold_id, ticket_id, roll_id, start, stop) VALUES (?, ?, ?, ?, ?)',
               (hold.hold_id, hold.ticket_id, roll_id, span.start, span.stop))
    return hold


def _active_region_rects(db, roll_id):
    # The split ledger is created alongside the legacy ledger in every desk DB.
    rows = db.execute('''SELECT x, y, width, length FROM region_holds WHERE roll_id = ?
                         UNION ALL
                         SELECT x, y, width, length FROM region_use WHERE roll_id = ?''',
                      (roll_id, roll_id))
    return tuple(Rect(row['x'], row['y'], row['width'], row['length']) for row in rows)


def post_actual_use(db, hold_id, ticket_id, roll_id, cut_id, span):
    if not db.in_transaction:
        raise RuntimeError('Posting actual use requires a settlement transaction')
    hold = load_hold(db, hold_id)
    if hold is None or (hold.ticket_id, hold.roll_id) != (ticket_id, roll_id):
        raise conflict('The original hold is not active for this ticket and roll')
    if not contains_span(hold.span, span):
        raise conflict('Actual use is outside the original hold')
    released = unspent_spans(hold.span, span)
    db.execute('INSERT INTO actual_use (ticket_id, cut_id, roll_id, start, stop) VALUES (?, ?, ?, ?, ?)',
               (ticket_id, cut_id, roll_id, span.start, span.stop))
    db.execute('DELETE FROM holds WHERE hold_id = ?', (hold_id,))
    return MaterialPosting(ActualUse(ticket_id, cut_id, roll_id, span), released)
