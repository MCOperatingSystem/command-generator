# SPDX-License-Identifier: GPL-3.0-or-later
"""The phone app's side of the Command Generator: walks Minecraft's command tree for the screens
and writes the command from what was filled in (mcgen_data and mcgen_format do the work)."""

import os

import phone

os.environ["MCGEN_DATA"] = os.path.join(phone.data, "minecraft")
import mcgen_data as data  # noqa: E402
import mcgen_format as fmt  # noqa: E402
from mcgen_words import ABOUT, CHAT_LIMIT, MAX_STEPS, POPULAR, PREFER, STOP, label_for  # noqa: E402

_open = {}


def _data(version):
    if version not in _open:
        _open.clear()       # (one version at a time: they're big)
        _open[version] = data.VersionData(version)
    return _open[version]


def start(version=None):
    versions = list(data.available_versions())
    if version not in versions:
        version = versions[0]
    d = _data(version)

    def about(c):
        return ABOUT.get(c, ABOUT.get(d.root["c"][c].get("r", [""])[0], ""))
    names = d.commands()
    return {"versions": versions, "version": version, "limit": CHAT_LIMIT,
            "popular": [c for c in POPULAR if c in names],
            "commands": [[c, about(c)] for c in names],
            "features": {k: d.v >= v for k, v in data.FEATURES.items()}, "colors": data.COLORS}


def ids(version, name):
    """One of the game's lists: item, block, enchantment..."""
    d = _data(version)
    if name == "block":
        return sorted(d.blocks)
    if name == "summon":
        return d.summonable()
    return d.id_list(name)


def states(version, block):
    return _data(version).blocks.get(block.replace("minecraft:", ""), {})


# ---- the steps of a command ---------------------------------------------------------------

def _real(d, command):
    n = d.root["c"][command]
    return n["r"][0] if not n.get("c") and n.get("r") else command


def _walk(d, command, choices):
    """(options, node, chosen name) for each step; choices: what was picked so far, None = the usual."""
    node, out = d.root["c"][command], []
    real = _real(d, command)
    while len(out) < MAX_STEPS:
        options = d.children(node)
        if not options:
            break
        can_stop = bool(node.get("x"))
        everything = options is d.root.get("c")
        picked = choices[len(out)] if len(out) < len(choices) else None
        if picked not in options and not (picked == STOP and can_stop):
            if can_stop:
                picked = STOP
            elif "run" in options and (everything or "r" in node):
                picked = "run"
            elif everything:
                picked = "say"
            else:
                picked = next((p for p in PREFER.get(real, []) if p in options), next(iter(options)))
        out.append((options, can_stop, picked))
        if picked == STOP:
            break
        node = options[picked]
    return out


def steps(version, command, choices):
    d = _data(version)
    out = []
    for options, can_stop, picked in _walk(d, command, choices):
        child = options.get(picked)
        out.append({
            "options": [[n, n if o.get("k") == "l" else label_for(n), o.get("k") == "l"] for n, o in options.items()],
            "stop": can_stop, "picked": None if picked == STOP else picked,
            "editor": None if child is None or child.get("k") == "l" else dict(_editor(d, child, picked, _real(d, command)), label=label_for(picked)),
        })
    return out


