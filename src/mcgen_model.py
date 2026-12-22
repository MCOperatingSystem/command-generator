# SPDX-License-Identifier: GPL-3.0-or-later
"""3D models made of display entities: the pieces and groups, their movement, and the
commands and data packs made from them. No Qt here, so it can be tested on its own.

Matrices are lists of 16 numbers, row by row, which is also how Minecraft writes a
display entity's transformation."""

import copy
import io
import json
import math
import re
import zipfile

import mcgen_format as fmt

DISPLAYS = (1, 19, 4)              # first version with display entities
COMMAND_LIMIT = 32500              # what fits in a command block
CONTEXTS = ["none", "head", "gui", "ground", "fixed", "thirdperson_righthand",
            "thirdperson_lefthand", "firstperson_righthand", "firstperson_lefthand"]
BILLBOARDS = ["fixed", "vertical", "horizontal", "center"]
KINDS = ("group", "block", "item", "text", "head")
DEFAULT_BACKGROUND = 0x40000000

IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


# ---- matrices --------------------------------------------------------------
def mul(a, b):
    return [a[r] * b[c] + a[r + 1] * b[c + 4] + a[r + 2] * b[c + 8] + a[r + 3] * b[c + 12]
            for r in (0, 4, 8, 12) for c in range(4)]


def translation(x, y, z):
    return [1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z, 0.0, 0.0, 0.0, 1.0]


def scaling(x, y, z):
    return [x, 0.0, 0.0, 0.0, 0.0, y, 0.0, 0.0, 0.0, 0.0, z, 0.0, 0.0, 0.0, 0.0, 1.0]


