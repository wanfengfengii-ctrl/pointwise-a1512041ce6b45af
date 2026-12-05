"""Persistent cue-pair, transfer and peer-handover records for one bench library."""
import json
from dataclasses import asdict, dataclass

from mural.storage import Problem, dump_json, require_same_request


@dataclass(frozen=True, slots=True)
class CuePair:
    cue_id: str
    dispatch_id: str
    stay_piece_id: str
    travel_piece_id: str
    stay_x: int
    stay_y: int
    travel_x: int
    travel_y: int
    color: str
    origin_bench: str
    status: str  # 'paired' (released, travel not yet installed) or 'active' (installed)
    holder_bench: str
    authority_id: str

    def role_cell(self, piece_id):
        """Return (x, y, role) for the hosted piece, or None if it is not in this pair."""
        if piece_id == self.stay_piece_id:
            return self.stay_x, self.stay_y, 'stay'
        if piece_id == self.travel_piece_id:
            return self.travel_x, self.travel_y, 'travel'
        return None

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CueTransferRecord:
    request_id: str
    cue_id: str
    parameters: str
    status: str  # 'pending' or 'succeeded'
    receipt: dict | None

    def public_body(self):
        if self.status == 'succeeded' and self.receipt is not None:
            return self.receipt
        return {'request_id': self.request_id, 'cue_id': self.cue_id, 'status': 'pending'}


def initialize_cue_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS cue_pairs (
            cue_id TEXT PRIMARY KEY,
            dispatch_id TEXT NOT NULL,
            stay_piece_id TEXT NOT NULL UNIQUE,
            travel_piece_id TEXT NOT NULL UNIQUE,
            stay_x INTEGER NOT NULL,
            stay_y INTEGER NOT NULL,
            travel_x INTEGER NOT NULL,
            travel_y INTEGER NOT NULL,
            color TEXT NOT NULL,
            origin_bench TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('paired', 'active')),
            holder_bench TEXT NOT NULL,
            authority_id TEXT NOT NULL
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS cue_transfers (
            request_id TEXT PRIMARY KEY,
            cue_id TEXT NOT NULL,
            parameters TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'succeeded')),
            receipt TEXT
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS cue_peer_handovers (
            request_id TEXT PRIMARY KEY,
            cue_id TEXT NOT NULL,
            parameters TEXT NOT NULL,
            receipt TEXT NOT NULL
        )
    ''')


def _pair(row):
    return CuePair(
        row['cue_id'], row['dispatch_id'], row['stay_piece_id'], row['travel_piece_id'],
        row['stay_x'], row['stay_y'], row['travel_x'], row['travel_y'], row['color'],
        row['origin_bench'], row['status'], row['holder_bench'], row['authority_id'],
    )


def find_cue_pair(conn, cue_id):
    row = conn.execute('SELECT * FROM cue_pairs WHERE cue_id = ?', (cue_id,)).fetchone()
    return _pair(row) if row is not None else None


def find_cue_pair_for_piece(conn, piece_id):
    row = conn.execute(
        'SELECT * FROM cue_pairs WHERE stay_piece_id = ? OR travel_piece_id = ?',
        (piece_id, piece_id),
    ).fetchone()
    return _pair(row) if row is not None else None


def insert_cue_pair(conn, pair):
    conn.execute('''
        INSERT INTO cue_pairs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        pair.cue_id, pair.dispatch_id, pair.stay_piece_id, pair.travel_piece_id,
        pair.stay_x, pair.stay_y, pair.travel_x, pair.travel_y, pair.color,
        pair.origin_bench, pair.status, pair.holder_bench, pair.authority_id,
    ))


def activate_cue_pair(conn, cue_id):
    conn.execute("UPDATE cue_pairs SET status = 'active' WHERE cue_id = ?", (cue_id,))


def update_cue_holder(conn, cue_id, holder_bench, authority_id):
    conn.execute(
        'UPDATE cue_pairs SET holder_bench = ?, authority_id = ? WHERE cue_id = ?',
        (holder_bench, authority_id, cue_id),
    )


def find_cue_transfer(conn, request_id, parameters=None):
    row = conn.execute('SELECT * FROM cue_transfers WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    if parameters is not None:
        require_same_request(row['parameters'], parameters)
    receipt = json.loads(row['receipt']) if row['receipt'] else None
    return CueTransferRecord(row['request_id'], row['cue_id'], row['parameters'], row['status'], receipt)


def insert_cue_transfer_pending(conn, request_id, cue_id, parameters):
    conn.execute(
        "INSERT INTO cue_transfers (request_id, cue_id, parameters, status, receipt) "
        "VALUES (?, ?, ?, 'pending', NULL)",
        (request_id, cue_id, parameters),
    )


def complete_cue_transfer(conn, request_id, receipt):
    conn.execute(
        "UPDATE cue_transfers SET status = 'succeeded', receipt = ? WHERE request_id = ?",
        (dump_json(receipt), request_id),
    )


def find_peer_handover(conn, request_id, parameters=None):
    row = conn.execute('SELECT * FROM cue_peer_handovers WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    if parameters is not None:
        require_same_request(row['parameters'], parameters)
    return json.loads(row['receipt'])


def store_peer_handover(conn, request_id, cue_id, parameters, receipt):
    conn.execute(
        'INSERT INTO cue_peer_handovers VALUES (?, ?, ?, ?)',
        (request_id, cue_id, parameters, dump_json(receipt)),
    )


def require_cue_pair(conn, cue_id):
    pair = find_cue_pair(conn, cue_id)
    if pair is None:
        raise Problem(404, 'cue_not_found', 'No identification-color pair has that number.')
    return pair
