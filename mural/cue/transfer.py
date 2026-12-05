"""Cue authority handover over HTTP, with idempotent pending reconciliation."""
import json
import re
import uuid
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit

from mural.cue.logic import _visible_at
from mural.cue.store import (
    complete_cue_transfer,
    find_cue_transfer,
    find_peer_handover,
    insert_cue_transfer_pending,
    require_cue_pair,
    store_peer_handover,
    update_cue_holder,
)
from mural.design.revisions import read_design_revision
from mural.retouch.surfaces import read_surface
from mural.storage import (
    DESTINATION_BENCH,
    SOURCE_BENCH,
    Problem,
    dump_json,
    require_fields,
    require_id,
    require_text,
)


class PeerUncertain(Exception):
    """The peer may have processed the handover, but the outcome is not known locally."""


def other_bench(bench):
    if bench == SOURCE_BENCH:
        return DESTINATION_BENCH
    if bench == DESTINATION_BENCH:
        return SOURCE_BENCH
    raise Problem(422, 'invalid_bench', 'Unknown bench identifier.')


def require_authority_id(value):
    if not isinstance(value, str):
        raise Problem(422, 'invalid_authority_id', 'authority_id must be a string.')
    parts = value.split(':')
    if len(parts) != 2 or parts[0] not in (SOURCE_BENCH, DESTINATION_BENCH):
        raise Problem(422, 'invalid_authority_id', 'authority_id must be issued by alpha or beta.')
    if not re.fullmatch(r'[0-9a-f]{32}', parts[1]):
        raise Problem(422, 'invalid_authority_id', 'authority_id is malformed.')
    return value


def _parse_transfer_body(body):
    require_fields(body, ('request_id', 'cue_id', 'authority_id'))
    request_id = require_id(body['request_id'], 'request_id')
    cue_id = require_text(body['cue_id'], 'cue_id')
    authority_id = require_authority_id(body['authority_id'])
    return {'request_id': request_id, 'cue_id': cue_id, 'authority_id': authority_id}


def _sender_cell_not_showing(conn, pair, bench):
    if bench == SOURCE_BENCH:
        piece_id, cell_xy = pair.stay_piece_id, (pair.stay_x, pair.stay_y)
    else:
        piece_id, cell_xy = pair.travel_piece_id, (pair.travel_x, pair.travel_y)
    surface = read_surface(conn, piece_id)
    design = read_design_revision(conn, surface.design_revision)
    visible = _visible_at(design, surface.marks, *cell_xy)
    return visible.color != pair.color


