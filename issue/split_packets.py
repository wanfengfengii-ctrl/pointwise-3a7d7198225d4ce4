from dataclasses import dataclass

from fabric.geometry import Rect
from pattern.catalog import FrozenPattern
from pattern.sizing import validate_grain
from workshop_values import canonical_json, fields, grid, identifier, invalid


@dataclass(frozen=True)
class FrozenSplitTicket:
    version: int
    ticket_id: str
    hold_id: str
    roll_id: str
    pattern: FrozenPattern
    region: Rect
    grain: str
    phase: int
    stripe_period: int
    roll_width: int
    roll_length: int

    def to_payload(self):
        return {
            'version': 2, 'kind': 'split',
            'ticket_id': self.ticket_id, 'hold_id': self.hold_id,
            'roll_id': self.roll_id, 'pattern': self.pattern.to_payload(),
            'region': self.region.to_payload(), 'grain': self.grain,
            'phase': self.phase, 'stripe_period': self.stripe_period,
            'roll_width': self.roll_width, 'roll_length': self.roll_length,
        }


def read_split_packet(data):
    if not isinstance(data, dict):
        raise invalid('The split packet must be an object')
    fields(data, ('version', 'kind', 'ticket_id', 'hold_id', 'roll_id',
                  'pattern', 'region', 'grain', 'phase', 'stripe_period',
                  'roll_width', 'roll_length'))
    if type(data['version']) is not int or data['version'] != 2 or data['kind'] != 'split':
        raise invalid('Unsupported split packet version')
    ticket_id = identifier(data['ticket_id'], 'ticket_id')
    hold_id = identifier(data['hold_id'], 'hold_id')
    roll_id = identifier(data['roll_id'], 'roll_id')
    pattern = FrozenPattern.read(data['pattern'])
    region = Rect.read(data['region'], 'region')
    grain = validate_grain(data['grain'])
    phase = grid(data['phase'], 'phase')
    stripe_period = grid(data['stripe_period'], 'stripe_period', 1)
    roll_width = grid(data['roll_width'], 'roll_width', 1)
    roll_length = grid(data['roll_length'], 'roll_length', 1)
    if hold_id != ticket_id or grain != pattern.size.grain:
        raise invalid('The split packet hold or grain is inconsistent')
    if phase != pattern.stripe_offset or phase >= stripe_period:
        raise invalid('The split packet phase is inconsistent with its pattern')
    if region.x < 0 or region.y < 0 or region.x_stop > roll_width or region.y_stop > roll_length:
        raise invalid('The split region is inconsistent with the frozen roll dimensions')
    return FrozenSplitTicket(2, ticket_id, hold_id, roll_id, pattern, region, grain,
                             phase, stripe_period, roll_width, roll_length)


def canonical_split_packet(ticket):
    return canonical_json(ticket.to_payload())
