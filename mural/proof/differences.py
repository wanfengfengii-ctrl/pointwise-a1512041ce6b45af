from dataclasses import dataclass

from mural.proof.records import ProofCell
from mural.storage import Problem


@dataclass(frozen=True, slots=True)
class CellDifference:
    before: ProofCell
    after: ProofCell

    def as_dict(self):
        return {
            'x': self.after.x,
            'y': self.after.y,
            'before': self.before.appearance(),
            'after': self.after.appearance(),
        }


def compare_visible_cells(before, after):
    previous = {(cell.x, cell.y): cell for cell in before}
    current = {(cell.x, cell.y): cell for cell in after}
    if previous.keys() != current.keys():
        raise Problem(409, 'proof_grid_conflict', 'The two proof grids do not describe the same cells.')
    return tuple(
        CellDifference(previous[key], current[key])
        for key in sorted(current, key=lambda coordinate: (coordinate[1], coordinate[0]))
        if previous[key] != current[key]
    )
