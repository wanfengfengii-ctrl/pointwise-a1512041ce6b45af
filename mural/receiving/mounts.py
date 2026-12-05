from mural.design.revisions import accept_frozen_design
from mural.proof.records import accept_confirmed_proof
from mural.retouch.surfaces import create_initial_surface


def install_working_surface(conn, bench, package):
    design = accept_frozen_design(conn, package.design)
    return create_initial_surface(
        conn, bench, package.piece_id, design.revision_id, package.marks,
        source_version=package.source_version,
    )


def attach_confirmed_proof(conn, package):
    return accept_confirmed_proof(conn, package.confirmed_proof)
