#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds data/<version>.json.gz for the Command Generator from Mojang's own server.

For each Minecraft version it downloads the official server jar, runs Mojang's data
generator (--reports --server) and keeps what the app needs: the full command tree
(commands.json), the id lists (items, entities, effects, enchantments, biomes...),
block states with their defaults and item component names.

Usage: gen-data.py [--java21 PATH] [--java25 PATH] VERSION...
"""
import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data", "minecraft")

# data/minecraft/<folder> holds one file per id; old versions use plural names
FOLDERS = {
    "advancements": "advancement", "advancement": "advancement",
    "loot_tables": "loot_table", "loot_table": "loot_table",
    "recipes": "recipe", "recipe": "recipe",
    "enchantment": "enchantment", "damage_type": "damage_type",
    "worldgen/biome": "worldgen/biome", "worldgen/structure": "worldgen/structure",
    "worldgen/template_pool": "worldgen/template_pool",
    "worldgen/configured_feature": "worldgen/configured_feature",
    "dimension": "dimension", "dimension_type": "dimension_type",
    "trim_material": "trim_material", "trim_pattern": "trim_pattern",
    "banner_pattern": "banner_pattern", "painting_variant": "painting_variant",
    "jukebox_song": "jukebox_song", "instrument": "instrument", "dialog": "dialog",
    "timeline": "timeline", "world_clock": "world_clock", "wolf_variant": "wolf_variant",
    "cat_variant": "cat_variant", "frog_variant": "frog_variant",
    "pig_variant": "pig_variant", "cow_variant": "cow_variant", "chicken_variant": "chicken_variant",
    "test_instance": "test_instance",
}


def fetch_json(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def short(i):
    return i[len("minecraft:"):] if i.startswith("minecraft:") else i


def node(n):
    """Mojang's commands.json node -> a compact node. Handles both the old format
    (parser/properties) and the new one (argument: {type, ...})."""
    out = {"k": "l" if n["type"] == "literal" else ("a" if n["type"] == "argument" else "r")}
    if n["type"] == "argument":
        if "argument" in n:
            arg = dict(n["argument"])
            out["p"] = arg.pop("type")
        else:
            out["p"] = n["parser"]
            arg = dict(n.get("properties", {}))
        if arg:
            out["o"] = arg
        sug = n.get("custom_suggestion")
        if isinstance(sug, dict) and sug.get("type") != "minecraft:ask_server":
            out["s"] = short(sug["type"])
            if "values" in sug:
                out["sv"] = sug["values"]
    if n.get("executable"):
        out["x"] = 1
    if "redirect" in n:
        out["r"] = n["redirect"]
    if n.get("children"):
        out["c"] = {k: node(v) for k, v in n["children"].items()}
    return out


def generate(version, java21, java25, keep=False):
    manifest = fetch_json(MANIFEST)
    entry = next(v for v in manifest["versions"] if v["id"] == version)
    meta = fetch_json(entry["url"])
    major = meta.get("javaVersion", {}).get("majorVersion", 8)
    java = java25 if major > 21 else java21
    work = tempfile.mkdtemp(prefix=f"mcgen-{version}-")
    try:
        jar = os.path.join(work, "server.jar")
        urllib.request.urlretrieve(meta["downloads"]["server"]["url"], jar)
        gen = os.path.join(work, "gen")
        bundled = subprocess.run(["unzip", "-l", jar, "META-INF/versions.list"],
                                 capture_output=True).returncode == 0
        cmd = ([java, "-DbundlerMainClass=net.minecraft.data.Main", "-jar", jar] if bundled
               else [java, "-cp", jar, "net.minecraft.data.Main"])
        subprocess.run(cmd + ["--reports", "--server", "--output", gen], cwd=work, check=True,
                       stdout=subprocess.DEVNULL)
        rep = os.path.join(gen, "reports")
        commands = node(json.load(open(os.path.join(rep, "commands.json"))))
        ids = {}
        for reg, val in json.load(open(os.path.join(rep, "registries.json"))).items():
            ids[short(reg)] = sorted(short(k) for k in val["entries"])
        data_dir = os.path.join(gen, "data", "minecraft")
        for folder, reg in FOLDERS.items():
            path = os.path.join(data_dir, folder)
            if not os.path.isdir(path):
                continue
            found = set(ids.get(reg, []))
            for root, _, files in os.walk(path):
                for f in files:
                    if f.endswith(".json"):
                        rel = os.path.relpath(os.path.join(root, f), path)[:-5]
                        found.add(rel.replace(os.sep, "/"))
            ids[reg] = sorted(found)
        blocks, defaults = {}, {}
        for b, v in json.load(open(os.path.join(rep, "blocks.json"))).items():
            blocks[short(b)] = v.get("properties", {})
            state = next((s for s in v["states"] if s.get("default")), {})
            if state.get("properties"):
                defaults[short(b)] = state["properties"]
        with zipfile.ZipFile(jar) as z:
            pack = json.loads(z.read("version.json"))["pack_version"] if "version.json" in z.namelist() else {}
        if isinstance(pack, dict):
            # the data pack format: [88, 0] since 1.21.9, one number before
            pack = [pack["data_major"], pack["data_minor"]] if "data_major" in pack else [pack.get("data", 0), 0]
        else:
            pack = [pack, 0]
        result = {"version": version, "pack": pack, "java": major, "commands": commands,
                  "ids": ids, "blocks": blocks, "defaults": defaults}
        os.makedirs(OUT, exist_ok=True)
        with gzip.open(os.path.join(OUT, f"{version}.json.gz"), "wt", encoding="utf-8",
                       compresslevel=9) as f:
            json.dump(result, f, separators=(",", ":"), sort_keys=True)
        print(f"{version}: {len(commands.get('c', {}))} commands, {len(ids)} id lists")
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--java21", default=os.environ.get("JAVA21", "java"))
    ap.add_argument("--java25", default=os.environ.get("JAVA25", "java"))
    ap.add_argument("versions", nargs="+")
    a = ap.parse_args()
    failed = []
    for v in a.versions:
        try:
            generate(v, a.java21, a.java25)
        except Exception as e:  # keep going with the other versions
            print(f"{v}: failed: {e}", file=sys.stderr)
            failed.append(v)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
