# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns what the player picked into command text, in the syntax of the chosen
Minecraft version. No Qt here, so it can be tested on its own."""

import json
import re

from mcgen_data import FEATURES

# numeric effect ids, used before 1.20.2
EFFECT_NUMBERS = {
    "speed": 1, "slowness": 2, "haste": 3, "mining_fatigue": 4, "strength": 5,
    "instant_health": 6, "instant_damage": 7, "jump_boost": 8, "nausea": 9, "regeneration": 10,
    "resistance": 11, "fire_resistance": 12, "water_breathing": 13, "invisibility": 14,
    "blindness": 15, "night_vision": 16, "hunger": 17, "weakness": 18, "poison": 19,
    "wither": 20, "health_boost": 21, "absorption": 22, "saturation": 23, "glowing": 24,
    "levitation": 25, "luck": 26, "unluck": 27, "slow_falling": 28, "conduit_power": 29,
    "dolphins_grace": 30, "bad_omen": 31, "hero_of_the_village": 32, "darkness": 33,
}

BABY_TAG = {"zombie", "husk", "drowned", "zombie_villager", "zombified_piglin", "piglin",
            "zoglin"}


def has(v, feature):
    return v >= FEATURES[feature]


def ns(i):
    """'stone' -> 'minecraft:stone'; ids with a namespace stay as they are."""
    return i if ":" in i else "minecraft:" + i


# ---- SNBT ------------------------------------------------------------------
_PLAIN = re.compile(r"^[A-Za-z0-9._+\-]+$")


def snbt_str(s):
    """A quoted SNBT string. Picks the quote that needs least escaping."""
    s = str(s)
    if "\n" in s:        # one command is one line (1.21.5 and up read \\n in a text)
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if '"' in s and "'" not in s:
        return "'" + s.replace("\\", "\\\\") + "'"
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def snbt_key(k):
    return k if _PLAIN.match(k) else snbt_str(k)


class Raw(str):
    """Text that goes into SNBT as it is (numbers with suffixes, ready-made values)."""


def snbt(value):
    if isinstance(value, Raw):
        return str(value)
    if isinstance(value, bool):
        return "1b" if value else "0b"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return snbt_str(value)
    if isinstance(value, dict):
        return "{" + ",".join(f"{snbt_key(k)}:{snbt(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(snbt(v) for v in value) + "]"
    raise TypeError(type(value))


# ---- text components -------------------------------------------------------
def text_part(text, color="", bold=False, italic=None, underlined=False,
              strikethrough=False, obfuscated=False):
    p = {"text": text}
    if color:
        p["color"] = color
    for k, on in (("bold", bold), ("underlined", underlined),
                  ("strikethrough", strikethrough), ("obfuscated", obfuscated)):
        if on:
            p[k] = True
    if italic is not None:
        p["italic"] = italic
    return p


def text_json(parts):
    """Text component as JSON (tellraw, title, bossbar: fine in every version)."""
    parts = [p for p in parts if p.get("text")]
    if not parts:
        return '""'
    if len(parts) == 1:
        return json.dumps(parts[0], ensure_ascii=False, separators=(",", ":"))
    return json.dumps([""] + parts, ensure_ascii=False, separators=(",", ":"))


def text_value(parts, v):
    """Text component inside NBT or item components: SNBT from 1.21.5, before that a
    string holding JSON."""
    parts = [p for p in parts if p.get("text")]
    if has(v, "snbt_text"):
        if len(parts) == 1:
            return Raw(snbt(parts[0]))
        return Raw(snbt([""] + parts))
    return Raw(snbt_str(text_json(parts)))


# ---- selectors -------------------------------------------------------------
def selector(base, args):
    """base: '@e', '@p' ... or a player name. args: list of (key, value) pairs."""
    if not base.startswith("@"):
        return base
    args = [(k, v) for k, v in args if str(v).strip() != ""]
    if not args:
        return base
    return base + "[" + ",".join(f"{k}={v}" for k, v in args) + "]"


def coord(mode, value):
    """mode: '' (absolute), '~' (relative) or '^' (local)."""
    value = str(value).strip()
    if mode:
        return mode if value in ("", "0", "0.0") else mode + value
    return value or "0"


# ---- items -----------------------------------------------------------------
class Item:
    def __init__(self, id="stone"):
        self.id = id
        self.name = []            # text parts
        self.lore = []            # list of lines, each a list of text parts
        self.enchantments = {}    # id -> level
        self.unbreakable = False
        self.damage = 0
        self.glint = None         # None, True or False
        self.custom_model_data = None
        self.color = None         # int rgb for dyed armour
        self.potion = ""
        self.max_stack = None
        self.extra = ""           # raw components or NBT the player typed


def item_stack(item, v, count=None):
    """The item argument of give, clear, item replace...: id plus components or NBT."""
    iid = item.id.replace("minecraft:", "")
    if has(v, "components"):
        comps = []
        if item.name:
            p = [dict(x) for x in item.name]
            for x in p:
                x.setdefault("italic", False)
            comps.append(("custom_name", text_value(p, v)))
        if item.lore:
            lines = []
            for line in item.lore:
                p = [dict(x) for x in line]
                for x in p:
                    x.setdefault("italic", False)
                lines.append(text_value(p, v))
            comps.append(("lore", Raw("[" + ",".join(lines) + "]")))
        if item.enchantments:
            levels = {ns(k): Raw(str(int(lv))) for k, lv in item.enchantments.items()}
            key = "stored_enchantments" if iid == "enchanted_book" else "enchantments"
            if has(v, "snbt_text"):
                comps.append((key, Raw(snbt(levels))))
            else:
                comps.append((key, Raw(snbt({"levels": levels}))))
        if item.unbreakable:
            comps.append(("unbreakable", Raw("{}")))
        if item.damage:
            comps.append(("damage", Raw(str(int(item.damage)))))
        if item.glint is not None:
            comps.append(("enchantment_glint_override", Raw("true" if item.glint else "false")))
        if item.custom_model_data is not None:
            if has(v, "cmd_floats"):
                comps.append(("custom_model_data", Raw(f"{{floats:[{float(item.custom_model_data)}f]}}")))
            else:
                comps.append(("custom_model_data", Raw(str(int(item.custom_model_data)))))
        if item.color is not None:
            if has(v, "snbt_text"):
                comps.append(("dyed_color", Raw(str(int(item.color)))))
            else:
                comps.append(("dyed_color", Raw(f"{{rgb:{int(item.color)}}}")))
        if item.potion:
            comps.append(("potion_contents", Raw(snbt({"potion": ns(item.potion)}))))
        if item.max_stack:
            comps.append(("max_stack_size", Raw(str(int(item.max_stack)))))
        body = ",".join(f"{k}={val}" for k, val in comps)
        extra = item.extra.strip().strip("[]")
        if extra:
            body = f"{body},{extra}" if body else extra
        out = iid + (f"[{body}]" if body else "")
    else:
        tag = {}
        display = {}
        if item.name:
            p = [dict(x) for x in item.name]
            for x in p:
                x.setdefault("italic", False)
            display["Name"] = text_value(p, v)
        if item.lore:
            display["Lore"] = Raw("[" + ",".join(
                text_value([dict(x, italic=x.get("italic", False)) for x in line], v)
                for line in item.lore) + "]")
        if item.color is not None:
            display["color"] = Raw(str(int(item.color)))
        if display:
            tag["display"] = display
        if item.enchantments:
            key = "StoredEnchantments" if iid == "enchanted_book" else "Enchantments"
            tag[key] = [{"id": ns(k), "lvl": Raw(f"{int(lv)}s")} for k, lv in item.enchantments.items()]
        if item.unbreakable:
            tag["Unbreakable"] = True
        if item.damage:
            tag["Damage"] = Raw(str(int(item.damage)))
        if item.custom_model_data is not None:
            tag["CustomModelData"] = Raw(str(int(item.custom_model_data)))
        if item.potion:
            tag["Potion"] = ns(item.potion)
        body = snbt(tag)[1:-1] if tag else ""
        extra = item.extra.strip().strip("{}")
        if extra:
            body = f"{body},{extra}" if body else extra
        out = iid + ("{" + body + "}" if body else "")
    return out


# ---- entities --------------------------------------------------------------
class Entity:
    def __init__(self, id="pig"):
        self.id = id
        self.name = []
        self.name_visible = False
        self.flags = set()        # NoAI, Silent, Invulnerable, Glowing, NoGravity, PersistenceRequired
        self.baby = False
        self.health = None
        self.fire = 0
        self.tags = []
        self.effects = []         # (id, amplifier, seconds, hide_particles)
        self.equipment = {}       # slot (mainhand, offhand, head, chest, legs, feet) -> item id
        self.attributes = {}      # id -> base
        self.passenger = ""
        self.extra = ""


def _equip_item(iid, v):
    if has(v, "components"):
        return {"id": ns(iid), "count": Raw("1")}
    return {"id": ns(iid), "Count": Raw("1b")}


def entity_nbt(e, v):
    """The NBT of /summon, or '' when nothing was set."""
    tag = {}
    if e.name:
        tag["CustomName"] = text_value(e.name, v)
    if e.name_visible:
        tag["CustomNameVisible"] = True
    for f in ("NoAI", "Silent", "Invulnerable", "Glowing", "NoGravity", "PersistenceRequired"):
        if f in e.flags:
            tag[f] = True
    if e.baby:
        eid = e.id.replace("minecraft:", "")
        if eid in BABY_TAG:
            tag["IsBaby"] = True
        else:
            tag["Age"] = Raw("-24000")
    if e.health is not None:
        tag["Health"] = Raw(f"{float(e.health)}f")
    if e.fire:
        tag["Fire"] = Raw(f"{int(e.fire)}s")
    if e.tags:
        tag["Tags"] = list(e.tags)
    if e.effects:
        effects = []
        for eff, amp, secs, hide in e.effects:
            short = eff.replace("minecraft:", "")
            if has(v, "active_effects"):
                x = {"id": ns(short), "amplifier": Raw(f"{int(amp)}b"),
                     "duration": Raw(str(-1 if secs < 0 else int(secs * 20)))}
                if hide:
                    x["show_particles"] = False
            else:
                x = {"Id": Raw(f"{EFFECT_NUMBERS.get(short, 1)}b"), "Amplifier": Raw(f"{int(amp)}b"),
                     "Duration": Raw(str(1000000 * 20 if secs < 0 else int(secs * 20)))}
                if hide:
                    x["ShowParticles"] = False
            effects.append(x)
        tag["active_effects" if has(v, "active_effects") else "ActiveEffects"] = effects
    eq = {k: i for k, i in e.equipment.items() if i}
    if eq:
        if has(v, "equipment"):
            tag["equipment"] = {slot: _equip_item(i, v) for slot, i in eq.items()}
        else:
            hands = [eq.get("mainhand"), eq.get("offhand")]
            armor = [eq.get("feet"), eq.get("legs"), eq.get("chest"), eq.get("head")]
            if any(hands):
                tag["HandItems"] = [_equip_item(i, v) if i else {} for i in hands]
            if any(armor):
                tag["ArmorItems"] = [_equip_item(i, v) if i else {} for i in armor]
    if e.attributes:
        if has(v, "components"):
            tag["attributes"] = [{"id": ns(a), "base": Raw(f"{float(b)}d")} for a, b in e.attributes.items()]
        else:
            name = (lambda a: ns(a)) if v >= (1, 16, 0) else (lambda a: a)
            tag["Attributes"] = [{"Name": name(a), "Base": Raw(f"{float(b)}d")} for a, b in e.attributes.items()]
    if e.passenger:
        tag["Passengers"] = [{"id": ns(e.passenger)}]
    body = snbt(tag)[1:-1] if tag else ""
    extra = e.extra.strip().strip("{}")
    if extra:
        body = f"{body},{extra}" if body else extra
    return "{" + body + "}" if body else ""
