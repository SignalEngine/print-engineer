"""print-engineer look <folder> --target <dir>: compares the printed assembly to a target look (a coloured GLB, OBJ or PLY).
<dir>/target.json: {"mesh": "target.glb", "rotate_deg": [90, 0, 0], "palette": {"white": [240, 240, 240]},
"parts": {"body.stl": "white"}, "views": {"left": 0}, "register": "xyz"}. "views" weights the total (missing = 1);
"register" "z" (default) scales by height only, "xyz" scales each axis to the parts' extent. The target is rotated (XYZ degrees, about its bbox centre), scaled so its height equals the
assembly height, and moved onto the assembly (bbox only, no ICP). Both are drawn flat (no lighting) from six fixed
orthographic views on one shared pixel grid. Writes <folder>/look-target/<view>.png (green = target only, red = parts only,
yellow = both, magenta = both but a different measured colour label) and scores.json. Exit 2 on bad input."""
import json
import math
import os
import shutil
import sys
import tempfile

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage

from print_engineer import check, guide, hold, jobs, owned

W_SIL, W_COLOUR, W_EDGE, EDGE_MM_FULL = 0.4, 0.4, 0.2, 5.0
RASTER, PAD, DEPTH_JUMP_PX, EDGE_NORMAL_DEG = 256, 0.05, 2.0, 30.0
OTHER = -1
OVERLAY = {"target": (0, 170, 0), "parts": (220, 30, 30), "both": (230, 200, 0), "differ": (200, 0, 200)}
_SIDES = {"front": ((0, 1, 0), (0, 0, 1)), "back": ((0, -1, 0), (0, 0, 1)), "left": ((1, 0, 0), (0, 0, 1)),
          "right": ((-1, 0, 0), (0, 0, 1)), "top": ((0, 0, -1), (0, 1, 0)),
          "iso": (tuple(np.array((1.0, 1.0, -1.0)) / np.sqrt(3)), None)}
_RIGHT = {"front": (1, 0, 0), "back": (-1, 0, 0), "left": (0, -1, 0), "right": (0, 1, 0), "top": (1, 0, 0)}


class TargetError(Exception):
    """One line for stderr: look target: <what>."""


def views():
    """{name: (d, r, u)}: ray direction, image right, image up. r = cross(d, u); the five axis views are asserted."""
    out = {}
    for name, (d, u) in _SIDES.items():
        d = np.array(d, float)
        if u is None:
            z = np.array((0.0, 0, 1))
            u = z - (z @ d) * d
            u /= np.linalg.norm(u)
        u = np.array(u, float)
        r = np.cross(d, u)
        assert name == "iso" or np.allclose(r, _RIGHT[name]), name
        out[name] = (d, r, u)
    return out


# ---- reading the target folder -------------------------------------------------------------------------------------

def read_spec(target_dir):
    if not os.path.isdir(target_dir):
        raise TargetError(f"{target_dir}: not a folder")
    path = os.path.join(target_dir, "target.json")
    try:
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)
    except FileNotFoundError:
        raise TargetError("target.json: missing") from None
    except (OSError, ValueError) as e:
        raise TargetError(f"target.json: not valid JSON ({type(e).__name__})") from None
    if not isinstance(spec, dict):
        raise TargetError("target.json: must be an object")
    return spec


