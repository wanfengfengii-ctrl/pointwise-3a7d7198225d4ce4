import json
import re


MAX_GRID = (1 << 63) - 1
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}')


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid(message):
    return Problem(422, 'invalid_input', message)


def conflict(message):
    return Problem(409, 'conflict', message)


def missing(message):
    return Problem(404, 'not_found', message)


def fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise invalid('Expected a JSON object')
    absent = set(required) - value.keys()
    extra = value.keys() - (set(required) | set(optional))
    if absent:
        raise invalid('Missing fields: ' + ', '.join(sorted(absent)))
    if extra:
        raise invalid('Unknown fields: ' + ', '.join(sorted(extra)))


def identifier(value, name):
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise invalid(f'{name} is not a valid identifier')
    return value


def text(value, name, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise invalid(f'{name} must be nonempty text of at most {limit} characters')
    try:
        value.encode('utf-8')
    except UnicodeError as exc:
        raise invalid(f'{name} must be valid Unicode text') from exc
    return value


def grid(value, name, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_GRID:
        raise invalid(f'{name} must be an integer grid value between {minimum} and {MAX_GRID}')
    return value


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
