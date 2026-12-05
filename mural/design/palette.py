from dataclasses import dataclass

from mural.storage import Problem, require_id


@dataclass(frozen=True, slots=True)
class Palette:
    colors: tuple[str, ...]


def parse_palette(values):
    if not isinstance(values, list) or not values:
        raise Problem(422, 'invalid_palette', 'Supply a nonempty color list.')
    colors = tuple(require_id(value, 'color') for value in values)
    if len(set(colors)) != len(colors):
        raise Problem(422, 'invalid_palette', 'Color identifiers must be unique.')
    return Palette(colors)


def require_color(palette, color):
    if not isinstance(color, str) or color not in palette.colors:
        raise Problem(422, 'unknown_color', 'Color is absent from the frozen palette.')
    return color