def _editor(d, node, name, cmd):
    """Which input an argument gets on the phone, like make_editor in mcgen_editors.py."""
    p, o = node.get("p", ""), node.get("o", {})

    def choice(options, own=False):
        return {"kind": "choice", "options": options, "own": own}

    def line(hint, quote=False):
        return {"kind": "line", "hint": hint, "quote": quote}

    if p == "minecraft:entity":
        players, single = data.entity_kind(node)
        return {"kind": "who", "players": players, "single": single}
    if p == "minecraft:score_holder":
        return {"kind": "who", "players": False, "single": not o.get("multiple", o.get("amount") == "multiple"), "scores": True}
    if p == "minecraft:game_profile":
        return {"kind": "who", "players": True, "single": False}
    if p == "minecraft:nbt_compound_tag" and cmd == "summon":
        return {"kind": "entity"}
    if p in ("minecraft:item_stack", "minecraft:item_predicate"):
        return {"kind": "item", "plain": p.endswith("predicate")}
    if p in ("minecraft:block_state", "minecraft:block_predicate"):
        return {"kind": "block", "tags": p.endswith("predicate")}
    if p == "minecraft:component":
        return {"kind": "text"}
    if p in ("minecraft:vec3", "minecraft:block_pos"):
        return {"kind": "place", "axes": ["X", "Y", "Z"], "local": True}
    if p in ("minecraft:vec2", "minecraft:column_pos"):
        return {"kind": "place", "axes": ["X", "Z"], "local": True}
    if p == "minecraft:rotation":
        return {"kind": "place", "axes": ["Yaw", "Pitch"], "local": False}
    if p in ("brigadier:integer", "minecraft:integer", "brigadier:long"):
        start = 1 if name in ("count", "amount", "level", "maxCount") and o.get("min", 0) <= 1 else 30 if name == "seconds" else 0
        lo, hi = max(o.get("min", -2147483648), -2147483648), min(o.get("max", 2147483647), 2147483647)
        return {"kind": "number", "min": lo, "max": hi, "start": min(max(start, lo), hi)}
    if p in ("brigadier:float", "brigadier:double", "minecraft:float", "minecraft:double", "minecraft:angle"):
        lo, hi = max(o.get("min", -1e9), -1e9), min(o.get("max", 1e9), 1e9)
        return {"kind": "number", "min": lo, "max": hi, "start": min(max(0, lo), hi), "float": True}
    if p in ("brigadier:bool", "minecraft:bool"):
        return choice(["true", "false"])
    if p == "minecraft:time":
        return {"kind": "time", "min": max(o.get("min", 0), 0)}
    if p in ("minecraft:int_range", "minecraft:float_range"):
        return {"kind": "range"}
    if p == "minecraft:hex_color":
        return {"kind": "hex"}
    fixed = {
        "minecraft:color": data.COLORS + ["reset"], "minecraft:team_color": data.COLORS + ["reset"],
        "minecraft:gamemode": data.GAMEMODES, "minecraft:entity_anchor": ["eyes", "feet"],
        "minecraft:heightmap": data.HEIGHTMAPS, "minecraft:swizzle": ["xyz", "xy", "xz", "yz", "x", "y", "z"],
        "minecraft:operation": data.OPERATIONS, "minecraft:template_mirror": ["none", "front_back", "left_right"],
        "minecraft:template_rotation": ["none", "clockwise_90", "counterclockwise_90", "180"],
        "minecraft:swing_animation": ["mainhand", "offhand"],
    }.get(p)
    if fixed:
        return choice(fixed)
    if p == "minecraft:scoreboard_slot":
        return choice(data.SCOREBOARD_SLOTS, True)
    if p == "minecraft:objective_criteria":
        return choice(data.CRITERIA, True)
    if p == "minecraft:item_slot":
        return choice(data.SLOTS, True)
    if p == "minecraft:item_slots":
        return choice(data.SLOTS + ["armor.*", "hotbar.*", "inventory.*", "container.*"], True)
    if p == "minecraft:style":
        return line('e.g. {color:"red",bold:true}')
    if p == "minecraft:uuid":
        return line("uuid, e.g. 0-0-0-0-1")
    reg = d.registry_of(node)
    if reg:
        name_ = "summon" if reg == "entity_type" and cmd == "summon" else reg
        listed = d.summonable() if name_ == "summon" else d.id_list(reg)
        start = {"entity_type": "pig", "mob_effect": "speed", "enchantment": "sharpness",
                 "particle_type": "flame", "dimension": "overworld"}.get(reg)
        return {"kind": "id", "list": name_, "start": start if start in listed else listed[0] if listed else ""}
    if node.get("sv"):
        return choice(node["sv"], True)
    if p == "brigadier:string":
        t = o.get("type", "word")
        return line("text" if t != "word" else "one word", t == "phrase")
    return {
        "minecraft:quoted_string": line("text", True), "minecraft:message": line("message"),
        "minecraft:greedy_string": line("message"), "minecraft:objective": line("scoreboard objective name"),
        "minecraft:team": line("team name"), "minecraft:function": line("namespace:function or #tag"),
        "minecraft:nbt_path": line("NBT path, e.g. Inventory[0].id"),
        "minecraft:nbt_compound_tag": line("NBT, e.g. {Glowing:1b}"),
        "minecraft:nbt_tag": line('NBT value, e.g. 5 or "text"'),
    }.get(p) or line(name)


# ---- writing it down ----------------------------------------------------------------------

def _number(v):
    return f"{v:g}" if isinstance(v, float) and abs(v) < 1e6 else str(int(v)) if float(v).is_integer() else str(v)


def _range(v):
    a, b = (str(v.get(k) or "").strip() for k in ("from", "to"))
    if not a and not b:
        return ""
    return a if a == b else f"{a}..{b}"


def _parts(parts, italic=None):
    return [fmt.text_part(p["text"], p.get("color", ""), bool(p.get("bold")), True if p.get("italic") else italic,
                          bool(p.get("underlined")), bool(p.get("strikethrough")), bool(p.get("obfuscated")))
            for p in parts or [] if p.get("text")]


