from dataclasses import dataclass

from fabric.geometry import Rect
from workshop_values import fields, grid, invalid


@dataclass(frozen=True)
class Seam:
    """A cut line running fully across the rectangle being cut.

    A horizontal seam runs across the whole width at fixed coordinate ``at``
    and spans the x range [x0, x1); a vertical seam runs the whole length at
    fixed coordinate ``at`` and spans the y range [y0, y1). The two physical
    sides of the blade distinguish the remainder pieces from each other.
    """

    orientation: str
    at: int
    x0: int
    y0: int
    x1: int
    y1: int

    @classmethod
    def read(cls, data):
        if not isinstance(data, dict):
            raise invalid('seam must be an object')
        fields(data, ('orientation', 'at', 'x0', 'y0', 'x1', 'y1'))
        orientation = data['orientation']
        if orientation not in ('horizontal', 'vertical'):
            raise invalid('seam orientation must be horizontal or vertical')
        at = grid(data['at'], 'seam.at')
        x0 = grid(data['x0'], 'seam.x0')
        y0 = grid(data['y0'], 'seam.y0')
        x1 = grid(data['x1'], 'seam.x1')
        y1 = grid(data['y1'], 'seam.y1')
        if x1 <= x0 or y1 <= y0:
            raise invalid('a seam must span a nonempty range')
        if orientation == 'horizontal' and not y0 <= at <= y1:
            raise invalid('the seam coordinate is outside its length span')
        if orientation == 'vertical' and not x0 <= at <= x1:
            raise invalid('the seam coordinate is outside its width span')
        return cls(orientation, at, x0, y0, x1, y1)

    def to_payload(self):
        return {'orientation': self.orientation, 'at': self.at,
                'x0': self.x0, 'y0': self.y0, 'x1': self.x1, 'y1': self.y1}


def seams_for_cut(piece, cut):
    """Record every full straight blade boundary created by removing ``cut``.

    Only boundaries that run the full current width or length of the piece
    being cut separate physical remainder pieces. An interior corner does not
    split a side into two independently whole pieces.
    """
    seams = []
    if cut.width == piece.width:
        if cut.y > piece.y:
            seams.append(Seam('horizontal', cut.y, piece.x, piece.y, piece.x_stop, piece.y_stop))
        if cut.y_stop < piece.y_stop:
            seams.append(Seam('horizontal', cut.y_stop, piece.x, piece.y,
                              piece.x_stop, piece.y_stop))
    if cut.length == piece.length:
        if cut.x > piece.x:
            seams.append(Seam('vertical', cut.x, piece.x, piece.y, piece.x_stop, piece.y_stop))
        if cut.x_stop < piece.x_stop:
            seams.append(Seam('vertical', cut.x_stop, piece.x, piece.y,
                              piece.x_stop, piece.y_stop))
    return tuple(seams)


def seam_crosses_rect(seam, rect):
    """True when the blade line passes through the interior of ``rect``."""
    if seam.orientation == 'horizontal':
        return (rect.y < seam.at < rect.y_stop
                and seam.x0 < rect.x_stop and rect.x < seam.x1)
    return (rect.x < seam.at < rect.x_stop
            and seam.y0 < rect.y_stop and rect.y < seam.y1)


def any_seam_crosses(seams, rect):
    return any(seam_crosses_rect(seam, rect) for seam in seams)


def split_rect_by_seams(rect, seams):
    """Split a rectangle along the seams that cross its interior."""
    x_cuts = sorted({seam.at for seam in seams
                     if seam.orientation == 'vertical' and rect.x < seam.at < rect.x_stop})
    y_cuts = sorted({seam.at for seam in seams
                     if seam.orientation == 'horizontal' and rect.y < seam.at < rect.y_stop})
    x_bounds = (rect.x, *x_cuts, rect.x_stop)
    y_bounds = (rect.y, *y_cuts, rect.y_stop)
    cells = []
    for i in range(len(x_bounds) - 1):
        for j in range(len(y_bounds) - 1):
            cells.append(Rect(x_bounds[i], y_bounds[j],
                              x_bounds[i + 1] - x_bounds[i],
                              y_bounds[j + 1] - y_bounds[j]))
    return tuple(cells)
