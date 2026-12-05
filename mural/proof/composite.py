from mural.proof.records import ProofCell


def compose_visible_cells(design, marks):
    layer_rank = {layer: index for index, layer in enumerate(design.layers)}
    visible = {}
    for mark in marks:
        coordinate = (mark.x, mark.y)
        previous = visible.get(coordinate)
        if previous is None or layer_rank[mark.layer] > layer_rank[previous.layer]:
            visible[coordinate] = mark

    cells = []
    for y in range(design.grid.height):
        for x in range(design.grid.width):
            mark = visible.get((x, y))
            color, mark_id = (mark.color, mark.mark_id) if mark is not None else (None, None)
            cells.append(ProofCell(x, y, color, mark_id))
    return tuple(cells)
