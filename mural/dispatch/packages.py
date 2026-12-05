from mural.design.revisions import read_design_revision
from mural.dispatch.codec import DispatchPackage
from mural.storage import issue_id


def build_dispatch_package(conn, surface, proof, destination_bench, cue=None):
    design = read_design_revision(conn, surface.design_revision)
    return DispatchPackage(
        issue_id(surface.bench), surface.piece_id, surface.bench, destination_bench,
        surface.version, design, surface.marks, proof, cue,
    )
