import json
from dataclasses import asdict, dataclass

from mural.storage import Problem, dump_json, require_same_request


@dataclass(frozen=True, slots=True)
class DispatchReceipt:
    request_id: str
    dispatch_id: str
    dispatch: dict

    def as_dict(self):
        return asdict(self)


def initialize_dispatch_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS dispatches (
            dispatch_id TEXT PRIMARY KEY,
            piece_id TEXT NOT NULL UNIQUE REFERENCES surfaces(piece_id),
            request_id TEXT NOT NULL UNIQUE,
            parameters TEXT NOT NULL,
            original TEXT NOT NULL
        )
    ''')


def _receipt(row):
    return DispatchReceipt(row['request_id'], row['dispatch_id'], json.loads(row['original']))


def find_dispatch_receipt(conn, request_id, parameters):
    row = conn.execute('SELECT * FROM dispatches WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    require_same_request(row['parameters'], parameters)
    return _receipt(row)


def find_piece_dispatch(conn, piece_id):
    row = conn.execute('SELECT * FROM dispatches WHERE piece_id = ?', (piece_id,)).fetchone()
    return _receipt(row) if row is not None else None


def read_dispatch(conn, dispatch_id):
    row = conn.execute('SELECT * FROM dispatches WHERE dispatch_id = ?', (dispatch_id,)).fetchone()
    if row is None:
        raise Problem(404, 'dispatch_not_found', 'No local dispatch has that number.')
    return _receipt(row)


def store_dispatch(conn, piece_id, parameters, receipt):
    conn.execute('INSERT INTO dispatches VALUES (?, ?, ?, ?, ?)', (
        receipt.dispatch_id, piece_id, receipt.request_id, parameters, dump_json(receipt.dispatch),
    ))
