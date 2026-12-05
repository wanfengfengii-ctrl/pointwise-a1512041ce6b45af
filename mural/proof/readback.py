from mural.proof.records import read_proof_record
from mural.storage import Problem


def get_proof(conn, proof_id):
    proof = read_proof_record(conn, proof_id)
    if proof is None:
        raise Problem(404, 'proof_not_found', 'No signed proof has that identifier.')
    return proof


def get_comparison_proof(conn, piece_id, proof_id):
    proof = get_proof(conn, proof_id)
    if proof.piece_id != piece_id:
        raise Problem(409, 'proof_piece_conflict', 'The proof belongs to a different piece.')
    return proof