def _spec(target_dir, spec=None):
    if spec is None:
        spec = read_spec(target_dir)
    m = spec.get("mesh")
    if not isinstance(m, str) or os.path.isabs(m) or os.path.normpath(m).split(os.sep)[0] in ("..", "") or ":" in m:
        raise TargetError('target.json: "mesh" must be a file name inside the target folder')
    pal = spec.get("palette")
    if not (isinstance(pal, dict) and pal):
        raise TargetError('target.json: "palette" must be a non-empty object of name -> [r, g, b]')
    for n, c in pal.items():
        if not (isinstance(c, list) and len(c) == 3 and all(type(v) in (int, float) and 0 <= v <= 255 for v in c)):
            raise TargetError(f'target.json: palette "{n}" must be [r, g, b] with each 0 to 255')
    if not isinstance(spec.get("parts"), dict):
        raise TargetError('target.json: "parts" must be an object of part -> palette name')
    rot = spec.get("rotate_deg", [0, 0, 0])
    if not (isinstance(rot, list) and len(rot) == 3 and all(type(v) in (int, float) and math.isfinite(v) for v in rot)):
        raise TargetError('target.json: "rotate_deg" must be three finite numbers')
    reg = spec.get("register", "z")
    if not (isinstance(reg, str) and reg in ("z", "xyz")):
        raise TargetError('target.json: "register" must be "z" or "xyz"')
    if "views" in spec:
        w = spec["views"]
        if not isinstance(w, dict):
            raise TargetError('target.json: "views" must be an object of view name -> weight')
        for n, v in w.items():
            if n not in views():
                raise TargetError(f'target.json: "views" has unknown view "{n}"')
            if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise TargetError(f'target.json: view "{n}" weight must be a finite number, 0 or more')
        if not any(w.get(n, 1.0) > 0 for n in views()):
            raise TargetError('target.json: "views" gives every view weight 0')
    for part, name in spec["parts"].items():
        if name not in pal:
            raise TargetError(f'target.json: part {part} uses "{name}", which is not in the palette')
    return spec


def _projections(target_dir, mapping):
    if not isinstance(mapping, dict) or not mapping:
        raise TargetError('target.json: "projections" must be a non-empty object of view name -> PNG path')
    root = os.path.realpath(target_dir)
    images = {}
    for name, rel in mapping.items():
        if name not in _SIDES:
            raise TargetError(f'target.json: "projections" has unknown view "{name}"')
        what = f'projection "{name}"'
        if not isinstance(rel, str) or not rel or os.path.isabs(rel) or ":" in rel or "\0" in rel:
            raise TargetError(f"{what}: enter a relative PNG path inside the target folder")
        path = os.path.realpath(os.path.join(root, rel))
        if os.path.normpath(rel).split(os.sep)[0] == ".." or not owned._within(path, root):
            raise TargetError(f"{what}: PNG must stay inside the target folder")
        if not os.path.isfile(path):
            raise TargetError(f"{what}: {rel} is missing or is not a file")
        try:
            with Image.open(path) as image:
                if image.format != "PNG" or image.mode != "RGBA":
                    raise TargetError(f"{what}: {rel} must be an RGBA PNG")
                if max(image.size) > 4096:
                    raise TargetError(f"{what}: {rel} exceeds 4096 pixels on an axis")
                bounds = image.getchannel("A").point([0] * 128 + [255] * 128).getbbox()
                if bounds is None:
                    raise TargetError(f"{what}: {rel} has no pixels with alpha at least 128")
                images[name] = image.crop(bounds)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
            raise TargetError(f"{what}: cannot read {rel} ({type(e).__name__})") from None
    return images


def _face_rgb(g):
    """(F, 3) colour per face: face colours as stored, a plain material colour on every face, else vertex colours averaged."""
    if g.visual.kind == "face":
        return np.asarray(g.visual.face_colors, float)[:, :3]
    vc = np.asarray((g.visual.to_color() if g.visual.kind == "texture" else g.visual).vertex_colors, float)
    if vc.ndim == 1:                                          # material colour, no texture image
        return np.tile(vc[:3], (len(g.faces), 1))
    return vc[:, :3][g.faces].mean(axis=1)


