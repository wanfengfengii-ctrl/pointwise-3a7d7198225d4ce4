from dataclasses import dataclass

from fabric.geometry import Rect
from fabric.marks import intersects_flaws
from fabric.register import load_roll
from pattern.catalog import load_pattern
from pattern.stripe import require_stripe_match
from workshop_values import conflict


@dataclass(frozen=True)
class QualifiedRegion:
    roll_id: str
    pattern_id: str
    region: Rect
    grain: str
    phase: int


def qualify_split_region(db, roll_id, pattern_id, region, grain):
    roll = load_roll(db, roll_id)
    pattern = load_pattern(db, pattern_id)
    if roll is None or pattern is None:
        raise conflict('Split issuance requires a registered roll and frozen pattern')
    if grain != pattern.size.grain or grain != roll.grain:
        raise conflict('The region grain must match the pattern and roll')
    if (region.x < 0 or region.y < 0
            or region.x_stop > roll.width or region.y_stop > roll.length):
        raise conflict('The split region is outside the roll')
    # The region must be large enough to contain one oriented pattern.
    oriented_width, oriented_length = _oriented_extent(pattern.size)
    if region.width < oriented_width or region.length < oriented_length:
        raise conflict('The split region cannot contain the frozen pattern')
    if intersects_flaws(_band(region), roll.flaws):
        raise conflict('The split region crosses a registered flaw')
    phase = require_stripe_match(region.y, roll.stripe_period, pattern.stripe_offset)
    return QualifiedRegion(roll_id, pattern_id, region, grain, phase)


def _band(region):
    from fabric.intervals import Span
    return Span(region.y, region.y_stop)


def _oriented_extent(size):
    if size.grain == 'across':
        return size.length, size.width
    return size.width, size.length
