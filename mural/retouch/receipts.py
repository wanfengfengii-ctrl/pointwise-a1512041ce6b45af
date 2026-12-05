import json
from dataclasses import asdict, dataclass

from mural.storage import dump_json, require_same_request


@dataclass(frozen=True, slots=True)
class StrokeReceipt:
    stroke_id: str
    request_id: str
    piece_id: str
    version: str
    mark_id: str | None
    changed: bool

    def as_dict(self):
        return asdict(self)


def initialize_stroke_receipts(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS stroke_receipts (
            request_id TEXT PRIMARY KEY,
            parameters TEXT NOT NULL,
            receipt TEXT NOT NULL
        )
    ''')


def find_stroke_receipt(conn, request_id, parameters):
    row = conn.execute('SELECT * FROM stroke_receipts WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    require_same_request(row['parameters'], parameters)
    return StrokeReceipt(**json.loads(row['receipt']))


def store_stroke_receipt(conn, parameters, receipt):
    conn.execute('INSERT INTO stroke_receipts VALUES (?, ?, ?)', (
        receipt.request_id, parameters, dump_json(receipt.as_dict()),
    ))
