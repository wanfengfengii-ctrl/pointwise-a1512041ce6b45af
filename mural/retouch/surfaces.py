import re
from dataclasses import asdict, dataclass

from mural.retouch.marks import PaintMark
from mural.storage import Problem, require_text


@dataclass(frozen=True, slots=True)
class SurfaceSnapshot:
    piece_id: str
    bench: str
    design_revision: str
    generation: int
    editable: bool
    source_version: str | None
    marks: tuple[PaintMark, ...]

    @property
    def version(self):
        return f'{self.bench}:{self.piece_id}:{self.generation}'

    def as_dict(self):
        return {
            'piece_id': self.piece_id,
            'bench': self.bench,
            'design_revision': self.design_revision,
            'version': self.version,
            'editable': self.editable,
            'source_version': self.source_version,
            'marks': [asdict(mark) for mark in self.marks],
        }


def initialize_surface_store(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS surfaces (
            piece_id TEXT PRIMARY KEY,
            bench TEXT NOT NULL,
            design_revision TEXT NOT NULL REFERENCES designs(revision_id),
            generation INTEGER NOT NULL CHECK (generation >= 1),
            editable INTEGER NOT NULL CHECK (editable IN (0, 1)),
            source_version TEXT
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS marks (
            piece_id TEXT NOT NULL REFERENCES surfaces(piece_id),
            x TEXT NOT NULL,
            y TEXT NOT NULL,
            layer TEXT NOT NULL,
            color TEXT NOT NULL,
            mark_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY (piece_id, x, y, layer)
        )
    ''')


def require_surface_version(value, bench, piece_id):
    parts = require_text(value, 'version').split(':')
    if len(parts) != 3 or parts[:2] != [bench, piece_id] or not re.fullmatch(r'[1-9][0-9]*', parts[2]):
        raise Problem(409, 'version_scope_conflict', 'The working version belongs to a different bench or piece.')
    return value


def find_surface(conn, piece_id):
    row = conn.execute('SELECT * FROM surfaces WHERE piece_id = ?', (piece_id,)).fetchone()
    if row is None:
        return None
    rows = conn.execute('SELECT mark_id, x, y, layer, color FROM marks WHERE piece_id = ?', (piece_id,))
    marks = [PaintMark(mark['mark_id'], int(mark['x']), int(mark['y']), mark['layer'], mark['color']) for mark in rows]
    marks.sort(key=lambda mark: (mark.y, mark.x, mark.layer))
    return SurfaceSnapshot(
        piece_id, row['bench'], row['design_revision'], row['generation'],
        bool(row['editable']), row['source_version'], tuple(marks),
    )


def read_surface(conn, piece_id):
    surface = find_surface(conn, piece_id)
    if surface is None:
        raise Problem(404, 'piece_not_found', 'No working piece has that identifier at this bench.')
    return surface


def _mark_values(piece_id, mark):
    return piece_id, str(mark.x), str(mark.y), mark.layer, mark.color, mark.mark_id


def create_initial_surface(conn, bench, piece_id, design_revision, marks=(), *, source_version=None):
    if conn.execute('SELECT 1 FROM surfaces WHERE piece_id = ?', (piece_id,)).fetchone():
        raise Problem(409, 'piece_exists', 'A working piece with this identifier already exists at this bench.')
    conn.execute('INSERT INTO surfaces VALUES (?, ?, ?, 1, 1, ?)', (piece_id, bench, design_revision, source_version))
    conn.executemany('INSERT INTO marks VALUES (?, ?, ?, ?, ?, ?)', (_mark_values(piece_id, mark) for mark in marks))
    return read_surface(conn, piece_id)


def write_surface_change(conn, surface, x, y, layer, mark):
    if mark is None:
        change = conn.execute(
            'DELETE FROM marks WHERE piece_id = ? AND x = ? AND y = ? AND layer = ?',
            (surface.piece_id, str(x), str(y), layer),
        )
        if change.rowcount == 0:
            return surface.version, False
    else:
        conn.execute('''
            INSERT INTO marks VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(piece_id, x, y, layer) DO UPDATE SET
                color = excluded.color, mark_id = excluded.mark_id
        ''', _mark_values(surface.piece_id, mark))
    update = conn.execute('''
        UPDATE surfaces SET generation = generation + 1
        WHERE piece_id = ? AND generation = ? AND editable = 1
    ''', (surface.piece_id, surface.generation))
    if update.rowcount != 1:
        raise Problem(409, 'stale_version', 'The working version cannot be edited.')
    return f'{surface.bench}:{surface.piece_id}:{surface.generation + 1}', True


def close_source_surface(conn, surface):
    update = conn.execute('''
        UPDATE surfaces SET editable = 0
        WHERE piece_id = ? AND generation = ? AND editable = 1
    ''', (surface.piece_id, surface.generation))
    if update.rowcount != 1:
        raise Problem(409, 'release_conflict', 'The confirmed working version cannot be released.')
