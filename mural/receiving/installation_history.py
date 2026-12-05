import json
from dataclasses import asdict, dataclass

from mural.storage import dump_json, require_same_request


@dataclass(frozen=True, slots=True)
class InstallationReceipt:
    installation_id: str
    request_id: str
    dispatch_id: str
    piece_id: str
    bench: str
    slot: str
    source_version: str
    initial_version: str

    def as_dict(self):
        return asdict(self)


def initialize_installation_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS installations (
            dispatch_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            slot TEXT NOT NULL UNIQUE,
            piece_id TEXT NOT NULL UNIQUE REFERENCES surfaces(piece_id),
            parameters TEXT NOT NULL,
            receipt TEXT NOT NULL
        )
    ''')


def _receipt(row):
    return InstallationReceipt(**json.loads(row['receipt'])) if row is not None else None


def find_installation_receipt(conn, request_id, parameters):
    row = conn.execute('SELECT * FROM installations WHERE request_id = ?', (request_id,)).fetchone()
    if row is not None:
        require_same_request(row['parameters'], parameters)
    return _receipt(row)


def find_installation_by_dispatch(conn, dispatch_id):
    row = conn.execute('SELECT * FROM installations WHERE dispatch_id = ?', (dispatch_id,)).fetchone()
    return _receipt(row)


def find_installation_by_slot(conn, slot):
    row = conn.execute('SELECT * FROM installations WHERE slot = ?', (slot,)).fetchone()
    return _receipt(row)


def store_installation(conn, parameters, receipt):
    conn.execute('INSERT INTO installations VALUES (?, ?, ?, ?, ?, ?)', (
        receipt.dispatch_id, receipt.request_id, receipt.slot, receipt.piece_id,
        parameters, dump_json(receipt.as_dict()),
    ))