def load_target(target_dir, spec):
    """-> (Trimesh, face labels int array). Node transforms applied, rotated by rotate_deg, labels = nearest palette name."""
    path = os.path.join(target_dir, spec["mesh"])
    if not os.path.isfile(path):
        raise TargetError(f"{spec['mesh']}: missing")
    try:
        scene = trimesh.load(path, force="scene")
        pieces = [g for g in scene.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
    except Exception as e:
        raise TargetError(f"{spec['mesh']}: cannot be read ({type(e).__name__})") from None
    if not pieces:
        raise TargetError(f"{spec['mesh']}: has no faces")
    names = list(spec["palette"])
    palette = np.array([spec["palette"][n] for n in names], float)
    verts, faces, labels, at = [], [], [], 0
    for g in pieces:
        if isinstance(g.visual, trimesh.visual.ColorVisuals) and not g.visual.defined:
            labels.append(np.zeros(len(g.faces), int))          # no colours: the first palette name
        else:
            try:
                fc = _face_rgb(g)
            except Exception as e:
                raise TargetError(f"{spec['mesh']}: colours cannot be read ({type(e).__name__})") from None
            labels.append(np.argmin(((fc[:, None, :] - palette[None]) ** 2).sum(-1), axis=1))
        verts.append(np.asarray(g.vertices, float))
        faces.append(np.asarray(g.faces) + at)
        at += len(g.vertices)
    mesh = trimesh.Trimesh(np.vstack(verts), np.vstack(faces), process=False)
    rot = spec.get("rotate_deg", [0, 0, 0])
    c = mesh.bounds.mean(axis=0)
    turn = np.eye(4)
    for axis, deg in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), rot, strict=True):
        turn = trimesh.transformations.rotation_matrix(np.radians(deg), axis, c) @ turn
    mesh.apply_transform(turn)
    return mesh, np.concatenate(labels)


def assembly(folder, spec):
    """-> (Trimesh of every mesh in the assembly, face labels). Printed parts take their palette index, others OTHER."""
    solids = hold._read(folder)[0]
    stock = set(jobs.stock(folder))
    meshes = {p: guide._mesh(folder, p, s) for p, s in solids.items()}
    printed = check._read_json(folder, "print.json")["parts"]
    names = list(spec["palette"])
    verts, faces, labels, at = [], [], [], 0
    for part, m in meshes.items():
        if part in stock or part.startswith("bought:"):
            lab = OTHER
        elif part in printed:
            if part not in spec["parts"]:
                raise TargetError(f"printed part {part} is not in target.json parts")
            lab = names.index(spec["parts"][part])
        else:
            lab = OTHER
        verts.append(np.asarray(m.vertices, float))
        faces.append(np.asarray(m.faces) + at)
        labels.append(np.full(len(m.faces), lab))
        at += len(m.vertices)
    return trimesh.Trimesh(np.vstack(verts), np.vstack(faces), process=False), np.concatenate(labels)


def register(target_mesh, parts_meshes, mode="z"):
    """Scale the target so its height (z) equals the assembly height ("xyz": each axis to the parts' extent, about the
    target bbox centre), match the x and y centres and min z. -> (mesh, info). shortcut: bbox registration only, no ICP; upgrade if real targets come in tilted."""
    t, p = target_mesh.bounds, parts_meshes.bounds
    h = t[1][2] - t[0][2]
    if h <= 0:
        raise TargetError("the target mesh has no height")
    s = (p[1][2] - p[0][2]) / h
    mesh = target_mesh.copy()
    scales = None
    if mode == "xyz":
        ext = t[1] - t[0]
        if (ext < 1e-9).any():
            raise TargetError("the target mesh has no extent along " + ", ".join("xyz"[i] for i in range(3) if ext[i] < 1e-9))
        scales = (p[1] - p[0]) / ext
        centre = t.mean(axis=0)
        m = np.eye(4)
        m[:3, :3] = np.diag(scales)
        m[:3, 3] = centre - scales * centre
        mesh.apply_transform(m)
    else:
        mesh.apply_scale(s)
    t = mesh.bounds
    move = np.array([(p[0][0] + p[1][0]) / 2 - (t[0][0] + t[1][0]) / 2, (p[0][1] + p[1][1]) / 2 - (t[0][1] + t[1][1]) / 2,
                     p[0][2] - t[0][2]])
    mesh.apply_translation(move)
    return mesh, {"scale": float(s), "scales": None if scales is None else [float(v) for v in scales], "target_mm": [float(v) for v in mesh.extents],
                  "parts_mm": [float(v) for v in parts_meshes.extents]}


# ---- rasters and scores --------------------------------------------------------------------------------------------

