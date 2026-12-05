import json
import sqlite3
import unittest
from dataclasses import dataclass
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from mural.__main__ import create_server, initialize_sample_database, open_piece_database


ALPHA = 'alpha'
BETA = 'beta'
PIECE = 'elm-panel'


@dataclass(frozen=True)
class ApplicationMessage:
    bench: str
    path: str
    payload: bytes


class DualBench:
    def __init__(self):
        self.temp = None
        self.servers = {}
        self.messages = {}
        self.withheld = {}

    def __enter__(self):
        self.temp = TemporaryDirectory(prefix='mural-test-')
        base = Path(self.temp.name)
        self.paths = {bench: base / f'{bench}.sqlite3' for bench in (ALPHA, BETA)}
        try:
            self.initial = self.resample()
            self.start(ALPHA)
            self.start(BETA)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            for bench in tuple(self.servers):
                self.stop(bench)
        finally:
            self.temp.cleanup()

    def start(self, bench):
        if bench in self.servers:
            raise RuntimeError(f'{bench} is already serving')
        server = create_server(self.paths[bench], bench)
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        try:
            thread.start()
        except BaseException:
            server.server_close()
            raise
        self.servers[bench] = server, thread

    def stop(self, bench):
        server, thread = self.servers.pop(bench)
        server.shutdown()
        thread.join()
        server.server_close()

    def reopen(self, bench):
        self.stop(bench)
        self.start(bench)

    def resample(self):
        return initialize_sample_database(self.paths[ALPHA])

    def open_piece(self, piece_id, revision_id=None):
        return open_piece_database(self.paths[ALPHA], piece_id, revision_id or self.initial['design_revision'])

    def request(self, bench, method, path, payload=None):
        server, _ = self.servers[bench]
        connection = HTTPConnection(*server.server_address, timeout=5)
        try:
            headers = {'Content-Type': 'application/json'} if payload is not None else {}
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def get(self, bench, path):
        return self.request(bench, 'GET', path)

    def post(self, bench, path, body):
        return self.request(bench, 'POST', path, json.dumps(body).encode('utf-8'))

    def queue(self, label, bench, path, body):
        if label in self.messages:
            raise ValueError(f'Message already queued: {label}')
        self.messages[label] = ApplicationMessage(bench, path, json.dumps(body).encode('utf-8'))

    def deliver(self, label, *, withhold=False):
        message = self.messages[label]
        result = self.request(message.bench, 'POST', message.path, message.payload)
        if withhold:
            self.withheld[label] = result
            return None
        return result

    def rows(self, bench, query, parameters=()):
        uri = self.paths[bench].as_uri() + '?mode=ro'
        conn = sqlite3.connect(uri, uri=True)
        try:
            return conn.execute(query, parameters).fetchall()
        finally:
            conn.close()


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError(f'{case_id} business observations disagree with the oracle')
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, sort_keys=True), flush=True)


def cell(x, y, color=None, mark_id=None):
    return {'x': x, 'y': y, 'color': color, 'mark_id': mark_id}


class FlowCase(unittest.TestCase):
    def setUp(self):
        self.benches = self.enterContext(DualBench())
        self.sequence = 0

    def request_id(self):
        self.sequence += 1
        return f'req-{self.sequence}'

    def get(self, bench, path, expected=200):
        status, body = self.benches.get(bench, path)
        self.assertEqual(status, expected, body)
        return body

    def post(self, bench, path, body, expected=201):
        status, reply = self.benches.post(bench, path, body)
        self.assertEqual(status, expected, reply)
        return reply

    def piece(self, bench=ALPHA, piece_id=PIECE):
        return self.get(bench, f'/pieces/{piece_id}')

    def stroke_body(self, bench=ALPHA, piece_id=PIECE, *, x=0, y=0, layer='base', color='blue'):
        body = {
            'piece_id': piece_id, 'version': self.piece(bench, piece_id)['version'],
            'request_id': self.request_id(), 'x': x, 'y': y, 'layer': layer,
            'action': 'clear' if color is None else 'paint',
        }
        if color is not None:
            body['color'] = color
        return body

    def stroke(self, bench=ALPHA, piece_id=PIECE, **options):
        return self.post(bench, f'/benches/{bench}/strokes', self.stroke_body(bench, piece_id, **options))

    def proof(self, bench=ALPHA, piece_id=PIECE, *, comparison_id=None):
        body = {'version': self.piece(bench, piece_id)['version']}
        if comparison_id is not None:
            body['comparison_id'] = comparison_id
        return self.post(bench, f'/pieces/{piece_id}/proofs', body)

    def dispatch_body(self, proof):
        return {
            'request_id': self.request_id(), 'piece_id': proof['piece_id'],
            'proof_id': proof['proof_id'], 'destination_bench': BETA,
        }

    def dispatch(self, proof=None):
        return self.post(ALPHA, '/dispatches', self.dispatch_body(self.proof() if proof is None else proof))

    def install_body(self, release, slot='wall-left'):
        return {'request_id': self.request_id(), 'slot': slot, 'dispatch': release['dispatch']}

    def install(self, release, slot='wall-left'):
        return self.post(BETA, f'/benches/{BETA}/installations', self.install_body(release, slot))

    def install_lookup(self, release, bench=BETA, expected=200):
        return self.get(bench, f'/benches/{bench}/installations/{release["dispatch_id"]}', expected)


