from mural.dispatch.codec import decode_dispatch_package
from mural.receiving.installation_history import find_installation_by_dispatch, find_installation_by_slot
from mural.storage import DESTINATION_BENCH, SOURCE_BENCH, Problem


def check_installation_request(conn, bench, requested_bench, raw_package, slot):
    if requested_bench != bench or bench != DESTINATION_BENCH:
        raise Problem(409, 'wrong_bench', 'This request is addressed to a different receiving bench.')
    package = decode_dispatch_package(raw_package)
    if package.source_bench != SOURCE_BENCH or package.destination_bench != bench:
        raise Problem(409, 'wrong_bench', 'The dispatch does not specify this receiving route.')
    if find_installation_by_dispatch(conn, package.dispatch_id) is not None:
        raise Problem(409, 'dispatch_already_installed', 'The dispatch has already been installed.')
    if find_installation_by_slot(conn, slot) is not None:
        raise Problem(409, 'occupied_slot', 'The requested slot already holds a piece.')
    return package