def raster(mesh, labels, window, d, r, u):
    """One ray per pixel centre. -> dict of hit (H,W) bool, label int, depth mm, normal (H,W,3)."""
    (r0, r1, u0, u1, d0), px, diag = window
    nx, ny = max(1, int(np.ceil((r1 - r0) / px))), max(1, int(np.ceil((u1 - u0) / px)))
    cr = r0 + (np.arange(nx) + 0.5) * px
    cu = u1 - (np.arange(ny) + 0.5) * px
    pts = cr[None, :, None] * r + cu[:, None, None] * u + d0 * d
    origins = (pts - d * 2 * diag).reshape(-1, 3)
    idx = mesh.ray.intersects_first(origins, np.tile(d, (len(origins), 1)))
    hit = idx >= 0
    safe = np.where(hit, idx, 0)
    n = np.asarray(mesh.face_normals)[safe]
    n = n * -np.sign(np.einsum("ij,j->i", n, d) + 1e-12)[:, None]          # face the camera
    tri0 = np.asarray(mesh.vertices)[np.asarray(mesh.faces)[safe, 0]]
    nd = np.einsum("ij,j->i", np.asarray(mesh.face_normals)[safe], d)
    t = np.einsum("ij,ij->i", np.asarray(mesh.face_normals)[safe], tri0 - origins) / np.where(abs(nd) < 1e-12, 1, nd)
    shape = (ny, nx)
    return {"hit": hit.reshape(shape), "label": np.where(hit, labels[safe], OTHER).reshape(shape),
            "depth": np.where(hit, t, 0.0).reshape(shape), "normal": n.reshape(ny, nx, 3), "px": px, "diag": diag}


def edges(R, labels=None, known=None):
    """Edge pixels: silhouette boundary, depth jump > 2 px, normal angle > 30 deg, or label change, to a 4-neighbour.
    `labels` replaces the raster's own; a label change counts only where both pixels are `known` (None = everywhere)."""
    hit, lab, dep, nor, px = R["hit"], R["label"], R["depth"], R["normal"], R["px"]
    lab = lab if labels is None else labels
    known = np.ones_like(hit) if known is None else known
    e = np.zeros_like(hit)
    cos = np.cos(np.radians(EDGE_NORMAL_DEG))
    for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
        o_hit = np.roll(hit, shift, axis)
        o_lab, o_dep, o_nor = np.roll(lab, shift, axis), np.roll(dep, shift, axis), np.roll(nor, shift, axis)
        edge_of_image = np.zeros_like(hit)
        sl = [slice(None)] * 2
        sl[axis] = slice(0, 1) if shift == 1 else slice(-1, None)
        edge_of_image[tuple(sl)] = True                     # np.roll wraps: the first or last row has no such neighbour
        o_hit = np.where(edge_of_image, False, o_hit)
        both = hit & o_hit
        e |= hit & ~o_hit
        e |= both & (abs(dep - o_dep) > DEPTH_JUMP_PX * px)
        e |= both & (np.einsum("ijk,ijk->ij", nor, o_nor) < cos)
        e |= both & known & np.roll(known, shift, axis) & (lab != o_lab)
    return e


def edge_mm(Rt, Rp, projected_labels=None, known=None):
    et, ep = edges(Rt, projected_labels, known), edges(Rp, None, known)
    if not et.any() and not ep.any():
        return 0.0
    if not et.any() or not ep.any():
        return float(Rt["diag"])
    to_p = ndimage.distance_transform_edt(~ep)
    to_t = ndimage.distance_transform_edt(~et)
    return float((to_p[et].mean() + to_t[ep].mean()) / 2 * Rt["px"])


def iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else 1.0


def _project(Rt, image, palette, name):
    hit = Rt["hit"]
    y, x = np.nonzero(hit)
    if not y.size:
        raise TargetError(f'projection "{name}": the target has no visible pixels')
    top, bottom, left, right = y.min(), y.max() + 1, x.min(), x.max() + 1
    region = np.s_[top:bottom, left:right]
    rgba = np.asarray(image.resize((right - left, bottom - top), Image.Resampling.NEAREST))
    known = np.zeros_like(hit)
    known[region] = hit[region] & (rgba[:, :, 3] >= 128)
    if not known.any():
        raise TargetError(f'projection "{name}": no pixels with alpha at least 128 land on the target')
    rgb = rgba[:, :, :3][known[region]].astype(float)
    labels = Rt["label"].copy()
    labels[known] = np.argmin(((rgb[:, None] - palette) ** 2).sum(axis=2), axis=1)
    return labels, known


