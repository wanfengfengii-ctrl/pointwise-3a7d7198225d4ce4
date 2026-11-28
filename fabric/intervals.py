from dataclasses import dataclass

from workshop_values import MAX_GRID, grid, invalid


@dataclass(frozen=True, order=True)
class Span:
    start: int
    stop: int

    def __post_init__(self):
        if type(self.start) is not int or type(self.stop) is not int:
            raise ValueError('Span endpoints must be integers')
        if not 0 <= self.start < self.stop <= MAX_GRID:
            raise ValueError('Expected a nonempty half-open span')

    @classmethod
    def read(cls, value, name='span'):
        if not isinstance(value, list) or len(value) != 2:
            raise invalid(f'{name} must be a pair of endpoints')
        start = grid(value[0], f'{name} start')
        stop = grid(value[1], f'{name} stop')
        if start >= stop:
            raise invalid(f'{name} must be a nonempty half-open span')
        return cls(start, stop)

    def to_payload(self):
        return [self.start, self.stop]


def overlaps(left, right):
    return left.start < right.stop and right.start < left.stop


def contains_span(outer, inner):
    return outer.start <= inner.start and inner.stop <= outer.stop


def subtract_spans(whole, blocked):
    cursor = whole.start
    remaining = []
    for span in sorted(blocked):
        if span.stop <= cursor:
            continue
        if span.start >= whole.stop:
            break
        if cursor < span.start:
            remaining.append(Span(cursor, span.start))
        cursor = min(span.stop, whole.stop)
        if cursor == whole.stop:
            break
    if cursor < whole.stop:
        remaining.append(Span(cursor, whole.stop))
    return tuple(remaining)
