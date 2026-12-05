import json
import re
import sqlite3
from contextlib import contextmanager
from uuid import uuid4


SOURCE_BENCH = 'alpha'
DESTINATION_BENCH = 'beta'
_BUSINESS_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
_ISSUE_NUMBER = re.compile(r'[0-9a-f]{32}')


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def body(self):
        return {'error': self.code, 'message': self.message}


def dump_json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def require_fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise Problem(422, 'invalid_object', 'Expected a JSON object.')
    keys = set(value)
    if not set(required) <= keys or keys - set(required) - set(optional):
        raise Problem(422, 'invalid_fields', 'Required fields are missing or extra fields are present.')
    return value


def require_id(value, field):
    if not isinstance(value, str) or not _BUSINESS_ID.fullmatch(value):
        raise Problem(422, 'invalid_id', f'Invalid {field}.')
    return value


def require_text(value, field):
    if not isinstance(value, str) or not value:
        raise Problem(422, 'invalid_text', f'Invalid {field}.')
    return value


def issue_id(bench):
    return f'{bench}:{uuid4().hex}'


def require_issue_id(value, bench, field):
    parts = require_text(value, field).split(':')
    if len(parts) != 2 or parts[0] != bench or not _ISSUE_NUMBER.fullmatch(parts[1]):
        raise Problem(409, 'wrong_issuer', f'{field} does not belong to its issuing bench.')
    return value


def require_same_request(stored, supplied):
    if stored != supplied:
        raise Problem(409, 'request_conflict', 'This request number already has different parameters.')


@contextmanager
def transaction(path, *, write=False):
    conn = sqlite3.connect(path, isolation_level=None, timeout=8)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.close()
