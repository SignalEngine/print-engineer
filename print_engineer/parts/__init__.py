"""Joint library. Each module: build(params) -> {"solids": {name: mesh}, "cutter": mesh, "mates": [mates.json rows],
"assembly": [assembly.json steps], "fixed": [ids], "glued": [[a, b]]}; a cut part adds "stock": {name: {"diameter": mm}};
a screw join adds "clearance_cutter": mesh (cut it from the head part; "cutter" is for the thread part).
"mates", "assembly", "fixed" and "glued" go straight into mates.json and
assembly.json, so check.py tests the joint as it stands. Gaps come from fits.gap(), or from a required parameter where
no gap is proven yet."""
import trimesh



def mesh(solid):
    m = solid.to_mesh()
    return trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts)


def settings(defaults, params):
    unknown = sorted(set(params) - set(defaults))
    if unknown:
        raise ValueError(f"unknown parameter: {', '.join(unknown)} (known: {', '.join(defaults)})")
    return {**defaults, **params}