def axis_rotation(axis, degrees):
    """Rotation around any axis (a unit vector)."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    x, y, z = axis
    t = 1 - c
    return [t * x * x + c, t * x * y - s * z, t * x * z + s * y, 0.0,
            t * x * y + s * z, t * y * y + c, t * y * z - s * x, 0.0,
            t * x * z - s * y, t * y * z + s * x, t * z * z + c, 0.0,
            0.0, 0.0, 0.0, 1.0]


def euler_matrix(rot):
    """Turned around X first, then Y, then Z."""
    return mul(axis_rotation((0, 0, 1), rot[2]),
               mul(axis_rotation((0, 1, 0), rot[1]), axis_rotation((1, 0, 0), rot[0])))


def matrix_euler(m, near=(0.0, 0.0, 0.0)):
    """The angles of a rotation matrix, as close as possible to `near` (so turning a
    piece further and further counts on past 180 degrees)."""
    sy = max(-1.0, min(1.0, -m[8]))
    y = math.asin(sy)
    if abs(sy) < 0.999999:
        x, z = math.atan2(m[9], m[10]), math.atan2(m[4], m[0])
    else:
        # looking straight along: X and Z turn the same way, keep Z where it was
        z = math.radians(near[2])
        x = (z + math.atan2(m[1], m[2]) if sy > 0 else math.atan2(-m[1], -m[2]) - z)
    first = [math.degrees(v) for v in (x, y, z)]
    best = None
    for angles in (first, [first[0] + 180, 180 - first[1], first[2] + 180]):
        got = [a + 360 * round((n - a) / 360) for a, n in zip(angles, near)]
        far = sum(abs(g - n) for g, n in zip(got, near))
        if best is None or far < best[0] - 1e-6:
            best = (far, got)
    return best[1]


def apply(m, p):
    x, y, z = p
    return (m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11])


def direction(m, d):
    x, y, z = d
    return (m[0] * x + m[1] * y + m[2] * z, m[4] * x + m[5] * y + m[6] * z,
            m[8] * x + m[9] * y + m[10] * z)


def determinant(m):
    return (m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8])
            + m[2] * (m[4] * m[9] - m[5] * m[8]))


def inverse(m):
    """Inverse of a matrix without perspective, or None if it is squashed flat."""
    d = determinant(m)
    if abs(d) < 1e-15:
        return None
    a = [(m[5] * m[10] - m[6] * m[9]) / d, (m[2] * m[9] - m[1] * m[10]) / d,
         (m[1] * m[6] - m[2] * m[5]) / d,
         (m[6] * m[8] - m[4] * m[10]) / d, (m[0] * m[10] - m[2] * m[8]) / d,
         (m[2] * m[4] - m[0] * m[6]) / d,
         (m[4] * m[9] - m[5] * m[8]) / d, (m[1] * m[8] - m[0] * m[9]) / d,
         (m[0] * m[5] - m[1] * m[4]) / d]
    t = (m[3], m[7], m[11])
    return [a[0], a[1], a[2], -(a[0] * t[0] + a[1] * t[1] + a[2] * t[2]),
            a[3], a[4], a[5], -(a[3] * t[0] + a[4] * t[1] + a[5] * t[2]),
            a[6], a[7], a[8], -(a[6] * t[0] + a[7] * t[1] + a[8] * t[2]), 0.0, 0.0, 0.0, 1.0]


def linear(m):
    """The matrix without its movement."""
    return [m[0], m[1], m[2], 0.0, m[4], m[5], m[6], 0.0, m[8], m[9], m[10], 0.0,
            0.0, 0.0, 0.0, 1.0]


def split_rotation(m):
    """(rotation matrix, scale) of a matrix that only turns and scales, else None."""
    cols = [(m[i], m[4 + i], m[8 + i]) for i in range(3)]
    size = [math.sqrt(sum(v * v for v in c)) for c in cols]
    if min(size) < 1e-9:
        return None
    unit = [[v / s for v in c] for c, s in zip(cols, size)]
    for i, j in ((0, 1), (0, 2), (1, 2)):
        if abs(sum(a * b for a, b in zip(unit[i], unit[j]))) > 1e-4:
            return None
    if determinant(m) < 0:
        unit[0] = [-v for v in unit[0]]
        size[0] = -size[0]
    return ([unit[0][0], unit[1][0], unit[2][0], 0.0, unit[0][1], unit[1][1], unit[2][1], 0.0,
             unit[0][2], unit[1][2], unit[2][2], 0.0, 0.0, 0.0, 0.0, 1.0], size)


def quaternion(m):
    """x, y, z, w of a rotation matrix."""
    t = m[0] + m[5] + m[10]
    if t > 0:
        s = math.sqrt(t + 1) * 2
        return [(m[9] - m[6]) / s, (m[2] - m[8]) / s, (m[4] - m[1]) / s, s / 4]
    if m[0] > m[5] and m[0] > m[10]:
        s = math.sqrt(1 + m[0] - m[5] - m[10]) * 2
        return [s / 4, (m[1] + m[4]) / s, (m[2] + m[8]) / s, (m[9] - m[6]) / s]
    if m[5] > m[10]:
        s = math.sqrt(1 + m[5] - m[0] - m[10]) * 2
        return [(m[1] + m[4]) / s, s / 4, (m[6] + m[9]) / s, (m[2] - m[8]) / s]
    s = math.sqrt(1 + m[10] - m[0] - m[5]) * 2
    return [(m[2] + m[8]) / s, (m[6] + m[9]) / s, s / 4, (m[4] - m[1]) / s]


def quaternion_matrix(q):
    n = math.sqrt(sum(v * v for v in q)) or 1.0
    x, y, z, w = (v / n for v in q)
    return [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0.0,
            2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0.0,
            2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0.0,
            0.0, 0.0, 0.0, 1.0]


# ---- pieces and groups -----------------------------------------------------
class Node:
    """A piece (block, item, text, player head) or a group of them."""

    def __init__(self, kind, name="", **props):
        self.kind = kind
        self.name = name
        self.props = props
        self.pos = [0.0, 0.0, 0.0]
        self.rot = [0.0, 0.0, 0.0]
        self.scale = [1.0, 1.0, 1.0]
        # the point it turns and grows around: a block's middle, or its own origin
        self.pivot = [0.5, 0.5, 0.5] if kind == "block" else [0.0, 0.0, 0.0]
        self.base = None        # slanted shape that turning and scaling cannot describe
        self.keys = {}          # tick -> {"pos", "rot", "scale"}
        self.hidden = False
        self.children = []
        self.parent = None

    def add(self, child, index=None):
        child.parent = self
        self.children.insert(len(self.children) if index is None else index, child)
        return child

    def remove(self):
        if self.parent:
            self.parent.children.remove(self)
            self.parent = None

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def pieces(self):
        return [n for n in self.walk() if n.kind != "group"]

    def pose(self, tick=None, smooth=False):
        """(pos, rot, scale), at a moment of the animation if a tick is given."""
        if tick is None or not self.keys:
            return self.pos, self.rot, self.scale
        ticks = sorted(self.keys)
        if tick <= ticks[0]:
            k = self.keys[ticks[0]]
            return k["pos"], k["rot"], k["scale"]
        if tick >= ticks[-1]:
            k = self.keys[ticks[-1]]
            return k["pos"], k["rot"], k["scale"]
        b = next(t for t in ticks if t > tick)
        a = ticks[ticks.index(b) - 1]
        f = (tick - a) / (b - a)
        if smooth:
            f = f * f * (3 - 2 * f)
        ka, kb = self.keys[a], self.keys[b]
        return tuple([x + (y - x) * f for x, y in zip(ka[p], kb[p])]
                     for p in ("pos", "rot", "scale"))

    def local(self, tick=None, smooth=False):
        pos, rot, scale = self.pose(tick, smooth)
        px, py, pz = self.pivot
        m = mul(translation(pos[0] + px, pos[1] + py, pos[2] + pz),
                mul(euler_matrix(rot), scaling(*scale)))
        if self.base:
            m = mul(m, self.base)
        return mul(m, translation(-px, -py, -pz))

    def world(self, tick=None, smooth=False):
        m = self.local(tick, smooth)
        if self.parent:
            m = mul(self.parent.world(tick, smooth), m)
        return m

    def pivot_world(self, tick=None, smooth=False):
        return apply(self.world(tick, smooth), self.pivot)

    def split(self, m, near=None, keep=False):
        """The pos, rot, scale and base that make this local matrix. keep: with the base
        it has (every moment of an animation shares it), or None if that can't be."""
        a = linear(m)
        moved = direction(a, self.pivot)
        pos = [m[3 + 4 * i] + moved[i] - self.pivot[i] for i in range(3)]
        base = None
        parts = split_rotation(a) if not (keep and self.base) else None
        if parts is None and self.base:
            undo = inverse(self.base)
            parts = split_rotation(mul(a, undo)) if undo else None
            base = self.base
        if parts is None and keep:
            return None
        if parts is None:
            return pos, [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], a
        return pos, matrix_euler(parts[0], near or self.rot), parts[1], base

    def set_local(self, m):
        self.pos, self.rot, self.scale, self.base = self.split(m)

    def set_key(self, tick, pose):
        """Remembers a pose for a moment of the animation."""
        if not self.keys and tick > 0:
            self.keys[0] = self.copy_pose((self.pos, self.rot, self.scale))
        self.keys[tick] = self.copy_pose(pose)

    @staticmethod
    def copy_pose(pose):
        return dict(zip(("pos", "rot", "scale"), (list(p) for p in pose)))

    def move_to(self, parent, index=None, smooth=False):
        """Puts it in another group without moving it on screen, animation included."""
        def line(n):
            while n:
                yield n
                n = n.parent

        ticks = {t for n in (*line(self), *line(parent)) for t in n.keys}
        rest = self.world()
        worlds = {t: self.world(t, smooth) for t in ticks}
        if self.parent is parent and index is not None and parent.children.index(self) < index:
            index -= 1
        self.remove()
        parent.add(self, index)
        undo = inverse(parent.world())
        if undo:
            self.set_local(mul(undo, rest))
        keys, near = {}, self.rot
        for t in sorted(ticks):
            undo = inverse(parent.world(t, smooth))
            pose = self.split(mul(undo, worlds[t]), near, keep=True) if undo else None
            if pose:
                keys[t] = self.copy_pose(pose)
                near = pose[1]
        self.keys = keys

    def set_pivot(self, pivot):
        """Moves the turning point without moving the piece."""
        offset = [a - b for a, b in zip(pivot, self.pivot)]
        base = self.base or IDENTITY

        def shift(pos, rot, scale):
            d = direction(mul(mul(euler_matrix(rot), scaling(*scale)), base), offset)
            return [p + v - o for p, v, o in zip(pos, d, offset)]

        self.pos = shift(self.pos, self.rot, self.scale)
        for k in self.keys.values():
            k["pos"] = shift(k["pos"], k["rot"], k["scale"])
        self.pivot = [float(v) for v in pivot]

    def to_dict(self):
        d = {"kind": self.kind, "name": self.name, "pos": self.pos, "rot": self.rot,
             "scale": self.scale, "pivot": self.pivot}
        if self.props:
            d["props"] = self.props
        if self.base:
            d["base"] = self.base
        if self.keys:
            d["keys"] = {str(t): k for t, k in self.keys.items()}
        if self.hidden:
            d["hidden"] = True
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        return copy.deepcopy(d)

    @classmethod
    def from_dict(cls, d):
        if d.get("kind") not in KINDS:
            raise ValueError(f"unknown piece: {d.get('kind')}")

        def numbers(v, count):
            v = [float(x) for x in v]
            if len(v) != count or not all(math.isfinite(x) for x in v):
                raise ValueError("bad numbers")
            return v

        n = cls(d["kind"], str(d.get("name", "")), **copy.deepcopy(d.get("props", {})))
        n.pos, n.rot = numbers(d["pos"], 3), numbers(d["rot"], 3)
        n.scale, n.pivot = numbers(d["scale"], 3), numbers(d["pivot"], 3)
        n.base = numbers(d["base"], 16) if d.get("base") else None
        n.keys = {int(t): {p: numbers(k[p], 3) for p in ("pos", "rot", "scale")}
                  for t, k in d.get("keys", {}).items()}
        n.hidden = bool(d.get("hidden"))
        for c in d.get("children", []):
            n.add(cls.from_dict(c))
        return n


