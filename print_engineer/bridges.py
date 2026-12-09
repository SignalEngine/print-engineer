"""Two-end bridge spans of a part in its print pose (z up, resting on z 0).
Unsupported = face normal z < DOWN_NZ, centre z > 0.05, and no material of the part within 0.25 mm straight below it."""
import numpy as np
import shapely
import trimesh
from shapely.ops import unary_union

BELOW = (0.05, 0.15, 0.25)
DOWN_NZ = -0.7072     # strictly steeper than a 45-deg face (normal z of a 45-deg cone is -0.7071; -0.7 would flag it)


def _section(m, z, cache):
    k = round(z, 3)
    if k not in cache:
        s = m.section(plane_origin=[0, 0, k], plane_normal=[0, 0, 1])
        if s is None:
            cache[k] = shapely.Polygon()
        else:
            p2, T = s.to_2D(to_2D=np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -k], [0, 0, 0, 1]], float))
            cache[k] = unary_union(p2.polygons_full) if p2.polygons_full else shapely.Polygon()
    return cache[k]


def unsupported(m, size=0.4):
    """-> (points Nx3, areas N) of the unsupported sub-faces of one object mesh."""
    fi = np.where((m.face_normals[:, 2] < DOWN_NZ) & (m.triangles_center[:, 2] > 0.05))[0]
    if not len(fi):
        return np.zeros((0, 3)), np.zeros(0)
    v, f = trimesh.remesh.subdivide_to_size(m.vertices, m.faces[fi], size)
    sm = trimesh.Trimesh(v, f, process=False)
    P, A = sm.triangles_center, sm.area_faces
    sup = np.zeros(len(P), bool)
    cache = {}
    for zq in np.unique(np.round(P[:, 2], 2)):
        idx = np.where(np.round(P[:, 2], 2) == zq)[0]
        for d in BELOW:
            poly = _section(m, float(np.round(P[idx[0], 2], 3)) - d, cache)
            if not poly.is_empty:
                sup[idx] |= shapely.contains_xy(poly, P[idx, 0], P[idx, 1])
    return P[~sup], A[~sup]


def dist_to_support(m, pts):
    """in-plane distance from each unsupported point to the nearest solid of the object 0.2 mm below its plane."""
    cache, out = {}, np.zeros(len(pts))
    zs = np.round(pts[:, 2], 2)
    for zq in np.unique(zs):
        idx = np.where(zs == zq)[0]
        poly = _section(m, float(zq) - 0.2, cache)
        out[idx] = shapely.distance(poly, shapely.points(pts[idx, 0], pts[idx, 1])) if not poly.is_empty else 99.0
    return out


def clusters(P, A, link=0.75):
    """connected clusters of unsupported sub-face centres (radius `link`) -> list of index arrays."""
    from scipy.spatial import cKDTree
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    if not len(P):
        return []
    # pairs as one array: a sorted Python set of pairs ran a large part out of memory
    pr = cKDTree(P).query_pairs(link, output_type="ndarray")
    g = coo_matrix((np.ones(len(pr), bool), (pr[:, 0], pr[:, 1])), shape=(len(P), len(P)))
    _, lab = connected_components(g, directed=False)
    return [np.where(lab == k)[0] for k in np.unique(lab)]


def bridge_span(m, pts, support_tol=0.3, end=0.45):
    """two-end bridge test: along one of the two principal axes of the cluster, BOTH extreme ends (within `end` mm)
    have material within `support_tol` below (in plane, 0.2 mm down). -> span (mm) or None for a cantilever."""
    d = dist_to_support(m, pts)
    xy = pts[:, :2] - pts[:, :2].mean(0)
    best = None
    if len(pts) >= 3:
        w, v = np.linalg.eigh(np.cov(xy.T) + 1e-12 * np.eye(2))
        axes = [v[:, 0], v[:, 1]]
    else:
        axes = [np.array([1.0, 0.0]), np.array([0.0, 1.0])]
    for ax in axes:
        u = xy @ ax
        lo, hi = u <= u.min() + end, u >= u.max() - end
        if (d[lo] <= support_tol).mean() >= 0.5 and (d[hi] <= support_tol).mean() >= 0.5:     # most of each END edge sits on material
            span = float(u.max() - u.min())
            best = span if best is None else min(best, span)
    return best


def spans(mesh):
    """One entry per unsupported cluster: its bridge span (mm), or None when bridge_span cannot read it as a two-end
    bridge (a cantilever, a roof on posts). Callers must not drop the None entries (review-gate P1)."""
    P, A = unsupported(mesh)
    return [bridge_span(mesh, P[c]) for c in clusters(P, A)]
