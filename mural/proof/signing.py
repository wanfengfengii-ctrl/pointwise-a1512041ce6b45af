from mural.design.revisions import read_design_revision
from mural.proof.composite import compose_visible_cells
from mural.proof.differences import compare_visible_cells
from mural.proof.readback import get_comparison_proof
from mural.proof.records import ProofRecord, save_proof_record
from mural.retouch.surfaces import read_surface
from mural.storage import Problem, issue_id, require_fields, require_text


def sign_proof(conn, bench, piece_id, body):
    require_fields(body, ('version',), ('comparison_id',))
    version = require_text(body['version'], 'version')
    surface = read_surface(conn, piece_id)
    if version != surface.version:
        raise Problem(409, 'stale_version', 'The requested working version is unavailable.')
    design = read_design_revision(conn, surface.design_revision)
    cells = compose_visible_cells(design, surface.marks)
    comparison_id = body.get('comparison_id')
    changes = ()
    if comparison_id is not None:
        comparison = get_comparison_proof(conn, piece_id, require_text(comparison_id, 'comparison_id'))
        changes = tuple(change.as_dict() for change in compare_visible_cells(comparison.cells, cells))
    proof = ProofRecord(issue_id(bench), piece_id, version, comparison_id, cells, changes)
    return save_proof_record(conn, proof)