def new_piece(kind, what="", **more):
    """A piece as the editor adds it."""
    if kind == "block":
        return Node("block", what, block=what, state=more.get("state", {}))
    if kind == "item":
        return Node("item", what, item=what, context="none")
    if kind == "head":
        return Node("head", what or "head", owner=what, texture=more.get("texture", ""), context="none")
    if kind == "text":
        return Node("text", "text", parts=[{"text": what or "Text"}], width=200, align="center",
                    background=DEFAULT_BACKGROUND, opacity=255, shadow=False, see_through=False)
    return Node("group", what or "Group")


class Project:
    def __init__(self, name="My model"):
        self.name = name
        self.root = Node("group", "root")
        self.length = 40        # ticks
        self.step = 2           # ticks between two poses sent to the game
        self.loop = True
        self.smooth = False

    @property
    def animated(self):
        return any(n.keys for n in self.root.walk())

    def to_dict(self):
        return {"format": "mcos-model", "version": 1, "name": self.name, "length": self.length,
                "step": self.step, "loop": self.loop, "smooth": self.smooth,
                "nodes": [c.to_dict() for c in self.root.children]}

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict) or d.get("format") != "mcos-model":
            raise ValueError("not a model file")
        p = cls(str(d.get("name", "My model")))
        p.length = max(1, int(d.get("length", 40)))
        p.step = max(1, int(d.get("step", 2)))
        p.loop, p.smooth = bool(d.get("loop", True)), bool(d.get("smooth", False))
        for n in d.get("nodes", []):
            p.root.add(Node.from_dict(n))
        return p

    def save(self):
        return json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def load(cls, text):
        """ValueError if the text is not a model file."""
        try:
            return cls.from_dict(json.loads(text))
        except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as e:
            raise ValueError("damaged model file") from e


