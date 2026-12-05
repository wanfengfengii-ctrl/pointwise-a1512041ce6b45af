from dataclasses import dataclass

from mural.storage import Problem


@dataclass(frozen=True, slots=True)
class Grid:
    width: int
    height: int

    def contains(self, x, y):
        return type(x) is int and type(y) is int and 0 <= x < self.width and 0 <= y < self.height


def parse_grid(width, height):
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise Problem(422, 'invalid_grid', 'Width and height must be positive integers.')
    return Grid(width, height)


def require_cell(grid, x, y):
    if not grid.contains(x, y):
        raise Problem(422, 'invalid_cell', 'Expected integer coordinates within the frozen grid.')
