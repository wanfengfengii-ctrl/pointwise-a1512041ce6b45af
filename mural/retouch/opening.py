from uuid import NAMESPACE_URL, uuid5

from mural.design.imports import submit_design
from mural.design.revisions import find_design_revision, read_design_revision
from mural.retouch.surfaces import create_initial_surface, find_surface
from mural.storage import Problem, SOURCE_BENCH, require_fields, require_id


def open_source_piece(conn, piece_id, revision_id):
    require_id(piece_id, 'piece_id')
    design = read_design_revision(conn, revision_id)
    existing = find_surface(conn, piece_id)
    if existing is not None:
        if existing.bench != SOURCE_BENCH or existing.design_revision != revision_id:
            raise Problem(409, 'piece_binding_conflict', 'The piece already has a different opening definition.')
        return existing
    return create_initial_surface(conn, SOURCE_BENCH, piece_id, design.revision_id)


def initialize_sample(conn, sample):
    require_fields(sample, ('piece_id', 'design'))
    piece_id = require_id(sample['piece_id'], 'piece_id')
    if not isinstance(sample['design'], dict):
        raise Problem(422, 'invalid_sample', 'The sample must contain a design object.')
    design_id = require_id(sample['design'].get('design_id'), 'design_id')
    stable_number = uuid5(NAMESPACE_URL, f'mural/workday/{design_id}').hex
    revision_id = f'{SOURCE_BENCH}:{stable_number}'
    if find_design_revision(conn, revision_id) is None:
        submit_design(conn, SOURCE_BENCH, sample['design'], revision_id=revision_id)
    existing = find_surface(conn, piece_id)
    if existing is not None:
        return existing
    return open_source_piece(conn, piece_id, revision_id)
