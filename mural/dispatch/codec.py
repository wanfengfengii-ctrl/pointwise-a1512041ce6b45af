from dataclasses import asdict, dataclass

from mural.cue.logic import CueAttachment, read_cue_attachment
from mural.design.grid import require_cell
from mural.design.imports import DESIGN_FIELDS, parse_design_submission
from mural.design.palette import require_color
from mural.design.revisions import DesignRevision, require_layer
from mural.proof.composite import compose_visible_cells
from mural.proof.records import ProofRecord
from mural.retouch.marks import PaintMark, require_mark_piece
from mural.retouch.surfaces import require_surface_version
from mural.storage import Problem, require_fields, require_id, require_issue_id


@dataclass(frozen=True, slots=True)
class DispatchPackage:
    dispatch_id: str
    piece_id: str
    source_bench: str
    destination_bench: str
    source_version: str
    design: DesignRevision
    marks: tuple[PaintMark, ...]
    confirmed_proof: ProofRecord
    cue: CueAttachment | None = None


def encode_dispatch_package(package):
    marks = sorted(package.marks, key=lambda mark: (mark.y, mark.x, mark.layer))
    encoded = {
        'format': 1,
        'dispatch_id': package.dispatch_id,
        'piece_id': package.piece_id,
        'source_bench': package.source_bench,
        'destination_bench': package.destination_bench,
        'source_version': package.source_version,
        'design': package.design.as_dict(),
        'marks': [asdict(mark) for mark in marks],
        'confirmed_proof': package.confirmed_proof.as_dict(),
    }
    if package.cue is not None:
        encoded['cue'] = package.cue.as_dict()
    return encoded


def _read_marks(raw, design, piece_id, bench):
    if not isinstance(raw, list):
        raise Problem(409, 'dispatch_marks', 'The dispatch must contain a list of effective marks.')
    marks = []
    positions = set()
    origins = set()
    for item in raw:
        require_fields(item, ('x', 'y', 'layer', 'color', 'mark_id'))
        x, y = item['x'], item['y']
        require_cell(design.grid, x, y)
        layer = require_layer(design, item['layer'])
        color = require_color(design.palette, item['color'])
        mark_id = require_mark_piece(item['mark_id'], piece_id, bench)
        key = (x, y, layer)
        if key in positions or mark_id in origins:
            raise Problem(409, 'duplicate_mark', 'A layer cell or original mark appears more than once.')
        positions.add(key)
        origins.add(mark_id)
        marks.append(PaintMark(mark_id, x, y, layer, color))
    return tuple(marks)


def _check_appearance(raw, design, piece_id, bench):
    require_fields(raw, ('color', 'mark_id'))
    if raw['color'] is None and raw['mark_id'] is None:
        return
    require_color(design.palette, raw['color'])
    require_mark_piece(raw['mark_id'], piece_id, bench)


def _read_confirmed_proof(raw, design, piece_id, bench, version, marks):
    require_fields(raw, ('proof_id', 'piece_id', 'version', 'comparison_id', 'cells', 'changes'))
    require_issue_id(raw['proof_id'], bench, 'proof_id')
    if raw['piece_id'] != piece_id or raw['version'] != version:
        raise Problem(409, 'proof_binding_conflict', 'The confirmed proof must match the dispatched piece and version.')
    if not isinstance(raw['cells'], list) or not isinstance(raw['changes'], list):
        raise Problem(409, 'proof_structure', 'The confirmed proof must contain cell and difference lists.')
    for cell in raw['cells']:
        require_fields(cell, ('x', 'y', 'color', 'mark_id'))
        require_cell(design.grid, cell['x'], cell['y'])
        _check_appearance({'color': cell['color'], 'mark_id': cell['mark_id']}, design, piece_id, bench)
    proof = ProofRecord.from_dict(raw)
    if proof.cells != compose_visible_cells(design, marks):
        raise Problem(409, 'proof_composite_conflict', 'The confirmed proof does not match the effective marks.')

    if proof.comparison_id is not None:
        require_issue_id(proof.comparison_id, bench, 'comparison_id')
    elif proof.changes:
        raise Problem(409, 'proof_difference_conflict', 'A difference list needs a comparison proof.')
    appearances = {(cell.x, cell.y): cell.appearance() for cell in proof.cells}
    previous_key = (-1, -1)
    for change in proof.changes:
        require_fields(change, ('x', 'y', 'before', 'after'))
        x, y = change['x'], change['y']
        require_cell(design.grid, x, y)
        _check_appearance(change['before'], design, piece_id, bench)
        _check_appearance(change['after'], design, piece_id, bench)
        if (y, x) <= previous_key or change['before'] == change['after'] or change['after'] != appearances[x, y]:
            raise Problem(409, 'proof_difference_conflict', 'A difference disagrees with the signed proof.')
        previous_key = (y, x)
    return proof


def _decode(body):
    require_fields(body, (
        'format', 'dispatch_id', 'piece_id', 'source_bench', 'destination_bench',
        'source_version', 'design', 'marks', 'confirmed_proof',
    ), optional=('cue',))
    if type(body['format']) is not int or body['format'] != 1:
        raise Problem(409, 'dispatch_format', 'Unknown dispatch format.')
    piece_id = require_id(body['piece_id'], 'piece_id')
    source = require_id(body['source_bench'], 'source_bench')
    destination = require_id(body['destination_bench'], 'destination_bench')
    dispatch_id = require_issue_id(body['dispatch_id'], source, 'dispatch_id')
    version = require_surface_version(body['source_version'], source, piece_id)
    raw_design = require_fields(body['design'], (*DESIGN_FIELDS, 'revision_id'))
    revision_id = require_issue_id(raw_design['revision_id'], source, 'revision_id')
    design = DesignRevision(revision_id, *parse_design_submission({key: raw_design[key] for key in DESIGN_FIELDS}))
    cue = read_cue_attachment(body.get('cue'), design)
    marks = _read_marks(body['marks'], design, piece_id, source)
    proof = _read_confirmed_proof(body['confirmed_proof'], design, piece_id, source, version, marks)
    return DispatchPackage(dispatch_id, piece_id, source, destination, version, design, marks, proof, cue)


def decode_dispatch_package(body):
    try:
        return _decode(body)
    except Problem as error:
        if error.status != 422:
            raise
        raise Problem(409, 'invalid_dispatch', error.message) from error
