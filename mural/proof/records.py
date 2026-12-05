import json
from dataclasses import asdict, dataclass

from mural.storage import Problem, dump_json


@dataclass(frozen=True, slots=True)
class ProofCell:
    x: int
    y: int
    color: str | None
    mark_id: str | None

    def appearance(self):
        return {'color': self.color, 'mark_id': self.mark_id}


@dataclass(frozen=True, slots=True)
class ProofRecord:
    proof_id: str
    piece_id: str
    version: str
    comparison_id: str | None
    cells: tuple[ProofCell, ...]
    changes: tuple[dict, ...]

    def as_dict(self):
        return {
            'proof_id': self.proof_id,
            'piece_id': self.piece_id,
            'version': self.version,
            'comparison_id': self.comparison_id,
            'cells': [asdict(cell) for cell in self.cells],
            'changes': list(self.changes),
        }

    @classmethod
    def from_dict(cls, body):
        return cls(
            body['proof_id'], body['piece_id'], body['version'], body['comparison_id'],
            tuple(ProofCell(**cell) for cell in body['cells']), tuple(body['changes']),
        )


def initialize_proof_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS proofs (
            proof_id TEXT PRIMARY KEY,
            body TEXT NOT NULL
        )
    ''')


def save_proof_record(conn, proof):
    conn.execute('INSERT INTO proofs VALUES (?, ?)', (proof.proof_id, dump_json(proof.as_dict())))
    return proof


def read_proof_record(conn, proof_id):
    row = conn.execute('SELECT body FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    return ProofRecord.from_dict(json.loads(row['body'])) if row is not None else None


def accept_confirmed_proof(conn, proof):
    existing = read_proof_record(conn, proof.proof_id)
    if existing is None:
        return save_proof_record(conn, proof)
    if existing != proof:
        raise Problem(409, 'proof_content_conflict', 'That proof number already has a different signed body.')
    return existing
