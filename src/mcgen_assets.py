# SPDX-License-Identifier: GPL-3.0-or-later
"""What blocks, items and text look like, for the 3D model editor. The shapes and
textures are read from the player's own Minecraft (its client jar); none come with this
app. If the version was never played here, its jar is downloaded from Mojang."""

import base64
import binascii
import glob
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from array import array

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter

import mcgen_model as model

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
FLOATS = 12         # per corner: place 3, normal 3, texture 2, colour 4

# blocks a display entity shows nothing for
INVISIBLE = {"air", "cave_air", "void_air", "barrier", "light", "structure_void", "water", "lava",
             "bubble_column", "moving_piston", "end_portal", "end_gateway"}

# and those it could not show before 1.21.4
OLD_INVISIBLE = re.compile(r"(?!piston)\w+_(head|skull|banner|sign)|decorated_pot")


def invisible(block, v):
    """If a block display shows nothing for this block in this version."""
    return block in INVISIBLE or (v < (1, 21, 4) and bool(OLD_INVISIBLE.fullmatch(block)))


TEXT_COLORS = {"black": 0x000000, "dark_blue": 0x0000AA, "dark_green": 0x00AA00, "dark_aqua": 0x00AAAA,
               "dark_red": 0xAA0000, "dark_purple": 0xAA00AA, "gold": 0xFFAA00, "gray": 0xAAAAAA,
               "dark_gray": 0x555555, "blue": 0x5555FF, "green": 0x55FF55, "aqua": 0x55FFFF,
               "red": 0xFF5555, "light_purple": 0xFF55FF, "yellow": 0xFFFF55, "white": 0xFFFFFF}
DYES = {"white": 0xF9FFFE, "orange": 0xF9801D, "magenta": 0xC74EBD, "light_blue": 0x3AB3DA,
        "yellow": 0xFED83D, "lime": 0x80C71F, "pink": 0xF38BAA, "gray": 0x474F52,
        "light_gray": 0x9D9D97, "cyan": 0x169C9C, "purple": 0x8932B8, "blue": 0x3C44AA,
        "brown": 0x835432, "green": 0x5E7C16, "red": 0xB02E26, "black": 0x1D1D21}


# ---- finding Minecraft -----------------------------------------------------
def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "mcos-command-generator")


def jar_places(version):
    """Where launchers keep a version's client jar, and this app's own copy."""
    home = os.path.expanduser("~")
    share = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    prism = os.path.join("libraries", "com", "mojang", "minecraft", version, f"minecraft-{version}-client.jar")
    flat = os.path.join(home, ".var", "app")
    places = [os.path.join(cache_dir(), f"{version}.jar"),
              os.path.join(home, ".minecraft", "versions", version, f"{version}.jar"),
              os.path.join(flat, "com.mojang.Minecraft", ".minecraft", "versions", version, f"{version}.jar"),
              os.path.join(share, "PrismLauncher", prism),
              os.path.join(flat, "org.prismlauncher.PrismLauncher", "data", "PrismLauncher", prism),
              os.path.join(share, "atlauncher", prism)]
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        places[1:] = [os.path.join(roaming, ".minecraft", "versions", version, f"{version}.jar"),
                      os.path.join(roaming, "PrismLauncher", prism)]
        return places
    if sys.platform == "darwin":
        support = os.path.join(home, "Library", "Application Support")
        places[1:] = [os.path.join(support, "minecraft", "versions", version, f"{version}.jar"),
                      os.path.join(support, "PrismLauncher", prism)]
        return places
    return places + sorted(glob.glob(os.path.join(glob.escape(share), "mcos-launcher*", "**", prism)))


def usable(path):
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.startswith("assets/minecraft/blockstates/") for n in z.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def find_jar(version):
    return next((p for p in jar_places(version) if os.path.isfile(p) and usable(p)), None)


