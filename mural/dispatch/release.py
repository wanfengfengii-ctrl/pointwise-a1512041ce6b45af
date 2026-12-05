from mural.dispatch.codec import encode_dispatch_package
from mural.dispatch.eligibility import require_dispatch_eligibility
from mural.dispatch.history import DispatchReceipt, find_dispatch_receipt, find_piece_dispatch, store_dispatch
from mural.dispatch.packages import build_dispatch_package
from mural.retouch.surfaces import close_source_surface
from mural.storage import DESTINATION_BENCH, SOURCE_BENCH, Problem, dump_json, require_fields, require_id, require_text


def release_piece(conn, bench, body):
    require_fields(body, ('piece_id', 'proof_id', 'destination_bench', 'request_id'))
    request_id = require_id(body['request_id'], 'request_id')
    piece_id = require_id(body['piece_id'], 'piece_id')
    proof_id = require_text(body['proof_id'], 'proof_id')
    destination = require_id(body['destination_bench'], 'destination_bench')
    parameters = dump_json(body)
    previous = find_dispatch_receipt(conn, request_id, parameters)
    if previous is not None:
        return previous
    if bench != SOURCE_BENCH or destination != DESTINATION_BENCH:
        raise Problem(409, 'dispatch_route_conflict', 'Dispatch must run from the source to the receiving bench.')
    if find_piece_dispatch(conn, piece_id) is not None:
        raise Problem(409, 'already_released', 'The piece already has a dispatch.')

    surface, proof = require_dispatch_eligibility(conn, bench, piece_id, proof_id)
    package = build_dispatch_package(conn, surface, proof, destination)
    receipt = DispatchReceipt(request_id, package.dispatch_id, encode_dispatch_package(package))
    store_dispatch(conn, piece_id, parameters, receipt)
    close_source_surface(conn, surface)
    return receipt
