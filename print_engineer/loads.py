"""Load checks with published oracles (Build 7A). stdlib only. N, mm, MPa; torque in N mm unless a name says _nm.
A "sourced allowable" is a base number read in a cited source (a row of references/load-rows.json or a materials.json value);
derating factors (the safety factor, Bayer's 0.7 / 0.6, materials.Z_DEFAULT) may be INFER and are named in the text.
No base number -> "test piece required: <coupon>", never a guessed pass. Formulas: research strength.md F4 F5 F6 F10 F13 F14 F19 F27."""
import functools
import json
import math
import os
import re

from print_engineer import materials, strength
from print_engineer.materials import number

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "load-rows.json")
KINDS = ("yield-strain", "modulus", "pin-bearing", "pv-limit")
LABELS = ("KNOW", "INFER", "KNOW maker", "KNOW (paper has internal inconsistencies)")
FIELDS = ("kind", "material", "layers", "at", "value", "unit", "source", "label")

# Bayer Table 1 prints 0.67 (an image, not read as text); 2/3 is the beam-theory value it rounds (research C13); 1.09 is confirmed in Bayer's worked example.
DEFLECTION_K = {"constant": 2 / 3, "tapered": 1.09}
EULER_K = {"pinned-pinned": 1, "pinned-fixed": 0.7, "fixed-fixed": 0.5, "fixed-free": 2}
ROARK_RECT = {1.0: (0.208, 0.141), 1.5: (0.231, 0.196), 2.0: (0.246, 0.229)}   # a/b: (k, beta); only 3 confirmed rows (research c5)
KV_CONSTANT = 6.1
BAYER_ONCE = 0.70       # amorphous resins up to about 70% of yield strain: KNOW for resins, INFER for prints (research b5)
BAYER_REPEATED = 0.60   # repeated use about 60% of one-time

SNAP_STRIP = "snap strip (3 arm lengths x 2 hook depths, pull-off + 50 cycles, research P6)"


class TooBig(ArithmeticError):
    """A number that overflowed, underflowed to 0 or is not finite: never judged, never a pass."""


def _ok(x):
    """x when it is finite and above 0 (every input is above 0, so anything else is overflow or underflow)."""
    if not (math.isfinite(x) and x > 0):
        raise TooBig("numbers too large to judge")
    return x


def snap_strain(y, h, l, shape):
    return _ok(y * h / (DEFLECTION_K[shape] * l ** 2))


def snap_thickness(eps, l, y, shape):
    return DEFLECTION_K[shape] * eps * l ** 2 / y


def snap_force(b, h, es, eps, l):
    return b * h ** 2 * es * eps / (6 * l)


def ramp_factor(mu, angle_deg):
    t = math.tan(math.radians(angle_deg))
    return (mu + t) / (1 - mu * t)


def bending_stress(force, length, width, thickness):
    return _ok(6 * force * length / (width * thickness ** 2))


def pin_shear(force, d):
    return _ok(force / (2 * math.pi * d ** 2 / 4))


def pin_bearing(force, d, t):
    return _ok(force / (d * t))


def euler_load(e, i, end, length):
    return _ok(math.pi ** 2 * e * i / (EULER_K[end] * length) ** 2)


def torsion_round(t, d):
    return _ok(16 * t / (math.pi * d ** 3))


def torsion_rect(t, a, b):
    a, b = max(a, b), min(a, b)
    key = next(k for k in ROARK_RECT if abs(k - a / b) <= 0.01)    # StopIteration is not a pass: the caller checks roark_key first
    k, _ = ROARK_RECT[key]
    return _ok(t / (k * a * b ** 2))


def roark_key(a, b):
    """The ROARK_RECT key within 0.01 of a/b, else None (no interpolation)."""
    a, b = max(a, b), min(a, b)
    return next((k for k in ROARK_RECT if abs(k - a / b) <= 0.01), None)


def velocity_factor(v):
    return _ok((KV_CONSTANT + v) / KV_CONSTANT)


def lewis_load(face, module, y, sigma, v):
    return _ok(face * module * y * sigma / velocity_factor(v))


def pv(force, d, length, rpm):
    p = force / (d * length)
    v = math.pi * d * rpm / 60000
    return _ok(p), _ok(v), _ok(p * v)


@functools.cache
def rows():
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)


def _key(r):
    return (r["kind"], r["material"], r["layers"], tuple(sorted(r["at"].items())) if r["at"] else None)


