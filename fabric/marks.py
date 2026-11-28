from fabric.intervals import Span, contains_span, overlaps
from workshop_values import invalid


def normalize_flaws(raw_flaws, roll_length):
    if not isinstance(raw_flaws, list):
        raise invalid('flaws must be an array of spans')
    bounds = Span(0, roll_length)
    marks = []
    for index, value in enumerate(raw_flaws):
        mark = Span.read(value, f'flaws[{index}]')
        if not contains_span(bounds, mark):
            raise invalid('A flaw lies outside the roll')
        marks.append(mark)
    return tuple(sorted(set(marks)))


def intersects_flaws(projected, flaws):
    return any(overlaps(projected, flaw) for flaw in flaws)
