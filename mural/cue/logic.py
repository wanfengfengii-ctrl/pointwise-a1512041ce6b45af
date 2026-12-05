"""Cue pairing rules: shared identification colors, sealed attachments and stroke guards."""
from dataclasses import dataclass

from mural.design.grid import require_cell
from mural.design.palette import require_color
from mural.design.revisions import read_design_revision
from mural.proof.composite import compose_visible_cells
from mural.retouch.marks import PaintMark
from mural.retouch.surfaces import read_surface
from mural.cue.store import CuePair, find_cue_pair_for_piece, insert_cue_pair
from mural.storage import SOURCE_BENCH, Problem, issue_id, require_fields, require_id, require_issue_id, require_text


CUE_INPUT_FIELDS = ('stay_piece_id', 'stay_cell', 'travel_cell', 'color')
CUE_SEALED_FIELDS = ('cue_id', 'authority_id', 'stay_piece_id', 'stay_cell', 'travel_cell', 'color')


@dataclass(frozen=True, slots=True)
class CueSpec:
    stay_piece_id: str
    stay_cell: tuple[int, int]
    travel_cell: tuple[int, int]
    color: str


@dataclass(frozen=True, slots=True)
class CueAttachment:
    cue_id: str
    authority_id: str
    stay_piece_id: str
    stay_cell: tuple[int, int]
    travel_cell: tuple[int, int]
    color: str

    def as_dict(self):
        return {
            'cue_id': self.cue_id,
            'authority_id': self.authority_id,
            'stay_piece_id': self.stay_piece_id,
            'stay_cell': [self.stay_cell[0], self.stay_cell[1]],
            'travel_cell': [self.travel_cell[0], self.travel_cell[1]],
            'color': self.color,
        }


def parse_cell_pair(value, field):
    if not isinstance(value, (list, tuple)) or isinstance(value, (str, bytes)) or len(value) != 2:
        raise Problem(422, 'invalid_cue_cell', f'{field} must be a [x, y] pair.')
    x, y = value
    if type(x) is not int or type(y) is not int:
        raise Problem(422, 'invalid_cue_cell', f'{field} coordinates must be integers.')
    return x, y


def parse_cue_spec(raw):
    if not isinstance(raw, dict):
        raise Problem(422, 'invalid_cue', 'cue must be a JSON object.')
    require_fields(raw, CUE_INPUT_FIELDS)
    stay_piece_id = require_id(raw['stay_piece_id'], 'stay_piece_id')
    color = require_id(raw['color'], 'cue color')
    stay_cell = parse_cell_pair(raw['stay_cell'], 'stay_cell')
    travel_cell = parse_cell_pair(raw['travel_cell'], 'travel_cell')
    return CueSpec(stay_piece_id, stay_cell, travel_cell, color)


def read_cue_attachment(raw, travel_design):
    """Decode the cue record sealed inside a dispatch package (beta side)."""
    if raw is None:
        return None
    require_fields(raw, CUE_SEALED_FIELDS)
    cue_id = require_issue_id(raw['cue_id'], SOURCE_BENCH, 'cue_id')
    authority_id = require_issue_id(raw['authority_id'], SOURCE_BENCH, 'authority_id')
    stay_piece_id = require_id(raw['stay_piece_id'], 'stay_piece_id')
    color = require_color(travel_design.palette, raw['color'])
    travel_cell = parse_cell_pair(raw['travel_cell'], 'travel_cell')
    require_cell(travel_design.grid, *travel_cell)
    stay_cell = parse_cell_pair(raw['stay_cell'], 'stay_cell')
    return CueAttachment(cue_id, authority_id, stay_piece_id, stay_cell, travel_cell, color)


def _visible_at(design, marks, x, y):
    cells = compose_visible_cells(design, marks)
    for cell in cells:
        if cell.x == x and cell.y == y:
            return cell
    raise Problem(409, 'proof_grid_conflict', 'The composed grid lacks the requested coordinate.')


