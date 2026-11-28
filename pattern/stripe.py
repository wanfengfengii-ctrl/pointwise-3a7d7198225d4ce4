from workshop_values import conflict, grid


def validate_requested_offset(value):
    return grid(value, 'stripe_offset')


def stripe_phase(y, period):
    return y % period


def require_stripe_match(y, period, requested):
    phase = stripe_phase(y, period)
    if requested >= period or phase != requested:
        raise conflict('The placement stripe phase does not match the frozen pattern')
    return phase