def _colour_iou(t_hit, t_labels, p_hit, p_labels, names):
    scores = []
    for i in range(len(names)):
        t = t_hit & (t_labels == i)
        p = p_hit & (p_labels == i)
        if t.any() or p.any():
            scores.append(iou(t, p))
    return float(np.mean(scores)) if scores else 1.0


def score_view(Rt, Rp, names, projected_labels=None, known=None):
    sil = iou(Rt["hit"], Rp["hit"])
    em = edge_mm(Rt, Rp, projected_labels, known)
    if known is None:
        col = _colour_iou(Rt["hit"], Rt["label"], Rp["hit"], Rp["label"], names)
    elif known.any():
        col = _colour_iou(Rt["hit"] & known, projected_labels, Rp["hit"] & known, Rp["label"], names)
    else:
        geometric = W_SIL * sil + W_EDGE * max(0.0, 1 - em / EDGE_MM_FULL)
        return {"silhouette": sil, "colour": None, "edge_mm": em, "score": geometric / (W_SIL + W_EDGE)}
    return {"silhouette": sil, "colour": col, "edge_mm": em,
            "score": W_SIL * sil + W_COLOUR * col + W_EDGE * max(0.0, 1 - em / EDGE_MM_FULL)}


def overlay(Rt, Rp, path, projected_labels=None, known=None):
    img = np.full(Rt["hit"].shape + (3,), 255, np.uint8)
    t, p = Rt["hit"], Rp["hit"]
    img[t & ~p] = OVERLAY["target"]
    img[p & ~t] = OVERLAY["parts"]
    img[t & p] = OVERLAY["both"]
    compared = t & p if known is None else t & p & known
    labels = Rt["label"] if projected_labels is None else projected_labels
    img[compared & (labels != Rp["label"])] = OVERLAY["differ"]
    Image.fromarray(img).resize((img.shape[1] * 2, img.shape[0] * 2), Image.NEAREST).save(path)


def windows(box_a, box_b):
    """One shared window per view: union of both bboxes projected on the view plane, padded 5 %."""
    corners = np.array([[x, y, z] for box in (box_a, box_b) for x in box[:, 0] for y in box[:, 1] for z in box[:, 2]])
    diag = float(np.linalg.norm(corners.max(0) - corners.min(0)))
    centre = corners.mean(0)
    out = {}
    for name, (d, r, u) in views().items():
        pr, pu = corners @ r, corners @ u
        wr, wu = (pr.max() - pr.min()) * PAD, (pu.max() - pu.min()) * PAD
        r0, r1, u0, u1 = pr.min() - wr, pr.max() + wr, pu.min() - wu, pu.max() + wu
        out[name] = ((r0, r1, u0, u1, float(centre @ d)), max(r1 - r0, u1 - u0) / RASTER, diag)
    return out


def score(folder, target_mesh, target_labels, parts_mesh, parts_labels, names, opts=None):
    """Registers, draws and scores; writes <folder>/look-target/. Returns the lines to print.
    opts: {"register": "z"|"xyz", "views": {view: weight} or None} from target.json."""
    opts = opts or {}
    mode = opts.get("register", "z")
    mesh, info = register(target_mesh, parts_mesh, mode) if mode != "z" else register(target_mesh, parts_mesh)
    tm, pm = mesh.bounds, parts_mesh.bounds
    how = (f"register xyz, scale x {info['scales'][0]:.3f} y {info['scales'][1]:.3f} z {info['scales'][2]:.3f}"
           if info.get("scales") else f"scale {info['scale']:.4g}")
    lines = [f"LOOK TARGET registered: {how}, bbox target "
             f"{'x'.join(f'{v:.1f}' for v in info['target_mm'])} mm vs parts {'x'.join(f'{v:.1f}' for v in info['parts_mm'])} mm"]
    final = os.path.join(folder, "look-target")
    try:
        owned.check(final, "look", "look-target")
    except owned.NotOwned as e:
        raise TargetError(str(e)) from None
    out = tempfile.mkdtemp(dir=folder, prefix=".look-target-")      # drawn here, swapped in last; any error removes only this
    try:
        data = _draw(out, mesh, info, tm, pm, target_labels, parts_mesh, parts_labels, names, opts, lines)
        owned.write(out, "look")
        owned.replace(final, "look", "look-target", out)
    except owned.NotOwned as e:
        shutil.rmtree(out, ignore_errors=True)
        raise TargetError(str(e)) from None
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return lines, data


