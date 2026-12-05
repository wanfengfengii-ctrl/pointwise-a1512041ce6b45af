import argparse
import json
import logging
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from mural.cue.store import initialize_cue_store
from mural.cue.transfer import initiate_cue_transfer, read_cue_transfer, receive_peer_handover
from mural.design.imports import submit_design
from mural.design.revisions import initialize_design_store, read_design_revision
from mural.dispatch.history import initialize_dispatch_store, read_dispatch
from mural.dispatch.release import release_piece, release_response
from mural.proof.readback import get_proof
from mural.proof.records import initialize_proof_store
from mural.proof.signing import sign_proof
from mural.receiving.installation_history import find_installation_by_dispatch, initialize_installation_store
from mural.receiving.installations import install_dispatch
from mural.receiving.returns import initialize_rejection_store
from mural.retouch.opening import initialize_sample, open_source_piece
from mural.retouch.receipts import initialize_stroke_receipts
from mural.retouch.strokes import apply_stroke
from mural.retouch.surfaces import initialize_surface_store, read_surface
from mural.storage import DESTINATION_BENCH, SOURCE_BENCH, Problem, dump_json, require_id, transaction


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'workday.json'


def prepare_database(path, bench):
    with transaction(path, write=True) as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS station (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                bench TEXT NOT NULL
            )
        ''')
        row = conn.execute('SELECT bench FROM station WHERE singleton = 1').fetchone()
        if row is None:
            conn.execute('INSERT INTO station VALUES (1, ?)', (bench,))
        elif row['bench'] != bench:
            raise Problem(409, 'station_conflict', 'The database belongs to a different bench.')
        for initialize in (
            initialize_design_store, initialize_surface_store, initialize_stroke_receipts,
            initialize_proof_store, initialize_dispatch_store, initialize_installation_store,
            initialize_rejection_store, initialize_cue_store,
        ):
            initialize(conn)


def initialize_sample_database(path):
    sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
    prepare_database(path, SOURCE_BENCH)
    with transaction(path, write=True) as conn:
        return initialize_sample(conn, sample).as_dict()


def open_piece_database(path, piece_id, revision_id):
    prepare_database(path, SOURCE_BENCH)
    with transaction(path, write=True) as conn:
        return open_source_piece(conn, piece_id, revision_id).as_dict()


def _post(conn, bench, path, body, peer_url=None):
    match path:
        case ('designs',):
            return 201, submit_design(conn, bench, body).as_dict()
        case ('benches', requested, 'strokes'):
            if requested != bench:
                raise Problem(409, 'wrong_bench', 'The stroke was sent to a different bench.')
            return 201, apply_stroke(conn, bench, body).as_dict()
        case ('pieces', piece_id, 'proofs'):
            return 201, sign_proof(conn, bench, require_id(piece_id, 'piece_id'), body).as_dict()
        case ('dispatches',):
            return 201, release_response(release_piece(conn, bench, body))
        case ('benches', requested, 'installations'):
            return install_dispatch(conn, bench, require_id(requested, 'bench'), body)
        case ('cue-transfers',):
            return initiate_cue_transfer(conn, bench, body, peer_url)
        case ('cue-peer', 'handovers'):
            return receive_peer_handover(conn, bench, body)
        case _:
            raise Problem(404, 'unknown_route', 'No such HTTP resource.')


def _get(conn, bench, path):
    match path:
        case ('designs', revision_id):
            return read_design_revision(conn, revision_id).as_dict()
        case ('pieces', piece_id):
            return read_surface(conn, require_id(piece_id, 'piece_id')).as_dict()
        case ('proofs', proof_id):
            return get_proof(conn, proof_id).as_dict()
        case ('dispatches', dispatch_id):
            return release_response(read_dispatch(conn, dispatch_id))
        case ('cue-transfers', request_id):
            return read_cue_transfer(conn, bench, request_id)
        case ('benches', requested, 'installations', dispatch_id):
            if requested != bench:
                raise Problem(409, 'wrong_bench', 'The lookup was sent to a different bench.')
            receipt = find_installation_by_dispatch(conn, dispatch_id)
            if receipt is None:
                raise Problem(404, 'installation_not_found', 'No local installation matches that dispatch.')
            return receipt.as_dict()
        case _:
            raise Problem(404, 'unknown_route', 'No such HTTP resource.')


def _reject_constant(value):
    raise ValueError(f'Non-finite JSON number: {value}')


def _parse_float(value):
    number = float(value)
    if not math.isfinite(number):
        _reject_constant(value)
    return number


def _object_from_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON member: {key}')
        result[key] = value
    return result


def _make_handler(db, bench):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            self._handle_request(False)

        def do_POST(self):
            self._handle_request(True)

        def _body(self):
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if size <= 0:
                    raise ValueError('Expected a request body.')
                return json.loads(
                    self.rfile.read(size).decode('utf-8'), parse_constant=_reject_constant,
                    parse_float=_parse_float, object_pairs_hook=_object_from_pairs,
                )
            except (ValueError, RecursionError) as error:
                raise Problem(422, 'invalid_json', 'Supply a valid UTF-8 JSON body.') from error

        def _handle_request(self, write):
            try:
                try:
                    raw_path = urlsplit(self.path).path
                    path = tuple(unquote(part, errors='strict') for part in raw_path[1:].split('/'))
                except ValueError as error:
                    raise Problem(422, 'invalid_path', 'Invalid URL path.') from error
                body = self._body() if write else None
                peer_url = getattr(self.server, 'peer_url', None)
                with transaction(db, write=write) as conn:
                    status, result = _post(conn, bench, path, body, peer_url) if write else (200, _get(conn, bench, path))
            except Problem as error:
                status, result = error.status, error.body()
            except Exception:
                logging.exception('Bench request failed')
                status, result = 500, {'error': 'internal_error', 'message': 'The bench could not complete the request.'}
            payload = dump_json(result).encode('utf-8')
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def create_server(db, bench, port=0, peer_url=None):
    prepare_database(db, bench)
    server = ThreadingHTTPServer(('127.0.0.1', port), _make_handler(db, bench))
    server.peer_url = peer_url
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description='Two-bench community mural service')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init-sample')
    init.add_argument('--db', required=True, type=Path)
    opening = commands.add_parser('open-piece')
    opening.add_argument('--db', required=True, type=Path)
    opening.add_argument('--piece', required=True)
    opening.add_argument('--design-revision', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--db', required=True, type=Path)
    serve.add_argument('--bench', required=True, choices=(SOURCE_BENCH, DESTINATION_BENCH))
    serve.add_argument('--port', type=int, default=0)
    serve.add_argument('--peer-url', default=None, help='Base URL of the paired bench for cue handovers.')
    args = parser.parse_args(argv)

    try:
        if args.command == 'init-sample':
            print(dump_json(initialize_sample_database(args.db)))
        elif args.command == 'open-piece':
            print(dump_json(open_piece_database(args.db, args.piece, args.design_revision)))
        else:
            with create_server(args.db, args.bench, args.port, peer_url=args.peer_url) as server:
                host, port = server.server_address
                print(dump_json({'bench': args.bench, 'url': f'http://{host}:{port}'}), flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except Problem as error:
        parser.exit(1, dump_json(error.body()) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
