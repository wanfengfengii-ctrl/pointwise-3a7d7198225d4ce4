from dataclasses import dataclass

from workshop_values import fields, grid, invalid


@dataclass(frozen=True)
class Rect:
    """Axis-aligned rectangle in original roll coordinates.

    x runs across the fabric width, y runs from the roll head. The covered
    grid cells are the half-open product [x, x+width) x [y, y+length).
    """

    x: int
    y: int
    width: int
    length: int

    def __post_init__(self):
        for name, value in (('x', self.x), ('y', self.y)):
            if type(value) is not int:
                raise ValueError(f'{name} must be an integer')
        for name, value in (('width', self.width), ('length', self.length)):
            if type(value) is not int or value < 1:
                raise ValueError(f'{name} must be a positive integer')

    @classmethod
    def read(cls, data, name='rect'):
        if not isinstance(data, dict):
            raise invalid(f'{name} must be an object')
        fields(data, ('x', 'y', 'width', 'length'))
        return cls(grid(data['x'], f'{name}.x'), grid(data['y'], f'{name}.y'),
                   grid(data['width'], f'{name}.width', 1),
                   grid(data['length'], f'{name}.length', 1))

    @property
    def x_stop(self):
        return self.x + self.width

    @property
    def y_stop(self):
        return self.y + self.length

    @property
    def area(self):
        return self.width * self.length

    def to_payload(self):
        return {'x': self.x, 'y': self.y, 'width': self.width, 'length': self.length}


def overlaps_rect(left, right):
    return (left.x < right.x_stop and right.x < left.x_stop
            and left.y < right.y_stop and right.y < left.y_stop)


def contains_rect(outer, inner):
    return (outer.x <= inner.x and inner.x_stop <= outer.x_stop
            and outer.y <= inner.y and inner.y_stop <= outer.y_stop)


def rects_equal(left, right):
    return left == right


def subtract_rect(whole, cut):
    """Partition ``whole`` minus ``cut`` into disjoint nonempty rectangles."""
    if not contains_rect(whole, cut):
        raise ValueError('Only a contained rectangle can be subtracted')
    pieces = []
    if whole.x < cut.x:
        pieces.append(Rect(whole.x, whole.y, cut.x - whole.x, whole.length))
    if cut.x_stop < whole.x_stop:
        pieces.append(Rect(cut.x_stop, whole.y, whole.x_stop - cut.x_stop, whole.length))
    if whole.y < cut.y:
        pieces.append(Rect(cut.x, whole.y, cut.width, cut.y - whole.y))
    if cut.y_stop < whole.y_stop:
        pieces.append(Rect(cut.x, cut.y_stop, cut.width, whole.y_stop - cut.y_stop))
    return tuple(pieces)


def all_disjoint(rects):
    ordered = tuple(rects)
    for index, left in enumerate(ordered):
        for right in ordered[index + 1:]:
            if overlaps_rect(left, right):
                return False
    return True


def total_area(rects):
    return sum(rect.area for rect in rects)


def as_band_rect(span, roll_width):
    """The full-width material occupied by a legacy one-dimensional hold."""
    return Rect(0, span.start, roll_width, span.stop - span.start)