def _draw(out, mesh, info, tm, pm, target_labels, parts_mesh, parts_labels, names, opts, lines):
    per = {}
    projections = opts.get("projections")
    palette = opts.get("palette")
    for name, (d, r, u) in views().items():
        win = windows(tm, pm)[name]
        Rt, Rp = raster(mesh, target_labels, win, d, r, u), raster(parts_mesh, parts_labels, win, d, r, u)
        labels, known = None, None
        if projections is not None:
            labels, known = (_project(Rt, projections[name], palette, name) if name in projections
                             else (Rt["label"], np.zeros_like(Rt["hit"])))
        s = per[name] = score_view(Rt, Rp, names, labels, known)
        if projections is not None:
            counts = np.bincount(labels[known], minlength=len(names))
            s.update(colour_source="projection" if name in projections else "unmeasured",
                     colour_coverage=float(known.sum() / Rt["hit"].sum()) if name in projections else 0.0,
                     colour_pixels={label: int(count) for label, count in zip(names, counts, strict=True)})
        overlay(Rt, Rp, os.path.join(out, f"{name}.png"), labels, known)
        colour = "n/a" if s["colour"] is None else f"{s['colour']:.4f}"
        lines.append(f"LOOK TARGET {name}: silhouette {s['silhouette']:.4f} colour {colour} "
                     f"edge {s['edge_mm']:.2f} mm score {s['score']:.4f}")
    given = opts.get("views")
    weights = {n: float(given.get(n, 1.0)) if given is not None else 1.0 for n in per}
    top = max(weights.values())                       # divide by the max first: 1e308 weights must not overflow the sum
    total = float(sum(weights[n] / top * per[n]["score"] for n in per) / sum(w / top for w in weights.values()))
    lines.append(f"LOOK TARGET total: {total:.4f}")
    reg = {"scale": info["scale"], "target_mm": info["target_mm"], "parts_mm": info["parts_mm"]}
    if info.get("scales"):
        reg.update(mode="xyz", scales=info["scales"])
    data = {"views": {n: {k: round(v, 4) if isinstance(v, float) else v for k, v in s.items()} for n, s in per.items()},
            "total": round(total, 4),
            "registration": json.loads(json.dumps(reg), parse_float=lambda v: round(float(v), 4))}
    if given is not None:
        data["weights"] = weights
    with open(os.path.join(out, "scores.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


def prepare(folder, target_dir, spec=None):
    """Reads and checks everything before any drawing. -> state for run(). Raises TargetError."""
    spec = _spec(target_dir, spec)
    opts = {"register": spec.get("register", "z"), "views": spec.get("views")}
    if "projections" in spec:
        opts.update(projections=_projections(target_dir, spec["projections"]),
                    palette=np.array(list(spec["palette"].values()), float))
    target_mesh, target_labels = load_target(target_dir, spec)
    parts_mesh, parts_labels = assembly(folder, spec)
    return target_mesh, target_labels, parts_mesh, parts_labels, list(spec["palette"]), opts


def run(folder, state):
    """Scores and prints. Exit code. A failure leaves the old look-target/ alone and removes only its own temp folder."""
    try:
        lines, _ = score(folder, *state)
    except Exception as e:
        print(f"look target: {e if isinstance(e, TargetError) else f'{type(e).__name__}: {e}'}".splitlines()[0],
              file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0
