from mural.design.grid import parse_grid
from mural.design.palette import parse_palette
from mural.design.revisions import freeze_design, validate_layer_order
from mural.storage import require_fields, require_id


DESIGN_FIELDS = ('design_id', 'width', 'height', 'layers', 'colors')


def parse_design_submission(body):
    require_fields(body, DESIGN_FIELDS)
    return (
        require_id(body['design_id'], 'design_id'),
        parse_grid(body['width'], body['height']),
        validate_layer_order(body['layers']),
        parse_palette(body['colors']),
    )


def submit_design(conn, bench, body, *, revision_id=None):
    return freeze_design(conn, bench, *parse_design_submission(body), revision_id=revision_id)