def prepare_cue_release(conn, spec, travel_surface):
    """Validate a pairing request against both local pieces and mint the pair numbers."""
    if spec.stay_piece_id == travel_surface.piece_id:
        raise Problem(422, 'invalid_cue', 'stay_piece_id must be a different piece from the dispatched piece.')

    travel_design = read_design_revision(conn, travel_surface.design_revision)
    require_cell(travel_design.grid, *spec.travel_cell)
    require_color(travel_design.palette, spec.color)

    stay_surface = read_surface(conn, spec.stay_piece_id)
    if stay_surface.bench != SOURCE_BENCH or stay_surface.source_version is not None or not stay_surface.editable:
        raise Problem(409, 'cue_stay_piece_conflict', 'The retained piece must stay editable at the source bench.')
    stay_design = read_design_revision(conn, stay_surface.design_revision)
    require_cell(stay_design.grid, *spec.stay_cell)
    require_color(stay_design.palette, spec.color)

    if find_cue_pair_for_piece(conn, spec.stay_piece_id) is not None:
        raise Problem(409, 'cue_pair_participation', 'The retained piece already participates in a cue pair.')
    if find_cue_pair_for_piece(conn, travel_surface.piece_id) is not None:
        raise Problem(409, 'cue_pair_participation', 'The dispatched piece already participates in a cue pair.')

    travel_visible = _visible_at(travel_design, travel_surface.marks, *spec.travel_cell)
    if travel_visible.color == spec.color:
        raise Problem(409, 'cue_travel_color_visible',
                      'The travel cell must not show the identification color at release.')

    return CueAttachment(
        cue_id=issue_id(SOURCE_BENCH),
        authority_id=issue_id(SOURCE_BENCH),
        stay_piece_id=spec.stay_piece_id,
        stay_cell=spec.stay_cell,
        travel_cell=spec.travel_cell,
        color=spec.color,
    )


def persist_cue_pair(conn, attachment, spec, dispatch_id, travel_piece_id):
    pair = CuePair(
        cue_id=attachment.cue_id,
        dispatch_id=dispatch_id,
        stay_piece_id=spec.stay_piece_id,
        travel_piece_id=travel_piece_id,
        stay_x=spec.stay_cell[0], stay_y=spec.stay_cell[1],
        travel_x=spec.travel_cell[0], travel_y=spec.travel_cell[1],
        color=attachment.color,
        origin_bench=SOURCE_BENCH,
        status='paired',
        holder_bench=SOURCE_BENCH,
        authority_id=attachment.authority_id,
    )
    insert_cue_pair(conn, pair)
    return pair


def activate_installed_cue(conn, bench, package):
    """Recognize the pairing at the receiving bench on first installation."""
    cue = package.cue
    if cue is None:
        return None
    pair = CuePair(
        cue_id=cue.cue_id,
        dispatch_id=package.dispatch_id,
        stay_piece_id=cue.stay_piece_id,
        travel_piece_id=package.piece_id,
        stay_x=cue.stay_cell[0], stay_y=cue.stay_cell[1],
        travel_x=cue.travel_cell[0], travel_y=cue.travel_cell[1],
        color=cue.color,
        origin_bench=package.source_bench,
        status='active',
        holder_bench=SOURCE_BENCH,  # initial authority belongs to alpha
        authority_id=cue.authority_id,
    )
    insert_cue_pair(conn, pair)
    return pair


def enforce_cue_stroke(conn, bench, surface, design, x, y, layer, action, color):
    """Reject an unauthorized stroke whose completed result would reveal the pair color."""
    pair = find_cue_pair_for_piece(conn, surface.piece_id)
    if pair is None:
        return
    located = pair.role_cell(surface.piece_id)
    if located is None:
        return
    cx, cy, _role = located
    if (x, y) != (cx, cy):
        return

    candidate = [mark for mark in surface.marks if not (mark.x == x and mark.y == y and mark.layer == layer)]
    if action == 'paint':
        candidate.append(PaintMark('cue-hypothetical', x, y, layer, color))

    visible = _visible_at(design, tuple(candidate), x, y)
    if visible.color == pair.color and pair.holder_bench != bench:
        raise Problem(409, 'cue_unauthorized_reveal',
                      'This bench does not hold the cue authority; the stroke would reveal the identification color.')