def call_peer_handover(peer_url, payload, timeout=5):
    """POST the handover instruction to the peer bench. Returns (status, body)."""
    if not peer_url:
        raise PeerUncertain('No peer URL is configured for this bench.')
    parsed = urlsplit(peer_url)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost'):
        raise Problem(422, 'invalid_peer_url', 'The peer URL must be a loopback HTTP address.')
    port = parsed.port or 80
    connection = HTTPConnection(parsed.hostname, port, timeout=timeout)
    try:
        connection.request(
            'POST', '/cue-peer/handovers', body=dump_json(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
        )
        response = connection.getresponse()
        raw = response.read()
        try:
            body = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            body = None
        return response.status, body
    except (OSError, HTTPException) as error:
        raise PeerUncertain(str(error)) from error
    finally:
        connection.close()


def initiate_cue_transfer(conn, bench, body, peer_url):
    request = _parse_transfer_body(body)
    parameters = dump_json(request)
    request_id = request['request_id']

    existing = find_cue_transfer(conn, request_id, parameters)
    if existing is not None and existing.status == 'succeeded':
        return 201, existing.receipt

    pair = require_cue_pair(conn, request['cue_id'])
    if pair.holder_bench != bench or pair.authority_id != request['authority_id']:
        raise Problem(409, 'cue_authority_conflict',
                       'The supplied authority qualification is void or does not currently hold this pair.')
    if not _sender_cell_not_showing(conn, pair, bench):
        raise Problem(409, 'cue_cell_shows_color',
                      'The handing bench must clear or cover the identification color in its paired cell first.')

    if existing is None:
        insert_cue_transfer_pending(conn, request_id, pair.cue_id, parameters)

    peer_payload = {
        'request_id': request_id,
        'cue_id': pair.cue_id,
        'from_bench': bench,
        'to_bench': other_bench(bench),
        'authority_id': request['authority_id'],
    }
    try:
        status, peer_body = call_peer_handover(peer_url, peer_payload)
    except PeerUncertain:
        return 202, {'request_id': request_id, 'cue_id': pair.cue_id, 'status': 'pending'}

    if status == 201 and isinstance(peer_body, dict) and peer_body.get('next_authority_id'):
        receipt = {
            'request_id': peer_body['request_id'],
            'cue_id': peer_body['cue_id'],
            'from_bench': peer_body['from_bench'],
            'to_bench': peer_body['to_bench'],
            'authority_id': peer_body['authority_id'],
            'next_authority_id': peer_body['next_authority_id'],
        }
        update_cue_holder(conn, pair.cue_id, receipt['to_bench'], receipt['next_authority_id'])
        complete_cue_transfer(conn, request_id, receipt)
        return 201, receipt

    if status == 404 and isinstance(peer_body, dict) and peer_body.get('error') == 'cue_not_found':
        # The travel piece has not been installed at the peer yet; the same number may wait.
        return 202, {'request_id': request_id, 'cue_id': pair.cue_id, 'status': 'pending'}

    if status in (409, 422) and isinstance(peer_body, dict) and 'error' in peer_body:
        # Definitive peer-side rejection (conflict or invalid fields): surface it unchanged.
        raise Problem(status, peer_body['error'],
                      peer_body.get('message', 'The peer bench rejected the handover.'))

    # Any other outcome (peer 5xx, unreadable reply, unexpected payload) leaves the result
    # unconfirmed: report pending so the same number/parameters can reconcile idempotently.
    return 202, {'request_id': request_id, 'cue_id': pair.cue_id, 'status': 'pending'}


def read_cue_transfer(conn, bench, request_id):
    require_id(request_id, 'request_id')
    record = find_cue_transfer(conn, request_id)
    if record is None:
        raise Problem(404, 'cue_transfer_not_found', 'No cue transfer has that handling number at this bench.')
    return record.public_body()


def receive_peer_handover(conn, bench, body):
    require_fields(body, ('request_id', 'cue_id', 'from_bench', 'to_bench', 'authority_id'))
    request_id = require_id(body['request_id'], 'request_id')
    cue_id = require_text(body['cue_id'], 'cue_id')
    from_bench = require_id(body['from_bench'], 'from_bench')
    to_bench = require_id(body['to_bench'], 'to_bench')
    authority_id = require_authority_id(body['authority_id'])
    parameters = dump_json({
        'request_id': request_id, 'cue_id': cue_id, 'from_bench': from_bench,
        'to_bench': to_bench, 'authority_id': authority_id,
    })

    if to_bench != bench or from_bench == bench or from_bench not in (SOURCE_BENCH, DESTINATION_BENCH):
        raise Problem(409, 'wrong_bench', 'The handover is not addressed to this bench.')

    cached = find_peer_handover(conn, request_id, parameters)
    if cached is not None:
        return 201, cached

    pair = require_cue_pair(conn, cue_id)
    if pair.holder_bench != from_bench or pair.authority_id != authority_id:
        raise Problem(409, 'cue_authority_conflict',
                       'The handover uses a qualification that is no longer current.')

    next_authority_id = f'{bench}:{uuid.uuid4().hex}'
    receipt = {
        'request_id': request_id,
        'cue_id': cue_id,
        'from_bench': from_bench,
        'to_bench': bench,
        'authority_id': authority_id,
        'next_authority_id': next_authority_id,
    }
    store_peer_handover(conn, request_id, cue_id, parameters, receipt)
    update_cue_holder(conn, cue_id, bench, next_authority_id)
    return 201, receipt