def table_errors(table=None):
    errors, seen = [], set()
    for i, r in enumerate(rows() if table is None else table):
        if not isinstance(r, dict) or set(r) != set(FIELDS):
            errors.append(f"row {i}: missing or extra keys")
            continue
        if _key(r) in seen:
            errors.append(f"row {i}: duplicate {_key(r)}")
        seen.add(_key(r))
        if r["kind"] not in KINDS:
            errors.append(f"row {i}: unknown kind {r['kind']!r}")
        if r["label"] not in LABELS:
            errors.append(f"row {i}: unknown label {r['label']!r}")
        if not str(r["source"]).strip() or "http" not in r["source"]:
            errors.append(f"row {i}: source is blank or has no URL")
    return errors


def find(kind, material, layers=None, at=None):
    return next((r for r in rows() if r["kind"] == kind and r["material"] == material and r["layers"] == layers
                 and r["at"] == at), None)


def _computed(part, check, v, unit, allowed, basis, sf, mode, fid, source):
    _ok(v), _ok(allowed)
    text = (f"load {part} {check}: computed {number(v)} {unit}, allowed {number(allowed)} {unit} = {basis}"
            + (f" / SF {sf}" if sf else "") + f"; fails by {mode} ({fid}, {source})")
    return ("PASS" if v <= allowed else "FAIL"), text


def _piece(part, check, coupon, why, mode):
    return "NOTE", f"load {part} {check}: test piece required: {coupon}; {why}; fails by {mode}"


def _need_sf(part, check, sf):
    return None if sf else ("FAIL", f"load {part} {check}: {check} check needs requirements.json: its consequence sets the safety factor")


def _coupon(row):
    return (row["allowable"], f"your coupon: {row['allowable_source']}") if row.get("allowable") is not None else None


def _strength_basis(material, layers, coupon, sf):
    """(allowed MPa, basis text); the coupon replaces the material row."""
    if coupon:
        return coupon[0] / sf, coupon[1]
    mpa, text = materials.strength(material, layers)
    return mpa / sf, text


def _snap(row, part, material, sf):
    layers = row.get("layers", "across")
    y, h, l = row["deflection_mm"], row["thickness_mm"], row["length_mm"]
    strain = snap_strain(y, h, l, row["shape"]) * 100
    given = {"material": material, "layers": layers, "thickness_mm": h, "length_mm": l, "deflection_mm": y}
    match = strength.proven(given)
    if match and not _coupon(row):
        return "PASS", f"load {part} snap: proven by {match['source']} (snap strain {number(strain)}%)"
    coupon = _coupon(row)
    if coupon:
        return _computed(part, "snap", strain, "%", coupon[0], coupon[1], None, "root crack", "F10", "Bayer snap-fit guide")
    base = find("yield-strain", material, layers)
    if base is None:
        return _piece(part, "snap", SNAP_STRIP, f"no sourced yield strain for {material} {layers} layers", "root crack")
    factor = BAYER_ONCE * (BAYER_REPEATED if row["repeated"] else 1)
    basis = (f"{number(base['value'])}% yield strain x {number(BAYER_ONCE)}" + (f" x {number(BAYER_REPEATED)}" if row["repeated"] else "")
             + f" (Bayer rule, INFER for prints; {materials.short(base['source'])})")
    return _computed(part, "snap", strain, "%", base["value"] * factor, basis, None, "root crack", "F10", "Bayer snap-fit guide")


def _beam(row, part, material, sf):
    stress = bending_stress(row["force_n"], row["length_mm"], row["width_mm"], row["thickness_mm"])
    allowed, basis = _strength_basis(material, row.get("layers", "across"), _coupon(row), sf)
    return _computed(part, "beam", stress, "MPa", allowed, basis, sf, "bending crack at the root", "F5", "Bayer snap-fit guide")


PIN_COUPON = "pin coupon (W/D 6, e/D 3, MDPI method)"
PIN_MODE = "bearing crush; net-tension when e/D < 3"


def _specimen_infill(source):
    """The infill % a pin-bearing row's source names ("100% infill"), else None."""
    m = re.search(r"(\d+)% infill", source)
    return int(m.group(1)) if m else None


