from dataclasses import dataclass

from fabric.intervals import Span
from fabric.marks import intersects_flaws
from fabric.register import RollSpec, load_roll
from pattern.catalog import FrozenPattern, load_pattern
from pattern.placement import Placement, fit_placement
from pattern.stripe import require_stripe_match
from workshop_values import conflict


@dataclass(frozen=True)
class QualifiedPlacement:
    roll: RollSpec
    pattern: FrozenPattern
    placement: Placement
    phase: int
    span: Span


def qualify_ticket(db, roll_id, pattern_id, placement):
    roll = load_roll(db, roll_id)
    pattern = load_pattern(db, pattern_id)
    if roll is None or pattern is None:
        raise conflict('Issuance requires a registered roll and frozen pattern')
    span = fit_placement(placement, pattern.size, roll.width, roll.length, roll.grain)
    phase = require_stripe_match(placement.y, roll.stripe_period, pattern.stripe_offset)
    if intersects_flaws(span, roll.flaws):
        raise conflict('The placement crosses a registered flaw')
    return QualifiedPlacement(roll, pattern, placement, phase, span)