def demo():
    with DualBench() as benches:
        def post(bench, path, body):
            status, response = benches.post(bench, path, body)
            if status != 201:
                raise RuntimeError((bench, path, status, response))
            return response

        def paint(bench, version, request_id, x, layer, color):
            return post(bench, f'/benches/{bench}/strokes', {
                'piece_id': PIECE, 'version': version, 'request_id': request_id, 'x': x, 'y': 0,
                'layer': layer, 'action': 'paint', 'color': color,
            })

        bottom = paint(ALPHA, benches.initial['version'], 'd-blue', 0, 'base', 'blue')
        top = paint(ALPHA, bottom['version'], 'd-yellow', 0, 'finish', 'yellow')
        path = f'/pieces/{PIECE}/proofs'
        confirmed = post(ALPHA, path, {'version': top['version']})
        released = post(ALPHA, '/dispatches', {
            'request_id': 'd-move', 'piece_id': PIECE, 'proof_id': confirmed['proof_id'], 'destination_bench': BETA,
        })
        benches.queue('installation', BETA, '/benches/beta/installations', {
            'request_id': 'd-install', 'slot': 'wall-left', 'dispatch': released['dispatch'],
        })
        benches.deliver('installation', withhold=True)
        status, current = benches.get(BETA, f'/pieces/{PIECE}')
        if status != 200:
            raise RuntimeError(current)
        received = post(BETA, path, {'version': current['version'], 'comparison_id': confirmed['proof_id']})
        added = paint(BETA, current['version'], 'd-repair', 1, 'base', 'blue')
        benches.reopen(BETA)
        replay_status, replay = benches.deliver('installation')
        compared = post(BETA, path, {'version': added['version'], 'comparison_id': received['proof_id']})
        original = benches.get(BETA, f'/proofs/{confirmed["proof_id"]}')
        expected_cells = [cell(0, 0, 'yellow', top['mark_id']), cell(1, 0), cell(0, 1), cell(1, 1)]
        expected_change = {'x': 1, 'y': 0, 'before': {'color': None, 'mark_id': None},
                           'after': {'color': 'blue', 'mark_id': added['mark_id']}}
        if (replay_status, replay) != benches.withheld['installation'] or replay['initial_version'] != current['version']:
            raise AssertionError('Installation retry did not return the first receipt')
        if original != (200, confirmed) or received['changes'] or compared['changes'] != [expected_change]:
            raise AssertionError('Proof retrieval or contrast changed business results')
        scenario('T3', {'piece': PIECE, 'bottom': bottom['mark_id'], 'top': top['mark_id']},
                 expected_cells, confirmed['cells'], expected_cells, received['cells'],
                 ['mural/proof/composite.py', 'mural/dispatch/packages.py', 'mural/receiving/mounts.py'],
                 'On the hand-worked 2 by 2 grid yellow wins at (0,0) and the other three cells are empty.')
        print(json.dumps({'dispatch': released['dispatch_id'], 'installation': replay,
                          'confirmed': confirmed, 'received': received, 'exhibition': compared}, sort_keys=True))


if __name__ == '__main__':
    demo()