class Download(QThread):
    """Gets a version's client jar from Mojang into this app's cache."""
    progress = pyqtSignal(int)
    done = pyqtSignal(str)          # the jar
    failed = pyqtSignal(str)

    def __init__(self, version, parent=None):
        super().__init__(parent)
        self.version = version

    def run(self):
        part = None
        try:
            with urllib.request.urlopen(MANIFEST, timeout=30) as r:
                entry = next(v for v in json.load(r)["versions"] if v["id"] == self.version)
            with urllib.request.urlopen(entry["url"], timeout=30) as r:
                client = json.load(r)["downloads"]["client"]
            os.makedirs(cache_dir(), exist_ok=True)
            digest, got = hashlib.sha1(), 0
            fd, part = tempfile.mkstemp(dir=cache_dir(), suffix=".part")
            with os.fdopen(fd, "wb") as f, urllib.request.urlopen(client["url"], timeout=30) as r:
                while chunk := r.read(1 << 18):
                    if self.isInterruptionRequested():
                        return
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    self.progress.emit(min(100, got * 100 // max(1, client["size"])))
            if digest.hexdigest() != client["sha1"]:
                raise OSError("the download was damaged")
            path = os.path.join(cache_dir(), f"{self.version}.jar")
            os.replace(part, path)
            part = None
            self.done.emit(path)
        except (OSError, ValueError, KeyError, StopIteration) as e:
            self.failed.emit(str(e) or "the version was not found")
        finally:
            if part and os.path.exists(part):
                os.remove(part)


def skin_url(texture):
    """Where the skin of a head texture value is, or None. Only Mojang's texture server."""
    try:
        d = json.loads(base64.b64decode(texture, validate=False))
        url = d["textures"]["SKIN"]["url"]
    except (binascii.Error, ValueError, KeyError, TypeError):
        return None
    m = re.fullmatch(r"https?://textures\.minecraft\.net/texture/([0-9a-fA-F]{1,128})", str(url))
    return f"https://textures.minecraft.net/texture/{m.group(1)}" if m else None


class SkinFetch(QThread):
    """Gets the skin of a player's name, or of a head's texture value."""
    done = pyqtSignal(str, str, bytes, str)     # name, texture value, png (empty: failed), why

    def __init__(self, owner, texture, parent=None):
        super().__init__(parent)
        self.owner, self.texture = owner, texture

    def run(self):
        texture, png, why = self.texture, b"", ""
        try:
            if not texture:
                if not re.fullmatch(r"\w{1,16}", self.owner, re.ASCII):
                    raise ValueError("that is not a player name")
                with urllib.request.urlopen(
                        f"https://api.mojang.com/users/profiles/minecraft/{self.owner}", timeout=15) as r:
                    uid = json.loads(r.read() or b"{}").get("id")
                if not uid:
                    raise ValueError("there is no player with that name")
                with urllib.request.urlopen(
                        f"https://sessionserver.mojang.com/session/minecraft/profile/{uid}", timeout=15) as r:
                    props = json.load(r).get("properties", [])
                texture = next(p["value"] for p in props if p["name"] == "textures")
            url = skin_url(texture)
            if not url:
                raise ValueError("there is no skin in that texture value")
            with urllib.request.urlopen(url, timeout=15) as r:
                png = r.read(1 << 20)
        except urllib.error.HTTPError as e:
            why = "there is no player with that name" if e.code == 404 else str(e)
        except OSError:
            why = "Mojang's skin server could not be reached"
        except (ValueError, KeyError, StopIteration) as e:
            why = str(e) or "no skin was found"
        self.done.emit(self.owner, texture, png, why)


# ---- textures --------------------------------------------------------------
class Sprite:
    def __init__(self, image, x, y):
        self.image, self.x, self.y = image, x, y
        self.w, self.h = image.width(), image.height()
        alphas = {image.pixel(i, j) >> 24 for i in range(self.w) for j in range(self.h)} \
            if self.w * self.h <= 4096 else set()
        self.translucent = any(20 < a < 250 for a in alphas)


class Atlas:
    """Every texture in use on one big picture, so a piece draws in one go."""
    SIZE = 2048

    def __init__(self):
        self.image = QImage(self.SIZE, self.SIZE, QImage.Format.Format_RGBA8888)
        self.image.fill(0)
        self.sprites = {}
        self.shelves = []           # [y, height, next x]
        self.top = 0
        self.changed = True
        self.white = self.add("white", self.plain(0xFFFFFFFF))

    @staticmethod
    def plain(argb):
        im = QImage(4, 4, QImage.Format.Format_RGBA8888)
        im.fill(QColor.fromRgba(argb))
        return im

    def add(self, key, image):
        image = image.convertToFormat(QImage.Format.Format_RGBA8888)
        # a border of the same colours, so the neighbours never show at the edges
        w, h = image.width() + 2, image.height() + 2
        shelf = next((s for s in self.shelves if h <= s[1] <= h * 1.5 and s[2] + w <= self.SIZE), None)
        if not shelf:
            if self.top + h > self.SIZE:
                self.sprites[key] = self.white      # full: thousands of different textures
                return self.white
            shelf = [self.top, h, 0]
            self.shelves.append(shelf)
            self.top += h
        x, y = shelf[2] + 1, shelf[0] + 1
        shelf[2] += w
        p = QPainter(self.image)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawImage(x + dx, y + dy, image)
        p.drawImage(x, y, image)
        p.end()
        s = self.sprites[key] = Sprite(image, x, y)
        self.changed = True
        return s


class Mesh:
    """Triangles ready to draw. solid is drawn first, clear (see-through) after it."""

    def __init__(self):
        self.solid, self.clear = array("f"), array("f")
        self.triangles = []         # for finding what the mouse is on
        self.low = [math.inf] * 3
        self.high = [-math.inf] * 3

    def quad(self, points, uvs, sprite, color=0xFFFFFFFF, lit=True, clear=None):
        """points: 4 corners, uvs: their places on the sprite (0..1)."""
        a, b, c = points[0], points[1], points[2]
        e, f = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        n = (e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0])
        size = math.sqrt(sum(v * v for v in n))
        if size < 1e-12:
            return
        n = tuple(v / size for v in n) if lit else (0.0, 0.0, 0.0)
        rgba = ((color >> 16 & 255) / 255, (color >> 8 & 255) / 255, (color & 255) / 255,
                (color >> 24 & 255) / 255)
        corners = []
        for p, (u, v) in zip(points, uvs):
            corners.append((*p, *n, (sprite.x + u * sprite.w) / Atlas.SIZE,
                            (sprite.y + v * sprite.h) / Atlas.SIZE, *rgba))
            for i in range(3):
                self.low[i] = min(self.low[i], p[i])
                self.high[i] = max(self.high[i], p[i])
        out = self.clear if (sprite.translucent or rgba[3] < 1 if clear is None else clear) else self.solid
        for i in (0, 1, 2, 0, 2, 3):
            out.extend(corners[i])
        self.triangles += [(points[0], points[1], points[2]), (points[0], points[2], points[3])]

    @property
    def empty(self):
        return not self.triangles


# ---- shapes ----------------------------------------------------------------
FACES = {       # the corners of each side, as (0 = from, 1 = to) for x y z
    "down": ((0, 0, 1), (0, 0, 0), (1, 0, 0), (1, 0, 1)),
    "up": ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)),
    "north": ((1, 1, 0), (1, 0, 0), (0, 0, 0), (0, 1, 0)),
    "south": ((0, 1, 1), (0, 0, 1), (1, 0, 1), (1, 1, 1)),
    "west": ((0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1)),
    "east": ((1, 1, 1), (1, 0, 1), (1, 0, 0), (1, 1, 0)),
}
NORMALS = {"down": (0, -1, 0), "up": (0, 1, 0), "north": (0, 0, -1), "south": (0, 0, 1),
           "west": (-1, 0, 0), "east": (1, 0, 0)}
YAW = {"south": 0, "west": 90, "north": 180, "east": 270}


def face_uv(side, p):
    """Where a point of a block's side falls on its texture (0..16)."""
    x, y, z = p
    return {"down": (x, 16 - z), "up": (x, z), "north": (16 - x, 16 - y), "south": (x, 16 - y),
            "west": (z, 16 - y), "east": (16 - z, 16 - y)}[side]


def uv_point(side, u, v):
    """The other way round: the point on a full block's side."""
    return {"down": (u, 0, 16 - v), "up": (u, 16, v), "north": (16 - u, 16 - v, 0),
            "south": (u, 16 - v, 16), "west": (0, 16 - v, u), "east": (16, 16 - v, 16 - u)}[side]


def around(m, x, y, z):
    """A turn around a point instead of around 0 0 0."""
    return model.mul(model.translation(x, y, z), model.mul(m, model.translation(-x, -y, -z)))


def turn(x=0, y=0, z=0):
    """X, then Y, then Z written first to last, as the game's XYZ turns."""
    return model.mul(model.axis_rotation((1, 0, 0), x),
                     model.mul(model.axis_rotation((0, 1, 0), y), model.axis_rotation((0, 0, 1), z)))


