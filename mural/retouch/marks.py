import re
from dataclasses import dataclass
from uuid import uuid4

from mural.storage import Problem, require_id, require_text


@dataclass(frozen=True, slots=True)
class PaintMark:
    mark_id: str
    x: int
    y: int
    layer: str
    color: str


def create_mark(piece_id, bench, x, y, layer, color):
    return PaintMark(f'{piece_id}:{bench}:{uuid4().hex}', x, y, layer, color)


def require_mark_piece(mark_id, piece_id, bench=None):
    parts = require_text(mark_id, 'mark_id').split(':')
    if len(parts) != 3 or parts[0] != piece_id or not re.fullmatch(r'[0-9a-f]{32}', parts[2]):
        raise Problem(409, 'mark_piece_conflict', 'A paint mark must belong to the declared piece.')
    require_id(parts[1], 'mark issuing bench')
    if bench is not None and parts[1] != bench:
        raise Problem(409, 'mark_bench_conflict', 'The mark has a different issuing bench.')
    return mark_id
