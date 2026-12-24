"""One viewer file (.glb) of an eng folder, with the motion the checks judged. glb() writes it, link() serves it.
Clips: "pull out: <part>" per moving body (sweep.py's body rule, axis, sign, travel) and "assembly" (hold.py's step
order, each part flying in against its step's "down"; the last step from +z; none for a one-step assembly). Parts are
nodes named by their id.
Env for link(): CAD_BIN (default "cad" on PATH), VIEWER_PUBLIC_URL (its scheme, host and port replace cad's)."""
import json
import os
import struct
import subprocess
import sys
import urllib.parse

import numpy as np
import trimesh

from print_engineer import check, hold, report, sweep

MAX_TRIANGLES = 950_000
KEY_S = 0.1
PULL_S = (1.5, 2.5, 4.0)            # out by, held until, back by
STEP_S, FLY_S, END_S = 1.2, 1.0, 1.5
FLY_SIZES = 1.5                     # start distance, in largest sides of the whole assembly
ROOT = "z-up mm"


def _ease(x):
    return x * x * (3 - 2 * x)


def _times(start, end):
    return np.linspace(start, end, round((end - start) / KEY_S) + 1)


def _pulls(solids, a, checks, others=()):
    """[(name, duration, [(part, path, times, values, interpolation)])] per moving body. `others`: folder STLs no
    step adds, which join bodies in the sweep (a snap chain through one) though they are not shown."""
    body = sweep.bodies(list(solids) + list(others), a, checks)
    out, back, end = PULL_S
    times = _times(0, end)
    ease = _ease(np.clip(np.minimum(times / out, (end - times) / (end - back)), 0, 1))
    clips, done = [], set()
    for part in sorted(a["motion"]):
        if part in done:
            continue
        done |= body[part]
        motion = a["motion"][part]
        full = np.array(hold.DIRS["+" + motion["axis"]], float) * motion.get("sign", 1) * motion["travel"]
        values = np.outer(ease, full)
        clips.append((f"pull out: {part}", end,
                      [(p, "translation", times, values, "LINEAR") for p in solids if p in body[part]]))
    return clips


def _assembly(steps, size):
    channels = []
    for i, (ids, down) in enumerate(steps[1:], 1):
        start = i * STEP_S
        times = _times(start, start + FLY_S)
        away = -np.array(hold.DIRS[down], float) if down else np.array([0.0, 0.0, 1.0])
        values = np.outer(1 - _ease((times - start) / FLY_S), away * FLY_SIZES * size)
        for part in ids:
            channels += [(part, "scale", np.array([0, start]), np.array([[0, 0, 0], [1, 1, 1]]), "STEP"),
                         (part, "translation", times, values, "LINEAR")]
    return ("assembly", len(steps) * STEP_S + END_S, channels)


def _animate(glb_bytes, clips):
    """trimesh writes no animations: splice them into the GLB's JSON and BIN chunks."""
    length = struct.unpack_from("<I", glb_bytes, 12)[0]
    doc = json.loads(glb_bytes[20:20 + length])
    size = struct.unpack_from("<I", glb_bytes, 20 + length)[0]
    binary = bytearray(glb_bytes[28 + length:28 + length + size])
    nodes = {n.get("name"): i for i, n in enumerate(doc["nodes"])}
    # glTF is Y-up metres; parts are Z-up mm. One root turns and scales them, as the cad viewer's own export does,
    # so the parts' channels stay in Z-up mm.
    scene = doc["scenes"][doc.get("scene", 0)]
    doc["nodes"].append({"name": ROOT, "rotation": [-0.5 ** 0.5, 0, 0, 0.5 ** 0.5], "scale": [0.001] * 3,
                         "children": scene["nodes"]})
    scene["nodes"] = [len(doc["nodes"]) - 1]

    def add(array, kind, bounds=False):
        data = np.asarray(array, "<f4")
        binary.extend(bytes(-len(binary) % 4))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": data.nbytes})
        binary.extend(data.tobytes())
        accessor = {"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126, "count": len(data), "type": kind}
        if bounds:      # the spec requires them on a sampler input
            accessor.update(min=[float(data.min())], max=[float(data.max())])
        doc["accessors"].append(accessor)
        return len(doc["accessors"]) - 1

    animations = []
    for name, duration, channels in clips:
        anim = {"name": name, "samplers": [], "channels": [], "extras": {"cad": {"duration": duration, "kind": "animation"}}}
        for part, path, times, values, how in channels:
            anim["channels"].append({"sampler": len(anim["samplers"]), "target": {"node": nodes[part], "path": path}})
            anim["samplers"].append({"input": add(times, "SCALAR", True), "output": add(values, "VEC3"),
                                     "interpolation": how})
        animations.append(anim)
    if animations:      # glTF allows no empty list
        doc["animations"] = animations
    binary.extend(bytes(-len(binary) % 4))
    doc["buffers"][0]["byteLength"] = len(binary)
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    return (struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(binary)) + struct.pack("<II", len(text), 0x4E4F534A)
            + text + struct.pack("<II", len(binary), 0x004E4942) + bytes(binary))