# ---- commands --------------------------------------------------------------
def slug(name):
    """A name Minecraft takes for tags and data packs."""
    s = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    return s or "model"


def number(x):
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return ("0" if s in ("-0", "") else s) + "f"


def floats(values):
    return fmt.Raw("[" + ",".join(number(v) for v in values) + "]")


def signed(argb):
    argb &= 0xFFFFFFFF
    return argb - (1 << 32) if argb >= 1 << 31 else argb


def transformation(m, parts=False):
    """A display entity's transformation. As parts when it moves: the game then turns it
    along the shortest way instead of working the parts out itself."""
    if parts:
        s = split_rotation(m)
        if s:
            return {"translation": floats((m[3], m[7], m[11])),
                    "left_rotation": floats(quaternion(s[0])), "scale": floats(s[1]),
                    "right_rotation": floats((0, 0, 0, 1))}
    return floats(m)


def item_stack(item, v, extra=None):
    components = fmt.has(v, "components")
    d = {"id": fmt.ns(item)}
    if components:
        d["count"] = 1
    else:
        d["Count"] = fmt.Raw("1b")
    if extra:
        d["components" if components else "tag"] = extra
    return d


def head_stack(props, v):
    owner, texture = props.get("owner", ""), props.get("texture", "")
    extra = None
    if fmt.has(v, "components"):
        if texture:
            extra = {"minecraft:profile": {"properties": [{"name": "textures", "value": texture}]}}
        elif owner:
            extra = {"minecraft:profile": {"name": owner}}
    elif texture:
        # the game wants an id with it; any will do, but the same for the same skin
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(texture)) & 0x7FFFFFFF
        extra = {"SkullOwner": {"Id": fmt.Raw(f"[I;{seed},{seed ^ 0x55555},{len(texture)},1]"),
                                "Properties": {"textures": [{"Value": texture}]}}}
    elif owner:
        extra = {"SkullOwner": owner}
    return item_stack("player_head", v, extra)


