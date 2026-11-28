from dataclasses import dataclass

from workshop_values import grid, invalid, text


@dataclass(frozen=True)
class SizeSpec:
    label: str
    width: int
    length: int
    grain: str


def validate_grain(grain):
    if grain not in ('along', 'across'):
        raise invalid('grain must be along or across')
    return grain


def validate_size(label, width, length, grain):
    return SizeSpec(text(label, 'size'), grid(width, 'width', 1),
                    grid(length, 'length', 1), validate_grain(grain))


def oriented_extent(size):
    if size.grain == 'across':
        return size.length, size.width
    return size.width, size.length
