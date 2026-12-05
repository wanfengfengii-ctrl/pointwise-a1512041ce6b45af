import json
from dataclasses import dataclass

from mural.design.grid import Grid
from mural.design.palette import Palette
from mural.storage import Problem, dump_json, issue_id, require_id


@dataclass(frozen=True, slots=True)
class DesignRevision:
    revision_id: str
    design_id: str
    grid: Grid
    layers: tuple[str, ...]
    palette: Palette

    def as_dict(self):
        return {
            'revision_id': self.revision_id,
            'design_id': self.design_id,
            'width': self.grid.width,
            'height': self.grid.height,
            'layers': list(self.layers),
            'colors': list(self.palette.colors),
        }


def initialize_design_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS designs (
            revision_id TEXT PRIMARY KEY,
            definition TEXT NOT NULL
        )
    ''')


def validate_layer_order(values):
    if not isinstance(values, list) or not values:
        raise Problem(422, 'invalid_layers', 'Supply layers in a nonempty bottom-to-top list.')
    layers = tuple(require_id(value, 'layer') for value in values)
    if len(set(layers)) != len(layers):
        raise Problem(422, 'invalid_layers', 'Layer identifiers must be unique.')
    return layers


def require_layer(design, layer):
    if not isinstance(layer, str) or layer not in design.layers:
        raise Problem(422, 'unknown_layer', 'Layer is absent from the frozen design.')
    return layer


def freeze_design(conn, bench, design_id, grid, layers, palette, *, revision_id=None):
    revision = DesignRevision(revision_id or issue_id(bench), design_id, grid, layers, palette)
    accept_frozen_design(conn, revision)
    return revision


def find_design_revision(conn, revision_id):
    row = conn.execute('SELECT definition FROM designs WHERE revision_id = ?', (revision_id,)).fetchone()
    if row is None:
        return None
    body = json.loads(row['definition'])
    return DesignRevision(
        body['revision_id'], body['design_id'], Grid(body['width'], body['height']),
        tuple(body['layers']), Palette(tuple(body['colors'])),
    )


def read_design_revision(conn, revision_id):
    revision = find_design_revision(conn, revision_id)
    if revision is None:
        raise Problem(404, 'design_not_found', 'No frozen design has that revision number.')
    return revision


def accept_frozen_design(conn, revision):
    existing = find_design_revision(conn, revision.revision_id)
    if existing is None:
        conn.execute('INSERT INTO designs VALUES (?, ?)', (revision.revision_id, dump_json(revision.as_dict())))
    elif existing != revision:
        raise Problem(409, 'design_conflict', 'The frozen design number already has a different definition.')
    return revision