def piece_nbt(node, d, matrix, tags=(), parts=False):
    """One display entity, without its place in the world. d: the version's VersionData."""
    p, v = node.props, d.v
    out = {}
    if node.kind == "block":
        out["id"] = "minecraft:block_display"
        name, properties = ("id", "properties") if fmt.has(v, "state_ids") else ("Name", "Properties")
        state = {name: fmt.ns(p["block"])}
        usual = d.defaults.get(p["block"], {})
        chosen = {k: x for k, x in p.get("state", {}).items() if x and usual.get(k) != x}
        if chosen:
            state[properties] = chosen
        out["block_state"] = state
    elif node.kind == "text":
        out["id"] = "minecraft:text_display"
        out["text"] = fmt.text_value(p["parts"], v)
        if p.get("width", 200) != 200:
            out["line_width"] = int(p["width"])
        if p.get("align", "center") != "center":
            out["alignment"] = p["align"]
        if p.get("background", DEFAULT_BACKGROUND) != DEFAULT_BACKGROUND:
            out["background"] = signed(p["background"])
        if p.get("opacity", 255) != 255:
            o = int(p["opacity"])
            out["text_opacity"] = fmt.Raw(f"{o - 256 if o > 127 else o}b")
        for k in ("shadow", "see_through"):
            if p.get(k):
                out[k] = True
    else:
        out["id"] = "minecraft:item_display"
        if node.kind == "head":
            out["item"] = head_stack(p, v)
        else:
            extra = p.get("extra") if p.get("extra_new") == fmt.has(v, "components") else None
            out["item"] = item_stack(p["item"], v, raw_values(extra) if extra else None)
        if p.get("context", "none") != "none":
            out["item_display"] = p["context"]
    if p.get("billboard", "fixed") != "fixed":
        out["billboard"] = p["billboard"]
    if p.get("brightness") is not None:
        out["brightness"] = {"sky": int(p["brightness"]), "block": int(p["brightness"])}
    if p.get("glow"):
        out["Glowing"] = True
        out["glow_color_override"] = int(p["glow"].lstrip("#"), 16)
    if p.get("view_range", 1.0) != 1.0:
        out["view_range"] = fmt.Raw(number(p["view_range"]))
    if tags:
        out["Tags"] = list(tags)
    out["transformation"] = transformation(matrix, parts)
    return out


def summon_commands(project, d, where="~ ~ ~", limit=COMMAND_LIMIT):
    """The /summon commands (no slash) for the model as it stands. Big models need more
    than one; the later ones find the first by its tag, so they line up from anywhere."""
    tag = slug(project.name)
    pieces = [fmt.snbt(piece_nbt(n, d, n.world(), (tag,))) for n in project.root.pieces()]
    if not pieces:
        return []
    head = f'{{Tags:["{tag}","{tag}.root"],Passengers:['
    first = f"summon minecraft:block_display {where} {head}"
    after = (f"execute at @e[tag={tag}.root,sort=nearest,limit=1] run "
             f'summon minecraft:block_display ~ ~ ~ {{Tags:["{tag}"],Passengers:[')
    out, now, size = [], [], len(first) + 2
    for p in pieces:
        if now and limit and size + len(p) + 1 > limit:
            out.append((after if out else first) + ",".join(now) + "]}")
            now, size = [], len(after) + 2
        now.append(p)
        size += len(p) + 1
    out.append((after if out else first) + ",".join(now) + "]}")
    return out


def frames(project):
    """{tick: [(piece number, matrix, ticks to get there)]} for the moving pieces."""
    pieces = project.root.pieces()
    out = {}

    def pose(t):
        return [n.world(t, project.smooth) for n in pieces]

    def still(a, b):
        return all(abs(x - y) < 5e-5 for x, y in zip(a, b))

    start = before = pose(0)
    # an animation that ends elsewhere than it began has to bring everything back
    stray = [not still(a, b) for a, b in zip(start, pose(project.length))]
    for t in range(0, project.length, project.step):
        end = min(t + project.step, project.length)
        now = pose(end)
        moved = [(i, m, end - t) for i, m in enumerate(now)
                 if not still(before[i], m) or (t == 0 and stray[i])]
        if moved:
            out[t] = moved
        before = now
    return out