def meshes(folder, solids):
    """{part: trimesh} of every part in `solids`, as the viewer shows them. Over MAX_TRIANGLES in all raises ValueError
    with the count and the part that passed the cap."""
    out, triangles, over = {}, 0, None
    for part, solid in solids.items():
        if part.startswith("bought:"):
            m = solid.to_mesh()
            out[part] = trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts)
        else:
            out[part] = trimesh.load(os.path.join(folder, part), force="mesh")     # as slop.load, so .3mf/.obj load too
        triangles += len(out[part].faces)
        over = over or (part if triangles > MAX_TRIANGLES else None)
    if over:
        raise ValueError(f"{triangles} triangles, over the {MAX_TRIANGLES} cap (passed at {over})")
    return out


def glb(folder, out, checks=None):
    """Write `out`; -> {"parts": [ids], "triangles": n, "animations": [names]}. `checks` are the mate results."""
    solids, steps, a, _ = hold._read(folder)
    if checks is None:
        checks = check._mates(folder)
    scene, triangles = trimesh.Scene(), 0
    for part, mesh in meshes(folder, solids).items():
        triangles += len(mesh.faces)
        scene.add_geometry(mesh, node_name=part, geom_name=part)
    low, high = scene.bounds
    others = hold.models(folder, besides=solids)     # as sweep.run adds them
    clips = _pulls(solids, a, checks, others)
    if len(steps) > 1:      # with one step nothing would move, and glTF allows no empty animation
        clips.append(_assembly(steps, float((high - low).max())))
    data = _animate(scene.export(file_type="glb"), clips)
    report.write_bytes(out, data)
    return {"parts": list(solids), "triangles": triangles, "animations": [c[0] for c in clips]}


def run(command, label, timeout=30):
    """stdout of `command`; raises with its own error text. `label` keeps the arguments (a link) out of the message."""
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{label} timed out after {timeout} s") from None
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"{label} exit {r.returncode}")
    return r.stdout


def link(glb_path):
    """The viewer URL of a .glb."""
    cad = os.environ.get("CAD_BIN", "cad")
    run([cad, "server", "start"], "cad server start", 60)      # exits 0 when already up; `status` does so when down too
    url = json.loads(run([cad, "viewer", "--no-open", "--json", os.path.join(os.path.realpath(os.path.dirname(glb_path) or "."), os.path.basename(glb_path))], "cad viewer"))["url"]
    public = os.environ.get("VIEWER_PUBLIC_URL")
    if public:
        to = urllib.parse.urlsplit(public)
        url = urllib.parse.urlunsplit(urllib.parse.urlsplit(url)._replace(scheme=to.scheme, netloc=to.netloc))
    return url


def main(folder):
    """`print-engineer view`: write view.glb, print the link."""
    path = os.path.join(folder, "view.glb")
    problem = check.input_error(folder)
    try:
        if problem:
            raise ValueError(problem)
        glb(folder, path)
    except Exception as e:      # whatever the folder holds, one line
        print(f"view: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    try:
        print(f"VIEW {link(path)}")
    except FileNotFoundError as e:       # the viewer program is optional: the model file is the result
        if os.environ.get("CAD_BIN"):       # but one that was asked for by name should be there
            print(f"wrote {path}; no viewer link: {e}", file=sys.stderr)
            return 2
        print(f"wrote {path}; no viewer link: the cad viewer is not installed")
    except Exception as e:
        print(f"wrote {path}; no viewer link: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0
