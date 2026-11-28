from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from accept.history import list_shift_handovers
from cut.receipts import find_by_operation
from fabric.holds import load_roll_allocations
from workshop_db import connect


ROOT = Path(__file__).resolve().parents[1]


class Workshop:
    def __init__(self):
        self.processes = {}
        self.ports = {}

    def __enter__(self):
        self.resources = ExitStack()
        self.root = Path(self.resources.enter_context(TemporaryDirectory(prefix='cut-workshop-')))
        self.resources.callback(self.close)
        try:
            self.start('station')
            self.start('desk')
        except BaseException:
            self.resources.close()
            raise
        return self

    def __exit__(self, *exc):
        return self.resources.__exit__(*exc)

    def db_path(self, side):
        return self.root / f'{side}.sqlite'

    def start(self, side, *, shift='Saturday-AM', station_id=None, db_side=None, station_module=None):
        if side in self.processes:
            raise RuntimeError(f'{side} is already running')
        if side == 'desk':
            module = 'issue.desk'
        else:
            module = station_module or 'cut.station'
        storage = db_side or side
        argv = [sys.executable, '-B', '-m', module, '--db', str(self.db_path(storage)), '--port', '0']
        if side == 'desk':
            argv.extend(['--station-db', str(self.db_path('station')), '--shift', shift])
        elif station_id is not None:
            argv.extend(['--station-id', station_id])
        output = self.root / f'{side}.out'
        with output.open('wb') as log:
            process = subprocess.Popen(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        self.processes[side] = process
        deadline = monotonic() + 10
        while monotonic() < deadline and process.poll() is None:
            first_line, sep, _ = output.read_bytes().partition(b'\n')
            if sep:
                try:
                    self.ports[side] = json.loads(first_line)['port']
                except (ValueError, KeyError):
                    break
                return
            sleep(0.01)
        self.stop(side)
        raise RuntimeError(f'{side} did not start: {output.read_text(errors="replace")}')

    def stop(self, side):
        process = self.processes.pop(side, None)
        self.ports.pop(side, None)
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def restart(self, side, **kwargs):
        self.stop(side)
        self.start(side, **kwargs)

    def restart_desk_against(self, db_side):
        """Restart the desk so its attached station archive is ``db_side``."""
        self.stop('desk')
        module = 'issue.desk'
        argv = [sys.executable, '-B', '-m', module, '--db', str(self.db_path('desk')),
                '--station-db', str(self.db_path(db_side)), '--shift', 'Saturday-AM',
                '--port', '0']
        output = self.root / 'desk.out'
        with output.open('wb') as log:
            process = subprocess.Popen(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        self.processes['desk'] = process
        deadline = monotonic() + 10
        while monotonic() < deadline and process.poll() is None:
            first_line, sep, _ = output.read_bytes().partition(b'\n')
            if sep:
                self.ports['desk'] = json.loads(first_line)['port']
                return
            sleep(0.01)
        self.stop('desk')
        raise RuntimeError(f'desk did not start: {output.read_text(errors="replace")}')

    def close(self):
        for side in tuple(self.processes):
            self.stop(side)

    def request(self, side, method, path, payload=None):
        with closing(HTTPConnection('127.0.0.1', self.ports[side], timeout=8)) as conn:
            if payload is None:
                conn.request(method, path)
            else:
                conn.request(method, path, json.dumps(payload).encode('utf-8'),
                             {'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                return response.status, json.load(response)

    def drop_after_cut_commits(self, request):
        with closing(HTTPConnection('127.0.0.1', self.ports['station'], timeout=8)) as conn:
            conn.request('POST', '/cuts', json.dumps(request), {'Content-Type': 'application/json'})
            with closing(connect(self.db_path('station'))) as db:
                deadline = monotonic() + 8
                while monotonic() < deadline:
                    stored = find_by_operation(db, request['operation_id'])
                    if stored is not None:
                        return stored.receipt.to_payload()
                    sleep(0.01)
        raise AssertionError('No committed cut was visible before dropping the response')

    def rows(self, side, sql, args=()):
        with closing(connect(self.db_path(side))) as db:
            return [tuple(row) for row in db.execute(sql, args)]

    def allocations(self, roll_id='R1'):
        with closing(connect(self.db_path('desk'))) as db:
            return load_roll_allocations(db, roll_id)

    def history(self, shift):
        with closing(connect(self.db_path('desk'))) as db:
            return [item.to_payload() for item in list_shift_handovers(db, shift)]

    @contextmanager
    def failure_trigger(self, sql):
        self.rows('desk', sql)
        try:
            yield
        finally:
            self.rows('desk', 'DROP TRIGGER reject_checkpoint')


def scenario(case_id, source, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': source, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, sort_keys=True), flush=True)


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        self.workshop = self.enterContext(Workshop())
        self.roll()
        self.pattern()

    def post(self, side, path, payload, status=200):
        actual, data = self.workshop.request(side, 'POST', path, payload)
        self.assertEqual(actual, status, data)
        return data

    def get(self, path, status=200):
        actual, data = self.workshop.request('desk', 'GET', path)
        self.assertEqual(actual, status, data)
        return data

    def roll(self, roll_id='R1', status=200, **updates):
        body = {'roll_id': roll_id, 'width': 4, 'length': 16, 'grain': 'along',
                'stripe_period': 2, 'flaws': []}
        body.update(updates)
        return self.post('desk', '/rolls', body, status)

    def pattern(self, pattern_id='P1', status=200, **updates):
        body = {'pattern_id': pattern_id, 'piece': 'front', 'size': 'M', 'width': 1,
                'length': 2, 'grain': 'along', 'stripe_offset': 0}
        body.update(updates)
        return self.post('desk', '/patterns', body, status)

    def ticket(self, ticket_id='T1', *, y=0, roll_id='R1', pattern_id='P1', status=200, **updates):
        placement = {'x': 0, 'y': y, 'width': 1, 'length': 2, 'grain': 'along'}
        placement.update(updates)
        body = {'ticket_id': ticket_id, 'roll_id': roll_id, 'pattern_id': pattern_id,
                'placement': placement}
        return self.post('desk', '/cut-tickets', body, status)

    def intake(self, ticket, status=200):
        return self.post('station', '/intake/cut-tickets', ticket, status)

    def cut_request(self, ticket, operation_id='C1', **updates):
        return {'ticket_id': ticket['ticket_id'], 'operation_id': operation_id,
                'placement': {**ticket['placement'], **updates}}

    def cut(self, ticket, operation_id='C1'):
        self.intake(ticket)
        return self.post('station', '/cuts', self.cut_request(ticket, operation_id))

    def spoil(self, receipt, operation_id='S1', status=200, reason='frayed edge'):
        return self.post('station', '/spoilages', {'operation_id': operation_id,
                         'cut_id': receipt['cut_id'], 'reason': reason}, status)

    def settlement(self, ticket, receipt, disposition='good', spoilage=None, status=200):
        body = {'ticket_id': ticket['ticket_id'], 'cut_receipt': receipt, 'disposition': disposition}
        if spoilage is not None:
            body['spoilage_receipt'] = spoilage
        return self.post('desk', '/settlements', body, status)

    def cut_count(self):
        return self.workshop.rows('station', 'SELECT count(*) FROM receipts')[0][0]

    def returned(self, receipt):
        query = 'SELECT returned FROM receipts WHERE cut_id = ?'
        return self.workshop.rows('station', query, (receipt['cut_id'],))[0][0]