def datapack(project, d):
    """{path: text} of a data pack that places the model, takes it away and plays its
    animation. Every placed copy plays by itself."""
    ns = slug(project.name)
    fn = "function" if d.v >= (1, 21, 0) else "functions"
    pieces = project.root.pieces()
    moving = frames(project) if project.animated else {}
    movers = {i for f in moving.values() for i, _m, _t in f}
    nbt = []
    for i, n in enumerate(pieces):
        tags = [ns] + ([f"{ns}.{i}"] if i in movers else [])
        nbt.append(piece_nbt(n, d, n.world(0, project.smooth), tags, parts=i in movers))
    root_tags = [ns, f"{ns}.root"] + ([f"{ns}.play"] if moving else [])
    major, minor = d.pack
    pack = {"description": project.name}
    if major >= 88:
        pack["min_format"], pack["max_format"] = [major, minor], [major, minor]
    else:
        pack["pack_format"] = major
    root = f"@e[type=minecraft:block_display,tag={ns}.root"
    near = f"{root},sort=nearest,limit=1]"
    files = {"pack.mcmeta": json.dumps({"pack": pack}, ensure_ascii=False, indent=2)}

    def function(name, *lines):
        files[f"data/{ns}/{fn}/{name}.mcfunction"] = "\n".join(lines) + "\n"

    function("summon", "summon minecraft:block_display ~ ~ ~ "
             + fmt.snbt({"Tags": root_tags, "Passengers": nbt}))
    function("remove", f"execute as {near} on passengers run kill @s", f"kill {near}")
    function("remove_all", f"kill @e[tag={ns}]")
    if moving:
        score = f"{ns}.time"
        function("load", f"scoreboard objectives add {score} dummy")
        function("tick", f"execute as {root},tag={ns}.play] run function {ns}:step")
        function("step", f"scoreboard players add @s {score} 0",
                 *[f"execute if score @s {score} matches {t} run function {ns}:frame/{t}"
                   for t in moving],
                 f"scoreboard players add @s {score} 1",
                 f"execute if score @s {score} matches {project.length}.. run function {ns}:end")
        function("end", f"scoreboard players set @s {score} 0",
                 *([] if project.loop else [f"tag @s remove {ns}.play"]))
        for t, moved in moving.items():
            function(f"frame/{t}", *[
                f"execute on passengers if entity @s[tag={ns}.{i}] run data merge entity @s "
                + fmt.snbt({"start_interpolation": 0, "interpolation_duration": ticks,
                            "transformation": transformation(m, True)})
                for i, m, ticks in moved])
        function("play", f"tag {near} add {ns}.play")
        function("stop", f"tag {near} remove {ns}.play")
        function("play_all", f"tag {root}] add {ns}.play")
        function("stop_all", f"tag {root}] remove {ns}.play")
        for tag in ("load", "tick"):
            files[f"data/minecraft/tags/{fn}/{tag}.json"] = json.dumps({"values": [f"{ns}:{tag}"]})
    return files


def datapack_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


# ---- reading commands back -------------------------------------------------
class SnbtError(ValueError):
    pass


_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?[bBsSlLfFdD]?$")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "s": " ", "b": "\b", "f": "\f"}


class Num(float):
    """A number that remembers how it was written (1b, 0.5f)."""

    def __new__(cls, text):
        n = super().__new__(cls, text.rstrip("bBsSlLfFdD"))
        n.text = text
        return n


class SnbtReader:
    def __init__(self, text, at=0):
        self.s, self.i = text, at

    def skip(self):
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def peek(self):
        self.skip()
        if self.i >= len(self.s):
            raise SnbtError("the command is cut off")
        return self.s[self.i]

    def take(self, c):
        if self.peek() != c:
            raise SnbtError(f"expected {c} at character {self.i + 1}, found {self.s[self.i]}")
        self.i += 1

    def string(self):
        q = self.peek()
        if q not in "\"'":
            start = self.i
            while self.i < len(self.s) and (self.s[self.i].isalnum() or self.s[self.i] in "._+-"):
                self.i += 1
            if self.i == start:
                raise SnbtError(f"unexpected {q} at character {self.i + 1}")
            return self.s[start:self.i], False
        self.i += 1
        out = []
        while True:
            if self.i >= len(self.s):
                raise SnbtError("a text in quotes never ends")
            c = self.s[self.i]
            self.i += 1
            if c == q:
                return "".join(out), True
            if c == "\\" and self.i < len(self.s):
                c = self.s[self.i]
                self.i += 1
                if c in "ux":
                    n = 4 if c == "u" else 2
                    try:
                        c = chr(int(self.s[self.i:self.i + n], 16))
                    except ValueError as e:
                        raise SnbtError("bad \\u in a text") from e
                    self.i += n
                else:
                    c = _ESCAPES.get(c, c)
            out.append(c)

    def value(self):
        c = self.peek()
        if c == "{":
            self.i += 1
            out = {}
            while self.peek() != "}":
                k = self.string()[0]
                self.take(":")
                out[k] = self.value()
                if self.peek() != "}":
                    self.take(",")
            self.i += 1
            return out
        if c == "[":
            self.i += 1
            kind = None
            if self.s[self.i:self.i + 2] in ("I;", "B;", "L;"):
                kind = self.s[self.i]
                self.i += 2
            out = TypedList(kind)
            while self.peek() != "]":
                out.append(self.value())
                if self.peek() != "]":
                    self.take(",")
            self.i += 1
            return out
        text, quoted = self.string()
        if not quoted:
            if text in ("true", "false"):
                return text == "true"
            if _NUMBER.match(text):
                return Num(text)
        return text


