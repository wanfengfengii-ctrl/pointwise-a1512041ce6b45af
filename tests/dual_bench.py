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
            self.wire_peers()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def wire_peers(self):
        """Point each in-process server's cue peer URL at the other live server."""
        for bench, other in ((ALPHA, BETA), (BETA, ALPHA)):
            if bench in self.servers and other in self.servers:
                host, port = self.servers[other][0].server_address
                self.servers[bench][0].peer_url = f'http://{host}:{port}'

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
        self.wire_peers()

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


class _CueDemoCase:
    """Minimal adapter so tests.cue_workday.prepare_plates can drive a raw DualBench demo."""

    def __init__(self, benches):
        self.benches = benches
        self._sequence = 0

    def request_id(self):
        self._sequence += 1
        return f'cue-demo-{self._sequence}'

    def piece(self, bench=ALPHA, piece_id=PIECE):
        status, body = self.benches.get(bench, f'/pieces/{piece_id}')
        if status != 200:
            raise RuntimeError(body)
        return body

    def stroke_body(self, bench=ALPHA, piece_id=PIECE, *, x=0, y=0, layer='base', color='blue'):
        body = {'piece_id': piece_id, 'version': self.piece(bench, piece_id)['version'],
                'request_id': self.request_id(), 'x': x, 'y': y, 'layer': layer,
                'action': 'clear' if color is None else 'paint'}
        if color is not None:
            body['color'] = color
        return body

    def stroke(self, bench=ALPHA, piece_id=PIECE, **options):
        status, reply = self.benches.post(bench, f'/benches/{bench}/strokes',
                                          self.stroke_body(bench, piece_id, **options))
        if status != 201:
            raise AssertionError((bench, options, status, reply))
        return reply

    def proof(self, bench=ALPHA, piece_id=PIECE):
        status, reply = self.benches.post(bench, f'/pieces/{piece_id}/proofs',
                                          {'version': self.piece(bench, piece_id)['version']})
        if status != 201:
            raise AssertionError(reply)
        return reply

    def dispatch_body(self, proof):
        return {'request_id': self.request_id(), 'piece_id': proof['piece_id'],
                'proof_id': proof['proof_id'], 'destination_bench': BETA}


def cue_demo():
    """Repeatable dual-bench cue pairing + authority round trip with source-proof check."""
    from tests.cue_workday import prepare_plates

    with DualBench() as benches:
        case = _CueDemoCase(benches)

        def post(bench, path, body, expected=201):
            status, reply = benches.post(bench, path, body)
            if status != expected:
                raise AssertionError((bench, path, status, reply))
            return reply

        def get(bench, path):
            status, reply = benches.get(bench, path)
            if status != 200:
                raise AssertionError((bench, path, status, reply))
            return reply

        a_addr = benches.servers[ALPHA][0].server_address
        b_addr = benches.servers[BETA][0].server_address
        benches.servers[ALPHA][0].peer_url = f'http://{b_addr[0]}:{b_addr[1]}'
        benches.servers[BETA][0].peer_url = f'http://{a_addr[0]}:{a_addr[1]}'

        cue, retained, bottom, top, confirmed = prepare_plates(case)
        released = post(ALPHA, '/dispatches', {**case.dispatch_body(confirmed), 'cue': cue})
        cue_id, auth0 = released['cue_id'], released['authority_id']
        install = post(BETA, '/benches/beta/installations', {
            'request_id': 'cue-demo-install', 'slot': 'wall-left', 'dispatch': released['dispatch']})

        blocked = benches.post(BETA, '/benches/beta/strokes',
                               case.stroke_body(BETA, PIECE, layer='finish', color=None))
        if blocked[0] != 409 or blocked[1].get('error') != 'cue_unauthorized_reveal':
            raise AssertionError(('expected blocked clear 409', blocked))

        case.stroke(ALPHA, 'stay-panel', layer='base', color=None)
        t1 = post(ALPHA, '/cue-transfers',
                  {'request_id': 'cue-demo-t1', 'cue_id': cue_id, 'authority_id': auth0})
        if (t1['from_bench'], t1['to_bench']) != (ALPHA, BETA):
            raise AssertionError(t1)

        case.stroke(BETA, layer='finish', color=None)
        visible = get(BETA, f"/pieces/{PIECE}")
        proof = post(BETA, f'/pieces/{PIECE}/proofs', {'version': visible['version']})
        source_cell = proof['cells'][0]
        if source_cell != cell(0, 0, 'blue', bottom['mark_id']):
            raise AssertionError(('source pen mismatch', source_cell, bottom['mark_id']))
        if get(BETA, f"/proofs/{confirmed['proof_id']}") != confirmed:
            raise AssertionError('original confirmed proof could not be re-fetched at beta')

        case.stroke(BETA, layer='base', color=None)
        t2 = post(BETA, '/cue-transfers',
                  {'request_id': 'cue-demo-t2', 'cue_id': cue_id, 'authority_id': t1['next_authority_id']})
        if (t2['from_bench'], t2['to_bench']) != (BETA, ALPHA):
            raise AssertionError(t2)
        alpha_repaint = case.stroke(ALPHA, 'stay-panel', layer='base', color='blue')
        stay_version = get(ALPHA, '/pieces/stay-panel')['version']
        stay_proof = post(ALPHA, '/pieces/stay-panel/proofs', {'version': stay_version})
        stay_cell = stay_proof['cells'][0]

        scenario('CUE', {'cue': cue, 'pair': (released['cue_id'], install['dispatch_id'])},
                 cell(0, 0, 'blue', bottom['mark_id']), source_cell,
                 cell(0, 0, 'blue', alpha_repaint['mark_id']), stay_cell,
                 ['mural/cue/logic.py', 'mural/cue/transfer.py', 'mural/dispatch/codec.py'],
                 'Pair release binds one shared color per piece; after the alpha->beta->alpha '
                 'authority round trip beta clears yellow and the proof still names the original '
                 'alpha-carried blue pen, while alpha may show blue again.')
        print(json.dumps({'cue_id': cue_id, 'authority_initial': auth0,
                          'transfer_out': t1, 'transfer_back': t2,
                          'source_reveal': source_cell, 'alpha_repaint': alpha_repaint['mark_id']},
                         ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == '__main__':
    demo()
    cue_demo()
