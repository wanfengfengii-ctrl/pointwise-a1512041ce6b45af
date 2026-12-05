from mural.cue.logic import enforce_cue_stroke
from mural.design.grid import require_cell
from mural.design.palette import require_color
from mural.design.revisions import read_design_revision, require_layer
from mural.retouch.marks import create_mark
from mural.retouch.receipts import StrokeReceipt, find_stroke_receipt, store_stroke_receipt
from mural.retouch.surfaces import read_surface, write_surface_change
from mural.storage import Problem, dump_json, issue_id, require_fields, require_id, require_text


def normalize_stroke_request(body):
    require_fields(body, ('piece_id', 'version', 'request_id', 'x', 'y', 'layer', 'action'), ('color',))
    require_id(body['piece_id'], 'piece_id')
    require_id(body['request_id'], 'request_id')
    require_text(body['version'], 'version')
    return {**body, 'color': body.get('color')}


def apply_stroke(conn, bench, body):
    request = normalize_stroke_request(body)
    parameters = dump_json(request)
    previous = find_stroke_receipt(conn, request['request_id'], parameters)
    if previous is not None:
        return previous

    surface = read_surface(conn, request['piece_id'])
    if surface.bench != bench or not surface.editable:
        raise Problem(409, 'piece_closed', 'This bench cannot edit the piece.')
    if request['version'] != surface.version:
        raise Problem(409, 'stale_version', 'Use the current working version.')
    design = read_design_revision(conn, surface.design_revision)
    x, y = request['x'], request['y']
    require_cell(design.grid, x, y)
    layer = require_layer(design, request['layer'])
    if request['action'] == 'paint':
        color = require_color(design.palette, request['color'])
    elif request['action'] == 'clear' and request['color'] is None:
        color = None
    else:
        raise Problem(422, 'invalid_action', 'Use paint with a color or clear with no color.')

    enforce_cue_stroke(conn, bench, surface, design, x, y, layer, request['action'], color)

    mark = create_mark(surface.piece_id, bench, x, y, layer, color) if request['action'] == 'paint' else None

    version, changed = write_surface_change(conn, surface, x, y, layer, mark)
    receipt = StrokeReceipt(
        issue_id(bench), request['request_id'], surface.piece_id, version,
        mark.mark_id if mark is not None else None, changed,
    )
    store_stroke_receipt(conn, parameters, receipt)
    return receipt
