"""What the design sits around. print-engineer.json "around" is [] (stands alone) or a list of
"bought:<name>" (a registered part placed in assembly.json) and {"what": text, "size_from": "user: <text>"}
(a real object the user gave a size for; its fit is not checked). `finish` needs a valid "around"; `check` does not."""
import json
import os

from print_engineer import bought

WRITE = ('write "around" in print-engineer.json: [] if the design stands alone, else "bought:<name>" for each registered '
         'part placed in assembly.json, or {"what": "desk edge", "size_from": "user: 25 mm"} for an object the user sized')


def _json(folder, name):
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def placed(folder):
    """The bought parts (as "bought:<name>") that assembly.json places, in order."""
    a = _json(folder, "assembly.json")
    steps = a.get("steps") if isinstance(a, dict) else None
    return [i["part"] for s in steps if isinstance(s, dict) and isinstance(s.get("add"), list)
            for i in s["add"] if isinstance(i, dict) and isinstance(i.get("part"), str)] if isinstance(steps, list) else []


def _sized(item):
    return (isinstance(item, dict) and set(item) == {"what", "size_from"} and isinstance(item["what"], str)
            and item["what"].strip() and isinstance(item["size_from"], str)
            and item["size_from"].startswith("user:") and bool(item["size_from"][len("user:"):].strip()))


def error(folder):
    """One line saying what to write, or None when "around" is valid and matches what assembly.json places."""
    style = _json(folder, "print-engineer.json")
    items = style.get("around") if isinstance(style, dict) else None
    if not isinstance(items, list):
        return f"print-engineer.json has no valid around: {WRITE}"
    here = placed(folder)
    for item in items:
        if isinstance(item, str):
            if item not in here:
                return f"around lists {item!r}, which assembly.json does not place: place it or remove it from around"
        elif not _sized(item):
            return f"around item {item!r} is not allowed: {WRITE}"
    named = [i for i in items if isinstance(i, str)]
    for part in here:
        if part not in named:
            return f"{part} is placed in assembly.json but missing from around: add {part!r} to around"
    return None


def notes(folder):
    """NOTE lines: sized objects nothing checks, and placed bought parts with no keep-out."""
    style = _json(folder, "print-engineer.json")
    out = [f"not checked: fit to {i['what']} ({i['size_from']})"
           for i in (style.get("around", []) if isinstance(style, dict) and isinstance(style.get("around"), list) else [])
           if _sized(i)]
    try:
        registry = bought.load(folder)["parts"]
    except (bought.RegistryError, OSError, ValueError):
        return out
    out += [f"{p}: nothing checks that its plugs and openings can be reached" for p in placed(folder)
            if p[len("bought:"):] in registry and not registry[p[len("bought:"):]].get("keepout")]
    return out
