import json
from dataclasses import asdict, dataclass

from mural.storage import dump_json, issue_id, require_same_request


@dataclass(frozen=True, slots=True)
class RejectionReceipt:
    rejection_id: str
    request_id: str
    error: str
    message: str

    def as_dict(self):
        return asdict(self)


def initialize_rejection_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS rejections (
            request_id TEXT PRIMARY KEY,
            parameters TEXT NOT NULL,
            receipt TEXT NOT NULL
        )
    ''')


def find_rejection_receipt(conn, request_id, parameters):
    row = conn.execute('SELECT * FROM rejections WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    require_same_request(row['parameters'], parameters)
    return RejectionReceipt(**json.loads(row['receipt']))


def store_rejection(conn, bench, request_id, parameters, error):
    receipt = RejectionReceipt(issue_id(bench), request_id, error.code, error.message)
    conn.execute('INSERT INTO rejections VALUES (?, ?, ?)', (request_id, parameters, dump_json(receipt.as_dict())))
    return receipt
