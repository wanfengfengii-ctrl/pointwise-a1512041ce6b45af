from mural.proof.readback import get_comparison_proof
from mural.retouch.surfaces import read_surface
from mural.storage import Problem


def require_dispatch_eligibility(conn, bench, piece_id, proof_id):
    surface = read_surface(conn, piece_id)
    if surface.bench != bench or not surface.editable or surface.source_version is not None:
        raise Problem(409, 'release_conflict', 'This is not an editable source piece.')
    proof = get_comparison_proof(conn, piece_id, proof_id)
    if proof.version != surface.version:
        raise Problem(409, 'stale_proof', 'The confirmed proof is from a different working version.')
    return surface, proof