class TypedList(list):
    def __init__(self, kind=None):
        super().__init__()
        self.kind = kind        # I, B or L for [I;1,2]


def raw_values(x):
    """Read values as fmt.snbt() writes them back, numbers exactly as they were."""
    if isinstance(x, dict) and set(x) == {"$raw"}:
        return fmt.Raw(x["$raw"])
    if isinstance(x, dict):
        return {k: raw_values(v) for k, v in x.items()}
    if isinstance(x, list):
        return [raw_values(v) for v in x]
    return x


def keep_values(x):
    """Read values in a form a model file can hold."""
    if isinstance(x, Num):
        return {"$raw": x.text}
    if isinstance(x, TypedList) and x.kind:
        return {"$raw": f"[{x.kind};" + ",".join(v.text for v in x if isinstance(v, Num)) + "]"}
    if isinstance(x, dict):
        return {k: keep_values(v) for k, v in x.items()}
    if isinstance(x, list):
        return [keep_values(v) for v in x]
    return x


def short(i):
    return str(i).replace("minecraft:", "")


def read_transformation(t):
    if t is None:
        return list(IDENTITY)
    if isinstance(t, list):
        if len(t) != 16:
            raise SnbtError("a transformation needs 16 numbers")
        m = [float(x) for x in t]
        w = m[15] or 1.0
        return [x / w for x in m[:12]] + [0.0, 0.0, 0.0, 1.0]

    def rotation(r):
        if r is None:
            return IDENTITY
        if isinstance(r, dict):
            axis = [float(x) for x in r.get("axis", (0, 1, 0))]
            n = math.sqrt(sum(x * x for x in axis)) or 1.0
            return axis_rotation([x / n for x in axis], math.degrees(float(r.get("angle", 0))))
        return quaternion_matrix([float(x) for x in r])

    move = [float(x) for x in t.get("translation", (0, 0, 0))]
    size = [float(x) for x in t.get("scale", (1, 1, 1))]
    return mul(translation(*move), mul(rotation(t.get("left_rotation")),
                                       mul(scaling(*size), rotation(t.get("right_rotation")))))


STYLES = ("bold", "italic", "underlined", "strikethrough", "obfuscated")


def read_text(t, style=None):
    """A text component as a flat list of styled parts."""
    style = dict(style or {})
    if isinstance(t, list):
        out = []
        for i, x in enumerate(t):
            got = read_text(x, style)
            if i == 0 and isinstance(x, dict):
                style = {**style, **{k: x[k] for k in ("color",) + STYLES if k in x}}
            out += got
        return out
    if isinstance(t, dict):
        for k in ("color",) + STYLES:
            if k in t:
                style[k] = t[k] if k == "color" else bool(t[k])
        out = read_text(str(t.get("text", t.get("translate", t.get("", "")))), style)
        return out + read_text(list(t.get("extra", [])), style)
    text = t.text if isinstance(t, Num) else str(t)
    return [{"text": text, **style}] if text else []