def _who(d, e, v):
    b = v.get("base", "@p")
    if b == "":
        return (v.get("player") or "").strip()
    if b == "*":
        return "*"
    f = v.get("filters") or {}
    args = []
    for key in ("type", "name", "tag", "team", "limit", "sort", "distance", "level", "gamemode", "scores", "nbt", "predicate"):
        x = f.get(key)
        x = _range(x) if isinstance(x, dict) else str(x or "").strip()
        if not x:
            continue
        if key == "name" and not x.replace("_", "").isalnum():
            x = fmt.snbt_str(x)
        if key in ("scores", "nbt") and not x.startswith("{"):
            x = "{" + x + "}"
        args.append((key, x))
    if e.get("single") and b in ("@a", "@e") and not any(k == "limit" for k, _ in args):
        args.append(("limit", "1"))
    if e.get("players") and b == "@e":
        args.insert(0, ("type", "player"))
    return fmt.selector(b, args)


def _item(d, v):
    if not v.get("id"):
        return ""
    it = fmt.Item(v["id"])
    comps = d.has_feature("components")
    it.name = _parts(v.get("name"))
    it.lore = [_parts([line]) for line in v.get("lore") or [] if line.get("text")]
    it.enchantments = {e["id"]: e["level"] for e in v.get("enchantments") or [] if e.get("id")}
    it.unbreakable = bool(v.get("unbreakable"))
    it.damage = v.get("damage") or 0
    it.glint = v.get("glint") if comps else None
    it.custom_model_data = v.get("model") or None
    it.color = int(v["dye"], 16) if v.get("dye") else None
    it.potion = v.get("potion") or "" if any(k in v["id"] for k in ("potion", "tipped_arrow")) else ""
    it.max_stack = v.get("stack") or None if comps else None
    it.extra = v.get("extra") or ""
    return fmt.item_stack(it, d.v)


def _entity(d, v, entity):
    e = fmt.Entity(entity)
    e.name = _parts(v.get("name"))
    e.name_visible = bool(v.get("nameVisible"))
    e.baby = bool(v.get("baby"))
    e.flags = set(v.get("flags") or [])
    e.health = v.get("health") or None
    e.fire = v.get("fire") or 0
    e.tags = [t.strip() for t in (v.get("tags") or "").split(",") if t.strip()]
    e.passenger = v.get("passenger") or ""
    e.equipment = {s: i for s, i in (v.get("gear") or {}).items() if i}
    e.effects = [(x["id"], x["level"] - 1, x["seconds"], bool(x.get("hide"))) for x in v.get("effects") or [] if x.get("id")]
    e.attributes = {x["id"]: x["value"] for x in v.get("attributes") or [] if x.get("id")}
    e.extra = v.get("extra") or ""
    return fmt.entity_nbt(e, d.v) or "{}"


def _value(d, e, v, before):
    kind = e["kind"]
    if kind == "who":
        return _who(d, e, v or {})
    if kind == "item":
        v = v or {"id": "diamond_sword"}
        return v.get("id", "") if e["plain"] else _item(d, v)
    if kind == "block":
        v = v or {"id": "stone"}
        states_ = [f"{k}={x}" for k, x in (v.get("states") or {}).items() if x]
        nbt = (v.get("nbt") or "").strip()
        out = (v.get("id") or "") + (f"[{','.join(states_)}]" if states_ else "")
        return out + (nbt if not nbt or nbt.startswith("{") else "{" + nbt + "}") if v.get("id") else ""
    if kind == "entity":
        return _entity(d, v or {}, before.get("entity") or "pig")
    if kind == "text":
        return fmt.text_json(_parts(v if v is not None else [{"text": "Hello!"}]))
    if kind == "place":
        v = v or {}
        at = v.get("at") or []
        return " ".join(fmt.coord(v.get("mode", "~"), at[i] if i < len(at) else "") for i in range(len(e["axes"])))
    if kind == "number":
        return _number(e["start"] if v is None else v)
    if kind == "time":
        v = v or {}
        return f"{_number(v.get('n', max(e['min'], 1)))}{v.get('unit', 's')}"
    if kind == "range":
        return _range(v or {})
    if kind == "hex":
        return v or "FFFFFF"
    if kind == "choice":
        return e["options"][0] if v is None and not e["own"] else (e["options"] or [""])[0] if v is None else v.strip()
    if kind == "id":
        return e["start"] if v is None else v.strip()
    v = v or ""
    if e.get("quote"):
        plain = v.replace("_", "").replace("-", "").replace(".", "").replace("+", "").isalnum()
        return v if plain or not v else fmt.snbt_str(v)
    return v.strip()


def write(version, command, choices, values):
    """The command, and what still has to be filled in."""
    d = _data(version)
    out, missing, before = [command], [], {}
    for i, (options, _, picked) in enumerate(_walk(d, command, choices)):
        if picked == STOP:
            break
        node = options[picked]
        if node.get("k") == "l":
            out.append(picked)
            continue
        t = _value(d, _editor(d, node, picked, _real(d, command)), values[i] if i < len(values) else None, before)
        before[picked] = t
        if t == "":
            missing.append(label_for(picked))
            t = f"<{picked}>"
        out.append(t)
    return {"text": " ".join(out), "missing": list(dict.fromkeys(missing))}
