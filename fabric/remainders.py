from fabric.intervals import Span, subtract_spans


def unspent_spans(held, actual):
    return subtract_spans(held, (actual,))


def usable_spans(roll_length, flaws, held, spent):
    blocked = (*flaws, *held, *spent)
    return subtract_spans(Span(0, roll_length), blocked)