def read_piece(e):
    """One display entity's data as a piece, or None if it shows nothing."""
    kind = short(e.get("id", ""))
    if kind == "block_display":
        state = e.get("block_state", {})
        state = {"Name": state} if isinstance(state, str) else state
        block = short(state.get("id", state.get("Name", "air")))
        if block == "air":
            return None
        props = {k: (v.text if isinstance(v, Num) else str(v).lower() if isinstance(v, bool) else v)
                 for k, v in state.get("properties", state.get("Properties", {})).items()}
        n = new_piece("block", block, state=props)
    elif kind == "item_display":
        stack = e.get("item", {})
        item = short(stack.get("id", "air"))
        if item == "air":
            return None
        extra = stack.get("components", stack.get("tag")) or {}
        if item == "player_head":
            owner, texture = read_profile(extra)
            n = new_piece("head", owner, texture=texture)
        else:
            n = new_piece("item", item)
            if extra:
                n.props["extra"] = keep_values(extra)
                n.props["extra_new"] = "components" in stack
        context = e.get("item_display", "none")
        n.props["context"] = context if context in CONTEXTS else "none"
    elif kind == "text_display":
        t = e.get("text", "")
        if isinstance(t, str) and t[:1] in '{["':
            try:
                t = json.loads(t)       # before 1.21.5 text was JSON in a string
            except ValueError:
                pass
        n = new_piece("text")
        n.props["parts"] = read_text(t) or [{"text": " "}]
        n.name = "".join(p["text"] for p in n.props["parts"])[:30].replace("\n", " ") or "text"
        n.props["width"] = int(e.get("line_width", 200))
        align = e.get("alignment", "center")
        n.props["align"] = align if align in ("left", "right", "center") else "center"
        if not e.get("default_background"):
            n.props["background"] = int(e.get("background", DEFAULT_BACKGROUND)) & 0xFFFFFFFF
        n.props["opacity"] = int(e.get("text_opacity", 255)) & 255
        n.props["shadow"] = bool(e.get("shadow"))
        n.props["see_through"] = bool(e.get("see_through"))
    else:
        return None
    if e.get("billboard", "fixed") in BILLBOARDS[1:]:
        n.props["billboard"] = e["billboard"]
    if isinstance(e.get("brightness"), dict):
        n.props["brightness"] = max(int(e["brightness"].get("sky", 0)), int(e["brightness"].get("block", 0)))
    if e.get("Glowing"):
        n.props["glow"] = f"#{int(e.get('glow_color_override', 0xFFFFFF)) & 0xFFFFFF:06x}"
    if "view_range" in e:
        n.props["view_range"] = float(e["view_range"])
    m = read_transformation(e.get("transformation"))
    if len(e.get("Rotation", [])) == 2:
        yaw, pitch = (float(x) for x in e["Rotation"])
        m = mul(mul(axis_rotation((0, 1, 0), -yaw), axis_rotation((1, 0, 0), pitch)), m)
    n.set_local(m)
    return n


def read_profile(extra):
    """(player name, skin texture) of a head item, old or new style."""
    p = extra.get("minecraft:profile", extra.get("profile", extra.get("SkullOwner", "")))
    if not isinstance(p, dict):
        return str(p), ""
    texture = ""
    props = p.get("properties", p.get("Properties", []))
    if isinstance(props, dict):
        found = props.get("textures", [])
        texture = str(found[0].get("Value", "")) if found else ""
    else:
        for x in props:
            if x.get("name") == "textures":
                texture = str(x.get("value", ""))
    return str(p.get("name", p.get("Name", ""))), texture


_SUMMON = re.compile(r"\bsummon\s+(?:minecraft:)?(block_display|item_display|text_display)\b")
_COORD = re.compile(r"\s*([~^]?)(-?[\d.]*)(?=[\s{]|$)")


def read_commands(text):
    """The pieces of every /summon ..._display in the text. ValueError if there are none
    or one is damaged."""
    out, origin = [], None
    at = 0
    while True:
        m = _SUMMON.search(text, at)
        if not m:
            break
        at = m.end()
        place = []
        while len(place) < 3:
            c = _COORD.match(text, at)
            if not c or not (c.group(1) or c.group(2)):
                break
            try:
                place.append(float(c.group(2) or 0))
            except ValueError as e:
                raise SnbtError("bad coordinates") from e
            at = c.end()
        place += [0.0] * (3 - len(place))
        while at < len(text) and text[at] in " \t":
            at += 1
        entity = {}
        if at < len(text) and text[at] == "{":
            r = SnbtReader(text, at)
            entity = r.value()
            at = r.i
        # several commands: keep the distances between them
        origin = origin or place
        offset = translation(*(a - b for a, b in zip(place, origin)))
        entity = {**entity, "id": m.group(1)}
        todo = [entity]
        try:
            while todo:
                e = todo.pop(0)
                todo += [x for x in e.get("Passengers", []) if isinstance(x, dict)]
                n = read_piece(e)
                if n:
                    n.set_local(mul(offset, n.local()))
                    out.append(n)
        except (TypeError, AttributeError, KeyError, IndexError, ValueError) as e:
            if isinstance(e, SnbtError):
                raise
            raise SnbtError("a piece has data in the wrong form") from e
    if not out:
        raise SnbtError("there is no /summon command with display entities in it")
    return out