UPSIDE = turn(180)
FLAT_CONTEXTS = ("gui", "ground", "fixed")      # where a trident or spyglass is a flat picture

# how the entity-like items stand in their block (new versions write it in the item file)
SPECIAL_PLACE = {
    "head": model.mul(model.translation(.5, 0, .5), UPSIDE),
    "shulker_box": model.mul(model.translation(.5, 1.4995, .5), model.mul(UPSIDE, model.scaling(.9995, .9995, .9995))),
    "banner": model.mul(model.translation(.5, 0, .5), model.scaling(2 / 3, -2 / 3, -2 / 3)),
    "conduit": model.translation(.5, .5, .5),
    "shield": model.scaling(1, -1, -1),
    "trident": model.scaling(1, -1, -1),
}
SPECIAL_PLACE["player_head"] = SPECIAL_PLACE["head"]


class Assets:
    """The looks of one Minecraft version."""

    def __init__(self, data, jar):
        self.d = data
        self.zip = zipfile.ZipFile(jar)
        self.names = set(self.zip.namelist())
        self.atlas = Atlas()
        self.meshes = {}
        self.models = {}
        self.skins = {}             # (owner, texture) -> QImage
        self.glyphs = None

    def close(self):
        self.zip.close()

    # ---- files
    def load_json(self, path):
        path = f"assets/minecraft/{path}.json"
        if path not in self.names:
            return None
        try:
            return json.loads(self.zip.read(path))
        except ValueError:
            return None

    def image(self, name):
        path = f"assets/minecraft/textures/{model.short(name)}.png"
        if path not in self.names:
            return None
        im = QImage.fromData(self.zip.read(path))
        if im.isNull():
            return None
        if im.height() > im.width() and path + ".mcmeta" in self.names \
                and b'"animation"' in self.zip.read(path + ".mcmeta"):
            im = im.copy(0, 0, im.width(), im.width())      # first picture of a moving one
        return im

    def sprite(self, name):
        s = self.atlas.sprites.get(name)
        if s is None:
            im = self.image(name)
            s = self.atlas.add(name, im) if im else self.missing()
        return s

    def missing(self):
        s = self.atlas.sprites.get("missing")
        if s is None:
            im = QImage(16, 16, QImage.Format.Format_RGBA8888)
            for x in range(16):
                for y in range(16):
                    im.setPixelColor(x, y, QColor(248, 0, 248) if (x < 8) != (y < 8) else QColor(0, 0, 0))
            s = self.atlas.add("missing", im)
        return s

    def load_model(self, name):
        """A model with everything it takes from its parents."""
        name = model.short(name)
        if name in self.models:
            return self.models[name]
        out = {"textures": {}, "elements": None, "display": {}, "flat": False}
        at, seen = name, set()
        while at and at not in seen:
            seen.add(at)
            if at == "builtin/generated":
                out["flat"] = True
                break
            m = self.load_json("models/" + at)
            if m is None:
                break
            for k, v in m.get("textures", {}).items():
                out["textures"].setdefault(k, v)
            for k, v in m.get("display", {}).items():
                out["display"].setdefault(k, v)
            if out["elements"] is None and "elements" in m:
                out["elements"] = m["elements"]
            at = model.short(m.get("parent", ""))
        self.models[name] = out
        return out

    @staticmethod
    def texture(textures, name):
        for _ in range(20):
            if isinstance(name, dict):
                name = name.get("sprite", "")
            if not isinstance(name, str) or not name.startswith("#"):
                break
            name = textures.get(name[1:])
        return name if isinstance(name, str) else None

    # ---- shapes
    def add_elements(self, mesh, m, matrix, tints, lock=None):
        """The boxes of a block or item model. lock: the block's turn, when the textures
        stay upright while it turns (uvlock)."""
        for e in m["elements"] or []:
            lo, hi = e["from"], e["to"]
            r = e.get("rotation")
            spin = None
            if r:
                ox, oy, oz = r.get("origin", (8, 8, 8))
                angles = [r.get(a, 0) for a in "xyz"] if "axis" not in r else \
                    [r.get("angle", 0) if a == r["axis"] else 0 for a in "xyz"]
                # turned around X first, then Y, then Z
                spin = model.euler_matrix(angles)
                if r.get("rescale"):
                    # grown so a slanted side still reaches the edges of the block
                    grow = [1 / max(abs(v) for v in model.direction(spin, a))
                            for a in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
                    spin = model.mul(spin, model.scaling(*grow))
                spin = around(spin, ox, oy, oz)
            for side, f in e.get("faces", {}).items():
                name = self.texture(m["textures"], f.get("texture", ""))
                sprite = self.sprite(name) if name else self.missing()
                pts = [tuple((hi if c[i] else lo)[i] for i in range(3)) for c in FACES[side]]
                if "uv" in f:
                    u0, v0, u1, v1 = f["uv"]
                else:
                    (u0, v0), (u1, v1) = face_uv(side, pts[0]), face_uv(side, pts[2])
                corners = [(u0, v0), (u0, v1), (u1, v1), (u1, v0)]
                k = f.get("rotation", 0) // 90
                uvs = [corners[(i + k) % 4] for i in range(4)]
                if lock:
                    n = model.direction(lock, NORMALS[side])
                    to = max(NORMALS, key=lambda s: sum(a * b for a, b in zip(NORMALS[s], n)))
                    uvs = [face_uv(to, model.apply(lock, uv_point(side, *uv))) for uv in uvs]
                if spin:
                    pts = [model.apply(spin, p) for p in pts]
                pts = [model.apply(matrix, (x / 16, y / 16, z / 16)) for x, y, z in pts]
                t = f.get("tintindex", -1)
                color = tints[t] if 0 <= t < len(tints) else 0xFFFFFF
                mesh.quad(pts, [(u / 16, v / 16) for u, v in uvs], sprite, 0xFF000000 | color)

    def add_flat(self, mesh, m, matrix, tints):
        """An item drawn as a flat picture, one pixel thick."""
        for layer in range(8):
            name = self.texture(m["textures"], m["textures"].get(f"layer{layer}"))
            if not name:
                break
            s = self.sprite(name)
            color = 0xFF000000 | (tints[layer] if layer < len(tints) else 0xFFFFFF)
            z0, z1 = 7.5 / 16, 8.5 / 16

            def quad(pts, uvs):
                mesh.quad([model.apply(matrix, p) for p in pts], uvs, s, color)

            quad(((0, 1, z1), (0, 0, z1), (1, 0, z1), (1, 1, z1)), ((0, 0), (0, 1), (1, 1), (1, 0)))
            quad(((1, 1, z0), (1, 0, z0), (0, 0, z0), (0, 1, z0)), ((1, 0), (1, 1), (0, 1), (0, 0)))
            w, h = s.w, s.h
            on = [[(s.image.pixel(x, y) >> 24) > 0 for x in range(w)] for y in range(h)]

            def runs(edge):
                """Rows of neighbouring pixels that have an edge, as (start, end)."""
                start = None
                for i, e in enumerate(edge + [False]):
                    if e and start is None:
                        start = i
                    elif not e and start is not None:
                        yield start, i
                        start = None

            for y in range(h):
                v = (y + .5) / h
                for step, top in ((-1, y / h), (1, (y + 1) / h)):
                    other = on[y + step] if 0 <= y + step < h else [False] * w
                    for a, b in runs([p and not q for p, q in zip(on[y], other)]):
                        a, b, py = a / w, b / w, 1 - top
                        pts = ((a, py, z0), (a, py, z1), (b, py, z1), (b, py, z0))
                        uvs = ((a, v), (a, v), (b, v), (b, v))
                        quad(pts if step < 0 else pts[::-1], uvs if step < 0 else uvs[::-1])
            for x in range(w):
                u = (x + .5) / w
                for step, px in ((-1, x / w), (1, (x + 1) / w)):
                    edge = [on[y][x] and not (0 <= x + step < w and on[y][x + step]) for y in range(h)]
                    for a, b in runs(edge):
                        a, b = a / h, b / h
                        pts = ((px, 1 - a, z0), (px, 1 - b, z0), (px, 1 - b, z1), (px, 1 - a, z1))
                        uvs = ((u, a), (u, b), (u, b), (u, a))
                        quad(pts if step < 0 else pts[::-1], uvs if step < 0 else uvs[::-1])

    @staticmethod
    def add_box(mesh, sprite, matrix, at, box, grow=0.0, color=0xFFFFFFFF, mirror=False):
        """A box of an entity model, with the game's way of wrapping its texture.
        at: the texture's corner; box: x y z, width height depth, in pixels."""
        (u, v), (x, y, z, w, h, d) = at, box
        x0, y0, z0 = x - grow, y - grow, z - grow
        x1, y1, z1 = x + w + grow, y + h + grow, z + d + grow
        if mirror:
            x0, x1 = x1, x0
        a, b, c, e = (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)
        f, g, i, j = (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)
        k, l, n, o = u + d, u + d + w, v + d, v + d + h
        for pts, (u0, v0, u1, v1) in (
                ((g, f, a, b), (k, v, l, n)), ((c, e, j, i), (l, n, l + w, v)),
                ((a, f, j, e), (u, n, k, o)), ((b, a, e, c), (k, n, l, o)),
                ((g, b, c, i), (l, n, l + d, o)), ((f, g, i, j), (l + d, n, l + d + w, o))):
            uvs = ((u1, v0), (u0, v0), (u0, v1), (u1, v1))
            if mirror:
                pts, uvs = pts[::-1], uvs[::-1]
            pts = [model.apply(matrix, [q / 16 for q in p]) for p in pts]
            uvs = [(s / sprite.w, t / sprite.h) for s, t in uvs]
            mesh.quad(pts, uvs, sprite, color)
            if grow > 0:        # a hat: its far side shows through the holes
                mesh.quad(pts[::-1], uvs[::-1], sprite, color)

    # ---- chests, heads, banners...: blocks the game draws as little entities
    def first_sprite(self, *names):
        return self.sprite(next((n for n in names if f"assets/minecraft/textures/{n}.png" in self.names), names[0]))

    def add_special(self, mesh, kind, info, matrix, skin=None):
        """One of the game's hand-made shapes. False if it is one we don't know."""
        def box(at, b, **kw):
            self.add_box(mesh, sprite, kw.pop("m", matrix), at, b, **kw)

        if kind == "chest":
            name = model.short(info.get("texture", "normal"))
            half = info.get("half", "single")
            sprite = self.first_sprite(f"entity/chest/{name}" + ("" if half == "single" else "_" + half),
                                       "entity/chest/normal")
            x, w = {"single": (1, 14), "left": (0, 15), "right": (1, 15)}[half]
            box((0, 19), (x, 0, 1, w, 10, 14))
            box((0, 0), (x, 9, 1, w, 5, 14))
            lock = {"single": (7, 2), "left": (0, 1), "right": (15, 1)}[half]
            box((0, 0), (lock[0], 7, 15, lock[1], 4, 1))
        elif kind == "shulker_box":
            name = model.short(info.get("texture", "shulker"))
            sprite = self.sprite("entity/shulker/" + name)
            box((0, 0), (-8, 8, -8, 16, 12, 16))
            box((0, 28), (-8, 16, -8, 16, 8, 16))
        elif kind in ("head", "player_head"):
            of = info.get("kind", "player")
            if skin is not None:
                sprite = skin
            else:
                sprite = self.first_sprite(*{
                    "skeleton": ("entity/skeleton/skeleton",),
                    "wither_skeleton": ("entity/skeleton/wither_skeleton",),
                    "zombie": ("entity/zombie/zombie",), "creeper": ("entity/creeper/creeper",),
                    "piglin": ("entity/piglin/piglin",), "dragon": ("entity/enderdragon/dragon",),
                }.get(of, ("entity/player/wide/steve", "entity/steve")))
            if of == "piglin":
                box((0, 0), (-5, -8, -4, 10, 8, 8))
                box((31, 1), (-2, -4, -5, 4, 4, 1))
                box((2, 4), (2, -2, -5, 1, 2, 1))
                box((2, 0), (-3, -2, -5, 1, 2, 1))
                for side, at, x in ((1, (51, 6), 0), (-1, (39, 6), -1)):
                    ear = model.mul(model.translation(side * 4.5 / 16, -6 / 16, 0),
                                    model.axis_rotation((0, 0, 1), -30 * side))
                    box(at, (x, 0, -2, 1, 5, 4), m=model.mul(matrix, ear))
            elif of == "dragon":
                m = model.mul(matrix, model.mul(model.translation(0, -7.986666 / 16, 0), model.scaling(.75, .75, .75)))
                box((176, 44), (-6, -1, -24, 12, 5, 16), m=m)
                box((112, 30), (-8, -8, -10, 16, 16, 16), m=m)
                box((176, 65), (-6, 4, -24, 12, 4, 16), m=m)
                for x, flip in ((-5, True), (3, False)):
                    box((0, 0), (x, -12, -4, 2, 4, 6), m=m, mirror=flip)
                    box((112, 0), (x, -3, -22, 2, 2, 4), m=m, mirror=flip)
            else:
                box((0, 0), (-4, -8, -4, 8, 8, 8))
                if of in ("player", "zombie"):
                    box((32, 0), (-4, -8, -4, 8, 8, 8), grow=.25)
        elif kind == "banner":
            standing = info.get("standing", True)
            sprite = self.first_sprite("entity/banner/banner_base", "entity/banner_base")
            if standing:
                box((44, 0), (-1, -42, -1, 2, 42, 2))
                box((0, 42), (-10, -44, -1, 20, 2, 2))
            else:
                box((0, 42), (-10, -20.5, 9.5, 20, 2, 2))
            sprite = self.sprite("entity/banner/base")
            flag = (-10, -44, -2, 20, 40, 1) if standing else (-10, -20.5, 8.5, 20, 40, 1)
            box((0, 0), flag, color=0xFF000000 | DYES.get(info.get("color"), 0xFFFFFF))
        elif kind == "conduit":
            sprite = self.sprite("entity/conduit/base")
            box((0, 0), (-3, -3, -3, 6, 6, 6))
        elif kind == "shield":
            sprite = self.first_sprite("entity/shield/shield_base_nopattern", "entity/shield_base_nopattern")
            box((0, 0), (-6, -11, -2, 12, 22, 1))
            box((26, 0), (-1, -3, -1, 2, 6, 6))
        elif kind == "trident":
            sprite = self.first_sprite("entity/trident/trident", "entity/trident")
            box((0, 6), (-.5, 2, -.5, 1, 25, 1))
            box((4, 0), (-1.5, 0, -.5, 3, 2, 1))
            box((4, 3), (-2.5, -3, -.5, 1, 4, 1))
            box((0, 0), (-.5, -4, -.5, 1, 4, 1))
            box((4, 3), (1.5, -3, -.5, 1, 4, 1), mirror=True)
        elif kind == "decorated_pot":
            sprite = self.sprite("entity/decorated_pot/decorated_pot_side")
            for i in range(4):
                m = model.mul(matrix, around(turn(0, 90 * i), .5, .5, .5))
                pts = [model.apply(m, p) for p in ((1 / 16, 1, 15 / 16), (1 / 16, 0, 15 / 16),
                                                   (15 / 16, 0, 15 / 16), (15 / 16, 1, 15 / 16))]
                mesh.quad(pts, ((1 / 16, 0), (1 / 16, 1), (15 / 16, 1), (15 / 16, 0)), sprite)
            sprite = self.sprite("entity/decorated_pot/decorated_pot_base")
            box((0, 5), (5, 16, 5, 6, 1, 6), grow=.2)
            box((0, 0), (4, 17, 4, 8, 3, 8), grow=-.1)
            for y, side in ((1, "up"), (0, "down")):
                pts = [model.apply(m, (1 / 16 + c[0] * 14 / 16, y, 1 / 16 + c[2] * 14 / 16)) for c in FACES[side]]
                mesh.quad(pts, ((0, 13 / 32), (0, 27 / 32), (14 / 32, 27 / 32), (14 / 32, 13 / 32)), sprite)
        elif kind == "bed":
            sprite = self.sprite(f"entity/bed/{model.short(info.get('texture', 'red'))}")
            for z, at, legs in ((0, (0, 0), (((50, 6), (0, 6, 0), 90), ((50, 18), (-16, 6, 0), 180))),
                                (1, (0, 22), (((50, 0), (0, 6, -16), 0), ((50, 12), (-16, 6, -16), 270)))):
                m = model.mul(matrix, model.mul(model.translation(0, .5625, z), turn(90)))
                box(at, (0, 0, 0, 16, 16, 6), m=m)
                for leg, corner, spin in legs:
                    box(leg, (*corner, 3, 3, 3), m=model.mul(m, model.euler_matrix((90, 0, spin))))
        elif kind == "bell":
            sprite = self.sprite("entity/bell/bell_body")
            box((0, 0), (5, 6, 5, 6, 7, 6))
            box((0, 13), (4, 4, 4, 8, 2, 8))
        elif kind == "sign":
            sprite = self.sprite("entity/signs/" + info["wood"])
            box((0, 0), (-12, -14, -1, 24, 12, 2))
            if info.get("standing"):
                box((0, 14), (-1, -2, -1, 2, 14, 2))
        else:
            return False
        return True

    def special_block(self, mesh, block, state):
        """Draws the blocks that have no model file. True if it was one of them."""
        turned = self.d.v >= (26, 1, 0)     # before, a displayed chest ignored its direction
        facing = state.get("facing", "south") if turned else "south"
        yaw = YAW.get(facing, 0)
        up = around(turn(0, -yaw), .5, .5, .5)

        def spin(add=0):
            return model.mul(model.translation(.5, 0, .5), turn(0, -(float(state.get("rotation", 0)) * 22.5 + add)
                                                                if turned else 0))

        if block.endswith("chest"):
            name = block.replace("waxed_", "").replace("_chest", "")
            name = {"chest": "normal", "ender": "ender", "trapped": "trapped"}.get(name, name)
            if name.endswith("copper"):
                name = "_".join(["copper"] + name.split("_")[:-1])
            return self.add_special(mesh, "chest", {"texture": name, "half": state.get("type", "single")}, up)
        if block.endswith("shulker_box"):
            way = {"down": turn(180), "north": turn(90, 0, 180), "south": turn(90), "west": turn(90, 0, 90),
                   "east": turn(90, 0, -90)}.get(state.get("facing") if turned else "up", model.IDENTITY)
            color = block[:-len("_shulker_box")] if block != "shulker_box" else ""
            return self.add_special(mesh, "shulker_box", {"texture": "shulker" + ("_" + color if color else "")},
                                    model.mul(around(way, .5, .5, .5), SPECIAL_PLACE["shulker_box"]))
        m = re.fullmatch(r"(\w+?)_(wall_)?(head|skull)", block)
        if m:
            if m.group(2) and turned:
                dx, _, dz = NORMALS[facing]
                place = model.mul(model.translation(.5 - dx * .25, .25, .5 - dz * .25), turn(0, -yaw))
            else:
                place = spin(180) if turned else model.translation(.5, 0, .5)
            return self.add_special(mesh, "head", {"kind": m.group(1)}, model.mul(place, UPSIDE))
        m = re.fullmatch(r"(\w+?)_(wall_)?banner", block)
        if m:
            wall = bool(m.group(2)) and turned
            place = model.mul(model.translation(.5, 0, .5), turn(0, -yaw)) if wall else spin()
            return self.add_special(mesh, "banner", {"color": m.group(1), "standing": not wall},
                                    model.mul(place, model.scaling(2 / 3, -2 / 3, -2 / 3)))
        if block == "conduit":
            return self.add_special(mesh, "conduit", {}, SPECIAL_PLACE["conduit"])
        if block == "decorated_pot":
            return self.add_special(mesh, "decorated_pot", {}, up)
        if block.endswith("_bed"):
            return self.add_special(mesh, "bed", {"texture": block[:-4]}, model.IDENTITY)    # both halves
        m = re.fullmatch(r"(\w+?)_(wall_)?sign", block)
        if m and not m.group(1).endswith("hanging"):
            return self.add_special(mesh, "sign", {"wood": m.group(1), "standing": not m.group(2)},
                                    model.mul(model.translation(.5, .5, .5), model.scaling(2 / 3, -2 / 3, -2 / 3)))
        return False

    # ---- blocks
    def grass(self):
        im = self.image("colormap/grass")
        return im.pixel(127, 127) & 0xFFFFFF if im else 0x7CBD6B

    def block_tints(self, block, state):
        """The colours the game paints on grey textures (grass, leaves, redstone)."""
        if block in ("pink_petals", "wildflowers"):
            return [0xFFFFFF, self.grass()]
        if block in ("grass_block", "short_grass", "grass", "tall_grass", "fern", "large_fern", "potted_fern",
                     "bush"):
            return [self.grass()]
        fixed = {"spruce_leaves": 0x619961, "birch_leaves": 0x80A755, "lily_pad": 0x71C35C,
                 "attached_melon_stem": 0xE0C71C, "attached_pumpkin_stem": 0xE0C71C,
                 "leaf_litter": 0xA17448}
        if block in fixed:
            return [fixed[block]]
        if block in ("oak_leaves", "jungle_leaves", "acacia_leaves", "dark_oak_leaves", "mangrove_leaves", "vine"):
            return [0x48B518]
        if block == "redstone_wire":
            p = int(state.get("power", 0)) / 15
            r = p * .6 + (.4 if p > 0 else .3)
            g, b = max(0, p * p * .7 - .5), max(0, p * p * .6 - .7)
            return [int(r * 255) << 16 | int(g * 255) << 8 | int(b * 255)]
        if block in ("melon_stem", "pumpkin_stem"):
            age = int(state.get("age", 0))
            return [age * 32 << 16 | (255 - age * 8) << 8 | age * 4]
        return []

    @staticmethod
    def matches(when, state):
        if "OR" in when:
            return any(Assets.matches(w, state) for w in when["OR"])
        if "AND" in when:
            return all(Assets.matches(w, state) for w in when["AND"])
        for k, v in when.items():
            v = str(v).lower() if isinstance(v, bool) else str(v)
            no = v.startswith("!")
            if (str(state.get(k)) in v.lstrip("!").split("|")) == no:
                return False
        return True

    def build_block(self, mesh, block, state):
        state = {**self.d.defaults.get(block, {}), **{k: v for k, v in state.items() if v}}
        if invisible(block, self.d.v):
            return
        info = self.load_json("blockstates/" + block) or {}
        chosen = []
        for key, v in info.get("variants", {}).items():
            want = dict(p.split("=", 1) for p in key.split(",") if "=" in p)
            if all(str(state.get(k)) == x for k, x in want.items()):
                chosen = [v]
                break
        chosen += [p["apply"] for p in info.get("multipart", []) if self.matches(p.get("when", {}), state)]
        tints = self.block_tints(block, state)
        for v in chosen:
            v = v[0] if isinstance(v, list) else v
            way = model.mul(turn(0, -v.get("y", 0)), model.mul(turn(-v.get("x", 0)), turn(0, 0, -v.get("z", 0))))
            matrix = around(way, .5, .5, .5)
            lock = around(way, 8, 8, 8) if v.get("uvlock") else None
            self.add_elements(mesh, self.load_model(v["model"]), matrix, tints, lock)
        if block == "bell" and self.d.v >= (26, 1, 0):
            self.add_special(mesh, "bell", {}, model.IDENTITY)
        if mesh.empty and not self.special_block(mesh, block, state):
            self.add_crate(mesh, self.particle(chosen))

    def particle(self, chosen):
        for v in chosen:
            v = v[0] if isinstance(v, list) else v
            t = self.load_model(v["model"])["textures"]
            name = self.texture(t, t.get("particle"))
            if name:
                return self.sprite(name)
        return self.missing()

    def add_crate(self, mesh, sprite, matrix=model.IDENTITY):
        """A plain cube, for the few shapes this app does not know."""
        for side, corners in FACES.items():
            pts = [model.apply(matrix, c) for c in corners]
            mesh.quad(pts, ((0, 0), (0, 1), (1, 1), (1, 0)), sprite)

    # ---- items
    @staticmethod
    def tint(t):
        value = t.get("value", t.get("default", 0xFFFFFF))
        if isinstance(value, list):
            value = sum(int(c * 255) << s for c, s in zip(value, (16, 8, 0)))
        return int(value) & 0xFFFFFF

    def add_item(self, mesh, m, matrix, context, skin):
        """Follows an item file (items/*.json) down to what is shown for a plain item."""
        kind = model.short(m.get("type", ""))
        if "transformation" in m:
            matrix = model.mul(matrix, model.read_transformation(m["transformation"]))
        if kind == "model":
            tints = [self.grass() if model.short(t.get("type", "")) == "grass" else self.tint(t)
                     for t in m.get("tints", [])]
            self.add_item_model(mesh, m["model"], matrix, context, tints)
        elif kind == "composite":
            for x in m.get("models", []):
                self.add_item(mesh, x, matrix, context, skin)
        elif kind == "condition":
            self.add_item(mesh, m["on_false"], matrix, context, skin)
        elif kind == "select":
            pick = m.get("fallback")
            if model.short(m.get("property", "")) == "display_context":
                for c in m.get("cases", []):
                    when = c["when"] if isinstance(c["when"], list) else [c["when"]]
                    if context in when:
                        pick = c["model"]
            if pick:
                self.add_item(mesh, pick, matrix, context, skin)
        elif kind == "range_dispatch":
            low = [e["model"] for e in m.get("entries", []) if e.get("threshold", 0) <= 0]
            pick = low[-1] if low else m.get("fallback")
            if pick:
                self.add_item(mesh, pick, matrix, context, skin)
        elif kind == "special":
            what = m.get("model", {})
            name = model.short(what.get("type", ""))
            matrix = model.mul(self.shown(m.get("base", ""), context), matrix)
            if "transformation" not in m and self.d.v < (26, 1, 0):
                matrix = model.mul(matrix, SPECIAL_PLACE.get(name, model.IDENTITY))
            if not self.add_special(mesh, name, what, matrix, skin):
                t = self.load_model(m.get("base", ""))["textures"]
                self.add_crate(mesh, self.sprite(self.texture(t, t.get("particle")) or ""), matrix)

    def shown(self, name, context):
        """How a model is held, worn or laid down in a display context."""
        shown = self.load_model(name)["display"]
        # before 1.21.5 display entities forgot to mirror what the left hand holds
        left = context.endswith("lefthand")
        mirror = left and self.d.v >= (1, 21, 5)
        t = shown.get(context) or (shown.get(context.replace("left", "right")) if left else None)
        middle = model.translation(-.5, -.5, -.5)
        if not t:
            return middle
        x, y, z = (max(-80, min(80, v)) / 16 for v in t.get("translation", (0, 0, 0)))
        a, b, c = t.get("rotation", (0, 0, 0))
        if mirror:
            x, b, c = -x, -b, -c
        return model.mul(model.translation(x, y, z),
                         model.mul(turn(a, b, c), model.mul(model.scaling(*t.get("scale", (1, 1, 1))), middle)))

    def add_item_model(self, mesh, name, matrix, context, tints):
        m = self.load_model(name)
        matrix = model.mul(self.shown(name, context), matrix)
        if m["elements"]:
            self.add_elements(mesh, m, matrix, tints)
        elif m["flat"]:
            self.add_flat(mesh, m, matrix, tints)

    def build_item(self, mesh, item, context, skin=None):
        # since 1.20 items on display entities face the other way
        way = turn(0, 180) if self.d.v >= (1, 20, 0) else model.IDENTITY
        info = self.load_json("items/" + item)
        if info:
            self.add_item(mesh, info.get("model", {}), model.IDENTITY, context, skin)
        else:
            self.build_old_item(mesh, item, context, skin)
        if mesh.empty:
            return Mesh()
        return turned(mesh, way)

    def build_old_item(self, mesh, item, context, skin):
        """Before 1.21.4 the item's model was simply models/item/<id>."""
        name = "item/" + item
        kind, info = None, {}
        if item.endswith("chest") and item != "chest_minecart":
            kind, info = "chest", {"texture": {"chest": "normal"}.get(item, item.replace("_chest", ""))}
        elif item.endswith("shulker_box"):
            color = item[:-len("shulker_box")].rstrip("_")
            kind, info = "shulker_box", {"texture": "shulker" + ("_" + color if color else "")}
        elif re.fullmatch(r"\w+_(head|skull)", item):
            kind, info = "head", {"kind": item.rsplit("_", 1)[0]}
        elif item.endswith("_banner"):
            kind, info = "banner", {"color": item[:-7]}
        elif item.endswith("_bed"):
            kind, info = "bed", {"texture": item[:-4]}
        elif item in ("conduit", "shield", "decorated_pot") or (
                item == "trident" and context not in FLAT_CONTEXTS):
            kind = item
            name = "item/trident_in_hand" if item == "trident" else name
        elif item == "spyglass" and context not in FLAT_CONTEXTS:
            name = "item/spyglass_in_hand"
        if kind:
            place = model.mul(self.shown(name, context), SPECIAL_PLACE.get(kind, model.IDENTITY))
            self.add_special(mesh, kind, info, place, skin)
            return
        tints = []
        if item.startswith("leather_"):
            tints = [0xA06540]
        elif item in ("potion", "splash_potion", "lingering_potion", "tipped_arrow"):
            tints = [0x385DC6 if self.d.v >= (1, 20, 5) else 0xF800F8]
        else:
            tints = self.block_tints(item, {})
        self.add_item_model(mesh, name, model.IDENTITY, context, tints)

    # ---- text
    def load_glyphs(self):
        """{character: (picture, x, y, width, height on the picture, size, top, advance)}"""
        self.glyphs = {" ": (None, 0, 0, 0, 0, 1, 0, 4)}
        todo = (self.load_json("font/default") or {}).get("providers", [])[::-1]
        while todo:
            p = todo.pop()
            kind = model.short(p.get("type", ""))
            if kind == "reference" and p.get("filter", {}).get("uniform") is not True:
                todo += (self.load_json("font/" + model.short(p["id"])) or {}).get("providers", [])[::-1]
            elif kind == "space":
                for c, a in p.get("advances", {}).items():
                    self.glyphs[c] = (None, 0, 0, 0, 0, 1, 0, a)
            elif kind == "bitmap":
                name = model.short(p["file"])[:-4]
                im, rows = self.image(name), p["chars"]
                if im is None or not rows:
                    continue
                sprite = self.sprite(name)
                w, h = im.width() // len(rows[0]), im.height() // len(rows)
                size = p.get("height", 8) / h
                for j, row in enumerate(rows):
                    for i, c in enumerate(row):
                        if c in "\0 " or c in self.glyphs:
                            continue
                        wide = next((x + 1 for x in range(w - 1, -1, -1)
                                     if any(im.pixel(i * w + x, j * h + y) >> 24 for y in range(h))), 0)
                        self.glyphs[c] = (sprite, i * w, j * h, wide, h, size, 7 - p.get("ascent", 7),
                                          int(.5 + wide * size) + 1)

    def advance(self, c, style):
        g = self.glyphs.get(c)
        return (g[7] if g else 6) + (1 if style.get("bold") else 0)

    def text_lines(self, parts, width):
        """The styled characters of each line, split where the game splits them."""
        lines, line, size, space = [], [], 0, -1
        for p in parts:
            for c in p.get("text", ""):
                if c == "\n":
                    lines.append(line)
                    line, size, space = [], 0, -1
                    continue
                a = self.advance(c, p)
                if size + a > width and line:
                    if c == " ":
                        lines.append(line)
                        line, size, space = [], 0, -1
                        continue
                    if space >= 0:
                        lines.append(line[:space])
                        line = line[space + 1:]
                    else:
                        lines.append(line)
                        line = []
                    size, space = sum(self.advance(x, s) for x, s in line), -1
                if c == " ":
                    space = len(line)
                line.append((c, p))
                size += a
        return lines + [line]

    def build_text(self, mesh, p):
        if self.glyphs is None:
            self.load_glyphs()
        lines = self.text_lines(p["parts"], p.get("width", 200))
        widths = [sum(self.advance(c, s) for c, s in line) for line in lines]
        wide, high = max(widths), len(lines) * 10 - 1

        def quad(x0, y0, x1, y1, z, sprite, uv, color, lean=0.0):
            # text pixels -> blocks: 40 to a block, middle of the bottom edge at 0 0 0
            def at(x, y):
                return (.025 * (x + 1 - wide / 2), .025 * (high - y), z)

            u0, v0, u1, v1 = uv
            low = lean * .75
            mesh.quad((at(x0 + lean, y0), at(x0 - low, y1), at(x1 - low, y1), at(x1 + lean, y0)),
                      ((u0, v0), (u0, v1), (u1, v1), (u1, v0)), sprite, color, lit=False, clear=True)

        plain = (.25, .25, .75, .75)
        back = p.get("background", model.DEFAULT_BACKGROUND)
        if back >> 24:
            quad(-1, -1, wide, high, 0, self.atlas.white, plain, back)
        alpha = p.get("opacity", 255)
        if alpha < 26:          # the game shows nothing that faint
            return
        for n, (line, w) in enumerate(zip(lines, widths)):
            x = {"left": 0, "right": wide - w}.get(p.get("align"), wide / 2 - w / 2)
            y = n * 10
            for c, s in line:
                color = text_color(s.get("color", "white"))
                a = self.advance(c, s)
                g = self.glyphs.get(c)
                dark = (color & 0xFCFCFC) >> 2
                for shift, rgb, z in ((1, dark, .001), (0, color, .002)) if p.get("shadow") else ((0, color, .002),):
                    argb = alpha << 24 | rgb
                    for more in (0, 1) if s.get("bold") else (0,):
                        gx, gy = x + shift + more, y + shift
                        if g and g[0]:
                            sp, u, v, gw, gh, size, top = g[:7]
                            quad(gx, gy + top, gx + gw * size, gy + top + gh * size, z, sp,
                                 (u / sp.w, v / sp.h, (u + gw) / sp.w, (v + gh) / sp.h), argb,
                                 1.0 if s.get("italic") else 0.0)
                        elif not g:     # a letter outside the basic fonts: an empty box
                            for q in ((0, 0, 5, 1), (0, 7, 5, 8), (0, 1, 1, 7), (4, 1, 5, 7)):
                                quad(gx + q[0], gy + q[1], gx + q[2], gy + q[3], z, self.atlas.white, plain, argb)
                    if s.get("strikethrough"):
                        quad(x + shift - 1, y + shift + 3.5, x + shift + a, y + shift + 4.5, z,
                             self.atlas.white, plain, argb)
                    if s.get("underlined"):
                        quad(x + shift - 1, y + shift + 8, x + shift + a, y + shift + 9, z,
                             self.atlas.white, plain, argb)
                x += a

    # ---- pieces
    def mesh(self, node):
        """The look of a piece, before its own transformation. Made once and kept."""
        p = node.props
        look = {k: p.get(k) for k in {"block": ("block", "state"), "item": ("item", "context"),
                                      "head": ("owner", "texture", "context"),
                                      "text": ("parts", "width", "align", "background", "opacity", "shadow"),
                                      }[node.kind]}
        skin = self.skins.get((p.get("owner", ""), p.get("texture", ""))) if node.kind == "head" else None
        key = node.kind + json.dumps(look, sort_keys=True) + ("+" if skin else "")
        m = self.meshes.get(key)
        if m is None:
            m = Mesh()
            try:
                if node.kind == "block":
                    self.build_block(m, p["block"], p.get("state", {}))
                elif node.kind == "item":
                    m = self.build_item(m, p["item"], p.get("context", "none"))
                elif node.kind == "head":
                    sprite = None
                    if skin:
                        name = "skin:" + key
                        sprite = self.atlas.sprites.get(name) or self.atlas.add(name, skin)
                    m = self.build_item(m, "player_head", p.get("context", "none"), sprite)
                else:
                    self.build_text(m, p)
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                m = Mesh()      # a model file in a form this app does not know
            if m.empty:
                # still something to see and grab
                if node.kind == "text":
                    m.quad(((-.1, 0, 0), (.1, 0, 0), (.1, .25, 0), (-.1, .25, 0)), ((0, 0),) * 4,
                           self.atlas.white, 0x40FFFFFF, lit=False)
                else:
                    self.add_crate(m, self.missing(), around(model.scaling(.5, .5, .5), .5, .5, .5)
                                   if node.kind == "block" else model.mul(model.scaling(.5, .5, .5),
                                                                          model.translation(-.5, -.5, -.5)))
            self.meshes[key] = m
        return m


def text_color(c):
    if c in TEXT_COLORS:
        return TEXT_COLORS[c]
    return int(c[1:], 16) & 0xFFFFFF if re.fullmatch(r"#[0-9a-fA-F]{1,6}", str(c)) else 0xFFFFFF


def turned(mesh, m):
    """The mesh after a turn."""
    out = Mesh()
    for name in ("solid", "clear"):
        a, b = getattr(mesh, name), getattr(out, name)
        for i in range(0, len(a), FLOATS):
            b.extend(model.apply(m, a[i:i + 3]))
            b.extend(model.direction(m, a[i + 3:i + 6]))
            b.extend(a[i + 6:i + FLOATS])
    out.triangles = [tuple(model.apply(m, p) for p in t) for t in mesh.triangles]
    for i in range(3):
        out.low[i] = min(p[i] for t in out.triangles for p in t)
        out.high[i] = max(p[i] for t in out.triangles for p in t)
    return out
