from mural.cue.logic import activate_installed_cue
from mural.receiving.checkin import check_installation_request
from mural.receiving.installation_history import InstallationReceipt, find_installation_receipt, store_installation
from mural.receiving.mounts import attach_confirmed_proof, install_working_surface
from mural.receiving.returns import find_rejection_receipt, store_rejection
from mural.storage import Problem, dump_json, issue_id, require_fields, require_id


def install_dispatch(conn, bench, requested_bench, body):
    require_fields(body, ('request_id', 'slot', 'dispatch'))
    request_id = require_id(body['request_id'], 'request_id')
    slot = require_id(body['slot'], 'slot')
    parameters = dump_json({'requested_bench': requested_bench, **body})
    installed = find_installation_receipt(conn, request_id, parameters)
    if installed is not None:
        return 201, installed.as_dict()
    rejected = find_rejection_receipt(conn, request_id, parameters)
    if rejected is not None:
        return 409, rejected.as_dict()

    conn.execute('SAVEPOINT installation_attempt')
    try:
        package = check_installation_request(conn, bench, requested_bench, body['dispatch'], slot)
        surface = install_working_surface(conn, bench, package)
        attach_confirmed_proof(conn, package)
        activate_installed_cue(conn, bench, package)
        receipt = InstallationReceipt(
            issue_id(bench), request_id, package.dispatch_id, package.piece_id, bench, slot,
            package.source_version, surface.version,
        )
        store_installation(conn, parameters, receipt)
    except Problem as error:
        conn.execute('ROLLBACK TO installation_attempt')
        conn.execute('RELEASE installation_attempt')
        if error.status != 409:
            raise
        rejection = store_rejection(conn, bench, request_id, parameters, error)
        return 409, rejection.as_dict()
    conn.execute('RELEASE installation_attempt')
    return 201, receipt.as_dict()
