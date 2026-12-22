# SPDX-License-Identifier: GPL-3.0-or-later
"""Minecraft data for the Command Generator: one file per version, made by
tools/gen-data.py from Mojang's own server (its command tree and id lists)."""

import gzip
import json
import os
import re

DATA_DIRS = [
    os.environ.get("MCGEN_DATA", ""),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "minecraft"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    "/usr/share/mcos-command-generator/data",
]

# ids the server does not list in every version
DIMENSIONS = ["overworld", "the_nether", "the_end"]
COLORS = ["black", "dark_blue", "dark_green", "dark_aqua", "dark_red", "dark_purple", "gold",
          "gray", "dark_gray", "blue", "green", "aqua", "red", "light_purple", "yellow", "white"]
SLOTS = (["weapon.mainhand", "weapon.offhand", "armor.head", "armor.chest", "armor.legs",
          "armor.feet", "armor.body", "saddle", "horse.saddle", "horse.chest"]
         + [f"hotbar.{i}" for i in range(9)] + [f"inventory.{i}" for i in range(27)]
         + [f"container.{i}" for i in range(54)] + [f"enderchest.{i}" for i in range(27)]
         + [f"villager.{i}" for i in range(8)] + [f"horse.{i}" for i in range(15)])
CRITERIA = ["dummy", "trigger", "deathCount", "playerKillCount", "totalKillCount", "health",
            "xp", "level", "food", "air", "armor"]
OPERATIONS = ["=", "+=", "-=", "*=", "/=", "%=", "<", ">", "><"]
SCOREBOARD_SLOTS = ["list", "sidebar", "below_name", "belowName"] + [f"sidebar.team.{c}" for c in COLORS]
HEIGHTMAPS = ["world_surface", "motion_blocking", "motion_blocking_no_leaves", "ocean_floor"]
GAMEMODES = ["survival", "creative", "adventure", "spectator"]
# 1.14 and 1.15 attribute names (later versions list them)
OLD_ATTRIBUTES = ["generic.maxHealth", "generic.movementSpeed", "generic.attackDamage",
                  "generic.attackSpeed", "generic.armor", "generic.armorToughness",
                  "generic.knockbackResistance", "generic.followRange", "generic.luck",
                  "generic.flyingSpeed", "horse.jumpStrength", "zombie.spawnReinforcements"]


def parse_version(v):
    """'1.21.11' -> (1, 21, 11); '26.4' -> (26, 4, 0). Newer versions sort higher."""
    parts = [int(x) for x in re.findall(r"\d+", v)[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def available_versions():
    found = {}
    for d in DATA_DIRS:
        if d and os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(".json.gz"):
                    found.setdefault(f[:-8], os.path.join(d, f))
    return dict(sorted(found.items(), key=lambda kv: parse_version(kv[0]), reverse=True))


class VersionData:
    def __init__(self, version, path=None):
        path = path or available_versions()[version]
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        self.version = d["version"]
        self.v = parse_version(self.version)
        self.root = d["commands"]
        self.ids = d["ids"]
        self.blocks = d["blocks"]
        self.defaults = d.get("defaults", {})    # what a block's states are when not chosen
        self.pack = d.get("pack", [0, 0])        # data pack format

    # ---- the command tree -------------------------------------------------
    def commands(self):
        return sorted(self.root.get("c", {}))

    def resolve(self, path):
        n = self.root
        for p in path:
            n = n["c"][p]
        return n

    def children(self, node):
        """What can follow a node: its own children, or those of the node it redirects to.
        A node with neither (execute run) goes back to the list of all commands."""
        if node.get("c"):
            return node["c"]
        if "r" in node:
            return self.resolve(node["r"]).get("c", {})
        if node is not self.root and not node.get("x"):
            return self.root.get("c", {})
        return {}

    # ---- id lists ---------------------------------------------------------
    def id_list(self, registry):
        registry = registry.replace("minecraft:", "")
        if registry == "dimension":
            return sorted(set(DIMENSIONS) | set(self.ids.get("dimension", [])))
        if registry == "worldgen/biome" and not self.ids.get(registry):
            return self.ids.get("biome", [])
        if registry == "attribute" and not self.ids.get(registry):
            return OLD_ATTRIBUTES
        return self.ids.get(registry, [])

    def registry_of(self, node):
        """Which id list an argument picks from, or None."""
        p = node.get("p", "")
        o = node.get("o", {})
        if "registry" in o:
            return o["registry"].replace("minecraft:", "")
        s = node.get("s")
        if s == "summonable_entities":
            return "entity_type"
        if s == "available_sounds":
            return "sound_event"
        return {
            "minecraft:item_enchantment": "enchantment",
            "minecraft:mob_effect": "mob_effect",
            "minecraft:entity_summon": "entity_type",
            "minecraft:particle": "particle_type",
            "minecraft:dimension": "dimension",
            "minecraft:loot_table": "loot_table",
            "minecraft:dialog": "dialog",
            "minecraft:feature": "worldgen/configured_feature",
        }.get(p)

    def summonable(self):
        return [e for e in self.ids.get("entity_type", []) if e not in ("player", "fishing_bobber")]

    def has_feature(self, name):
        return self.v >= FEATURES[name]


# first version with each syntax change
FEATURES = {
    "hex_colors": (1, 16, 0),
    "active_effects": (1, 20, 2),     # active_effects:[{id:"minecraft:speed"}] instead of numeric Id
    "components": (1, 20, 5),         # give @p stone[custom_name=...] instead of stone{display:{}}
    "attribute_ids": (1, 21, 2),      # minecraft:max_health instead of generic.max_health
    "cmd_floats": (1, 21, 4),         # custom_model_data={floats:[1f]}
    "snbt_text": (1, 21, 5),          # text as SNBT ({text:"x"}) instead of a JSON string
    "equipment": (1, 21, 5),          # equipment:{mainhand:{}} instead of HandItems/ArmorItems
    "selector_n": (1, 21, 0),         # @n
    "state_ids": (26, 3, 0),          # block states as {id:"stone",properties:{}} instead of {Name:"stone",Properties:{}}
}


def entity_kind(node):
    """(players_only, single) of an entity argument, old and new style."""
    o = node.get("o", {})
    if "players_only" in o:
        return bool(o["players_only"]), bool(o.get("single_result"))
    return o.get("type") == "players", o.get("amount") == "single"