def _pin(row, part, material, sf, settings=None):
    d, w, e, t, force = row["pin_d_mm"], row["width_mm"], row["edge_mm"], row["wall_mm"], row["force_n"]
    wd, ed = _ok(w / d), _ok(e / d)
    coupon = _coupon(row)
    specimen = ""
    if coupon:      # the user's own measurement wins over every row, printed pin or steel
        allowed, basis = coupon[0] / sf, coupon[1]
    elif row["pin"] == "printed":
        return _piece(part, "pin", PIN_COUPON, "a printed pin is not a sourced allowable", PIN_MODE)
    else:
        pairs = [r for r in rows() if r["kind"] == "pin-bearing" and r["material"] == material
                 and r["at"]["wd"] <= wd and r["at"]["ed"] <= ed]
        if material not in ("PLA", "ABS"):
            return _piece(part, "pin", PIN_COUPON, f"no pin-bearing row for {material}", PIN_MODE)
        if not pairs:
            return _piece(part, "pin", PIN_COUPON, "W/D or e/D is below the first MDPI pair (W/D 3, e/D 1.5)", PIN_MODE)
        best = max(pairs, key=lambda r: r["at"]["wd"])
        want = _specimen_infill(best["source"])
        if want is None:
            specimen = " (MDPI specimen; your print settings not compared)"
        else:
            have = settings.get("infill") if isinstance(settings, dict) else None
            if have != want or type(have) is not int:
                return _piece(part, "pin", PIN_COUPON, f"the MDPI strengths are for {want}% infill specimens; this part's infill is "
                              f"{'not set in print.json' if have is None else have}", PIN_MODE)
        allowed = best["value"] / sf
        basis = f"{number(best['value'])} MPa at W/D {number(best['at']['wd'])}, e/D {number(best['at']['ed'])} ({materials.short(best['source'])})"
    status, text = _computed(part, "pin", pin_bearing(force, d, t), "MPa", allowed, basis, sf, PIN_MODE, "F4", "MDPI Polymers 15(7):1660")
    text += specimen
    if row["pin"] == "steel":
        text += f"; steel pin shear {number(pin_shear(force, d))} MPa not judged, double shear assumed (the plastic hole governs, research F4)"
    if wd < 6 or ed < 3:
        text += "; below the W/D 6, e/D 3 guide (MDPI)"
    return status, text


def _buckling(row, part, material, sf):
    layers = row.get("layers", "across")
    given = _coupon(row)
    if given:       # the coupon is the strut's own failing load: it replaces Euler and crush
        return _computed(part, "buckling", row["force_n"], "N", given[0] / sf, given[1], sf, "buckling", "F27", "Euler column")
    base = find("modulus", material, layers)
    coupon = "compression test of the real strut"
    if row["section"] != "rect" or base is None:
        why = "round sections have no sourced I" if row["section"] != "rect" else f"no sourced modulus for {material} {layers} layers"
        return _piece(part, "buckling", coupon, why, "buckling")
    w, t = row["width_mm"], row["thickness_mm"]
    i, area = _ok(max(w, t) * _ok(min(w, t) ** 3) / 12), _ok(w * t)
    pcr = euler_load(base["value"], i, row["end"], row["length_mm"])
    crush = _ok(area * materials.strength(material, layers)[0])
    mode = "buckling" if pcr < crush else "yield (crush)"
    allowed, basis = min(pcr, crush) / sf, (f"the smaller of Euler {number(pcr)} N (E {number(base['value'])} MPa, {materials.short(base['source'])}) "
                                            f"and crush {number(crush)} N ({materials.strength(material, layers)[1]})")
    return _computed(part, "buckling", row["force_n"], "N", allowed, basis, sf, mode, "F27", "Euler column")


def _torsion(row, part, material, sf):
    sec, coupon, mode = row["section"], _coupon(row), "layer shear"
    piece = "torque coupon"
    if sec == "d-flat":
        return _piece(part, "torsion", piece, "D-flat constants not found (research gap 16)", mode)
    if sec == "rect" and roark_key(row["width_mm"], row["thickness_mm"]) is None:
        return _piece(part, "torsion", piece, "Roark k confirmed only at a/b 1, 1.5, 2", mode)
    if not coupon:
        return _piece(part, "torsion", piece, "interlayer tensile adhesion is not a shear allowable: give allowable + allowable_source from your torque coupon", mode)
    t = _ok(row["torque_nm"] * 1000)
    tau = torsion_round(t, row["d_mm"]) if sec == "round" else torsion_rect(t, row["width_mm"], row["thickness_mm"])
    return _computed(part, "torsion", tau, "MPa", coupon[0] / sf, coupon[1], sf, mode, "F14", "Roark torsion table")


def _gear(row, part, material, sf):
    coupon, mode = _coupon(row), "tooth root bending"
    if not coupon or row.get("lewis_y") is None or not row.get("lewis_y_source"):
        return _piece(part, "gear", "gear tooth break coupon (research F19)", "gear coupon: give allowable as tooth root stress in MPa, with allowable_source, and lewis_y + lewis_y_source", mode)
    m, z = row["module_mm"], row["teeth"]
    demand = _ok(2000 * row["torque_nm"] / _ok(m * z))
    v = _ok(math.pi * _ok(m * z) * row["rpm"] / 60000)
    capacity = lewis_load(row["face_mm"], m, row["lewis_y"], coupon[0] / sf, v)
    basis = f"Lewis with {coupon[1]}, Y {number(row['lewis_y'])} ({row['lewis_y_source']}), V {number(v)} m/s"
    return _computed(part, "gear", demand, "N", capacity, basis, sf, mode, "F19", "Lewis, Shigley")


