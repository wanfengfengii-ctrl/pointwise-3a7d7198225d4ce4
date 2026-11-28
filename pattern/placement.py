from dataclasses import dataclass

from fabric.intervals import Span
from pattern.sizing import oriented_extent, validate_grain
from workshop_values import MAX_GRID, conflict, fields, grid


@dataclass(frozen=True)
class Placement:
    x: int
    y: int
    width: int
    length: int
    grain: str

    @classmethod
    def read(cls, data):
        fields(data, ('x', 'y', 'width', 'length', 'grain'))
        return cls(grid(data['x'], 'x', -MAX_GRID), grid(data['y'], 'y', -MAX_GRID),
                   grid(data['width'], 'width', 1), grid(data['length'], 'length', 1),
                   validate_grain(data['grain']))

    @property
    def span(self):
        return Span(self.y, self.y + self.length)

    @property
    def extent(self):
        return self.width, self.length

    def to_payload(self):
        return {
            'x': self.x, 'y': self.y, 'width': self.width,
            'length': self.length, 'grain': self.grain,
        }


def fit_placement(placement, size, roll_width, roll_length, roll_grain):
    if placement.grain != size.grain or placement.grain != roll_grain:
        raise conflict('The placement grain must match the pattern and roll')
    if placement.extent != oriented_extent(size):
        raise conflict('The placement dimensions differ from the oriented pattern')
    if (placement.x < 0 or placement.y < 0
            or placement.x + placement.width > roll_width
            or placement.y + placement.length > roll_length):
        raise conflict('The placement is outside the roll')
    return placement.span
