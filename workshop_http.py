from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import sqlite3
from urllib.parse import unquote, urlsplit

from workshop_values import Problem, canonical_json, identifier, invalid


MAX_BODY = 256 * 1024


def _without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f'Invalid JSON constant {value}')


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Non-finite number')
    return number


def resource_id(path, collection):
    prefix = collection + '/'
    if not path.startswith(prefix):
        return None
    suffix = path[len(prefix):]
    if not suffix or '/' in suffix:
        return None
    return identifier(unquote(suffix), 'resource id')


class JsonHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def _read_body(self):
        if self.headers.get_content_type() != 'application/json':
            raise Problem(415, 'unsupported_media_type', 'Use application/json')
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or self.headers.get('Transfer-Encoding'):
            raise invalid('Provide a single Content-Length')
        try:
            length = int(lengths[0])
        except ValueError as exc:
            raise invalid('Invalid Content-Length') from exc
        if not 0 < length <= MAX_BODY:
            raise invalid('JSON body is empty or too large')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise invalid('Incomplete JSON body')
        try:
            return json.loads(raw.decode('utf-8'), object_pairs_hook=_without_duplicates,
                              parse_constant=_reject_constant, parse_float=_finite_float)
        except (ValueError, RecursionError) as exc:
            raise invalid('Malformed JSON body') from exc

    def _write_json(self, status, value):
        encoded = canonical_json(value).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _handle(self, method):
        try:
            try:
                path = urlsplit(self.path).path
            except ValueError as exc:
                raise invalid('Invalid request path') from exc
            body = self._read_body() if method == 'POST' else None
            result = self.dispatch(method, path, body)
        except Problem as exc:
            self._write_json(exc.status, {'error': exc.code, 'message': str(exc)})
        except sqlite3.Error as exc:
            self.log_error('Storage operation failed: %s', exc)
            self._write_json(500, {'error': 'storage_failure', 'message': 'Storage operation failed'})
        else:
            self._write_json(200, result)


def serve_local(handler, port):
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        print(canonical_json({'port': server.server_port}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