def _bush(row, part, material, sf):
    coupon = _coupon(row)
    if coupon:      # your wear coupon, as a PV limit in MPa m/s, wins over the maker's table value
        value = pv(row["force_n"], row["bore_mm"], row["length_mm"], row["rpm"])[2]
        return _computed(part, "bush", value, "MPa m/s", coupon[0], coupon[1], None, "wear (PV)", "F6", "igus PV")
    if row["bush"] != "iglidur-G":
        return _piece(part, "bush", "wear coupon: run the real part in (research FA)", "a printed bush has no sourced PV limit", "wear (PV)")
    base = find("pv-limit", "iglidur-G")
    value = pv(row["force_n"], row["bore_mm"], row["length_mm"], row["rpm"])[2]
    return _computed(part, "bush", value, base["unit"], base["value"], f"{materials.short(base['source'])} (maker rating, dry)", None, "wear (PV)", "F6", "igus PV")


def _creep(row, part, material, sf, max_temp_c):
    at = "" if max_temp_c is None else f" at {number(max_temp_c)} C"
    return "NOTE", (f"load {part} creep: hang test required: hang {number(row['force_n'])} N for 1 week{at} and measure the sag; "
                    "no safe sustained stress found (research ST b4); fails by creep")


NEEDS_SF = ("beam", "pin", "buckling", "torsion", "gear")
CHECKS = {"snap": _snap, "beam": _beam, "pin": _pin, "buckling": _buckling, "torsion": _torsion, "gear": _gear, "bush": _bush}


def judge(row, material, sf, max_temp_c=None, settings=None):
    """(status, text) for one requirements.json check row on a part of this material (settings: its print.json entry or None)."""
    part, check = row["part"], row["check"]
    if check == "creep":
        return _creep(row, part, material, sf, max_temp_c)
    if check in NEEDS_SF and not sf:
        return _need_sf(part, check, sf)
    try:
        return CHECKS[check](row, part, material, sf, settings) if check == "pin" else CHECKS[check](row, part, material, sf)
    except KeyError as e:       # an unknown material: materials.py's own message, never a pass
        return "FAIL", f"load {part} {check}: {e.args[0]}"
    except ArithmeticError:     # overflow or underflow: never a pass
        return "FAIL", f"load {part} {check}: numbers too large to judge"


def snap_mate(mate, sf):
    """(ok, text) for a snap mate (hold.snap has validated it): your coupon, else proven, computed, or the old rule plus a test-piece NOTE."""
    try:
        return _snap_mate(mate, sf)
    except ArithmeticError:
        return False, "snap: numbers too large to judge"


def _snap_mate(mate, sf):
    from print_engineer.requirements import _clean      # imported here: requirements imports this module
    material, layers = mate["material"], mate["layers"]
    if mate["force_n"] is not None:
        if not sf:
            return False, "snap force check needs requirements.json: its consequence sets the safety factor"
        stress = bending_stress(mate["force_n"], mate["length_mm"], mate["width_mm"], mate["thickness_mm"])
        allowed, basis = _strength_basis(material, layers, None, sf)
        return stress <= allowed, (f"snap force {number(mate['force_n'])} N: bending {number(stress)} MPa computed, allowed {number(allowed)} MPa "
                                   f"= {basis} / SF {sf}; fails by bending crack at the root (F5)")
    shape = mate.get("shape", "constant")
    strain = snap_strain(mate["deflection_mm"], mate["thickness_mm"], mate["length_mm"], shape) * 100
    coupon = mate.get("allowable_pct")
    match = None if coupon is not None else strength.proven(mate)      # your own strip wins over a proven part
    if match:
        return True, f"proven by {match['source']} (snap strain {number(strain)}%)"
    if coupon is not None:
        allowed, basis = coupon, _clean(f"your coupon: {mate['allowable_source']}")
    else:
        base = find("yield-strain", material, layers)
        if base is None:
            if material not in strength.STRAIN_LIMIT:
                return False, f"{material}: no strength numbers for a snap; give allowable_pct + allowable_source from a snap strip"
            ok, text = strength.check(mate)
            return ok, (f"{text}; snap strain {number(strain)}% not computed: no sourced yield strain for {material} {layers} layers: "
                        f"test piece required: {SNAP_STRIP}; or give allowable_pct + allowable_source from your strip")
        factor = BAYER_ONCE * (BAYER_REPEATED if mate["repeated"] else 1)
        allowed = base["value"] * factor
        basis = (f"{number(base['value'])}% yield strain x {number(BAYER_ONCE)}" + (f" x {number(BAYER_REPEATED)}" if mate["repeated"] else "")
                 + f" (Bayer rule, INFER for prints; {materials.short(base['source'])})")
    return strain <= allowed, (f"snap strain {number(strain)}% computed, allowed {number(allowed)}% = {basis}; fails by root crack (F10)")
