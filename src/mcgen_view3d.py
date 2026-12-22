# SPDX-License-Identifier: GPL-3.0-or-later
"""The 3D view of the model editor: draws the pieces, finds what the mouse is on, and
the arrows, rings and boxes that move, turn and grow a piece. It only draws when
something changed, so an open editor costs the graphics card nothing while idle."""

import math
from array import array

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor, QMatrix4x4, QPainter, QPainterPath, QPalette, QPen, QPolygonF, QSurfaceFormat,
)
from PyQt6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVersionFunctionsFactory,
    QOpenGLVersionProfile,
)
from PyQt6.QtOpenGLWidgets import QOpenGLWidget

import mcgen_model as model
from mcgen_assets import FLOATS, Atlas

VERTEX = """#version 120
attribute vec3 place; attribute vec3 normal; attribute vec2 uv; attribute vec4 color;
uniform mat4 view; uniform mat4 model; uniform mat3 turn;
varying vec2 at; varying vec4 paint;
void main() {
    gl_Position = view * model * vec4(place, 1.0);
    at = uv;
    float light = 1.0;
    if (dot(normal, normal) > 0.5) {
        // the two lamps Minecraft lights entities with
        vec3 n = normalize(turn * normal);
        light = min(1.0, 0.4 + 0.6 * (max(0.0, dot(n, vec3(0.16169, 0.80845, -0.56592)))
                                      + max(0.0, dot(n, vec3(-0.16169, 0.80845, 0.56592)))));
    }
    paint = vec4(color.rgb * light, color.a);
}"""
FRAGMENT = """#version 120
uniform sampler2D atlas;
varying vec2 at; varying vec4 paint;
void main() {
    vec4 c = texture2D(atlas, at) * paint;
    if (c.a < 0.02) discard;
    gl_FragColor = c;
}"""

GL_COLOR, GL_DEPTH = 0x4000, 0x0100
GL_DEPTH_TEST, GL_BLEND, GL_CULL = 0x0B71, 0x0BE2, 0x0B44
GL_TRIANGLES, GL_LINES = 0x0004, 0x0001
GL_TEXTURE_2D, GL_RGBA, GL_UNSIGNED_BYTE = 0x0DE1, 0x1908, 0x1401
GL_NEAREST, GL_CLAMP = 0x2600, 0x812F
GL_LEQUAL = 0x0203
GL_SRC_ALPHA, GL_ONE_MINUS, GL_ONE = 0x0302, 0x0303, 1

AXIS_COLORS = [QColor("#e5484d"), QColor("#46a758"), QColor("#3e7bfa")]
ACTIVE = QColor("#ffc53d")
SELECTED = QColor("#ff8a3d")
GRID = 8            # blocks each way from the middle


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a, b, f=1.0):
    return (a[0] + b[0] * f, a[1] + b[1] * f, a[2] + b[2] * f)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def box_corners(low, high):
    return [(low[0] if i & 1 == 0 else high[0], low[1] if i & 2 == 0 else high[1],
             low[2] if i & 4 == 0 else high[2]) for i in range(8)]


BOX_EDGES = [(a, a | b) for b in (1, 2, 4) for a in range(8) if not a & b]


def hit_triangle(o, d, a, b, c):
    """How far along the ray the triangle is, or None."""
    e, f = sub(b, a), sub(c, a)
    p = cross(d, f)
    det = dot(e, p)
    if abs(det) < 1e-12:
        return None
    s = sub(o, a)
    u = dot(s, p) / det
    if u < 0 or u > 1:
        return None
    q = cross(s, e)
    v = dot(d, q) / det
    if v < 0 or u + v > 1:
        return None
    t = dot(f, q) / det
    return t if t > 1e-6 else None


def hit_box(o, d, low, high):
    near, far = 0.0, math.inf
    for i in range(3):
        if abs(d[i]) < 1e-12:
            if not low[i] - 1e-6 <= o[i] <= high[i] + 1e-6:
                return False
            continue
        a, b = (low[i] - 1e-6 - o[i]) / d[i], (high[i] + 1e-6 - o[i]) / d[i]
        near, far = max(near, min(a, b)), min(far, max(a, b))
    return near <= far


class Drawn:
    """One piece as it is on screen now."""

    def __init__(self, node, matrix, mesh):
        self.node, self.matrix, self.mesh = node, matrix, mesh
        self.qt = QMatrix4x4(*matrix)
        self.turn = self.qt.normalMatrix()
        self.middle = model.apply(matrix, [(a + b) / 2 for a, b in zip(mesh.low, mesh.high)])


class View(QOpenGLWidget):
    clicked = pyqtSignal(object, bool)          # piece or None, add to the selection
    boxed = pyqtSignal(list, bool)
    drag_started = pyqtSignal()
    moved = pyqtSignal(tuple, bool)             # how far (world), without snapping
    turned = pyqtSignal(tuple, float, bool)     # around which axis, degrees
    scaled = pyqtSignal(int, float, bool)       # axis (-1: all), factor
    drag_finished = pyqtSignal(bool)            # False: called off
    failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        f = QSurfaceFormat()
        f.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        f.setVersion(2, 1)
        f.setDepthBufferSize(24)
        f.setSamples(4)
        self.setFormat(f)
        self.setMinimumSize(280, 200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.assets = None
        self.pieces = []            # Drawn
        self.selected = set()       # nodes
        self.outlines = []          # (corners) of the selected pieces and groups
        self.tool = "move"
        self.gizmo = None           # (middle, [three directions])
        self.target, self.yaw, self.pitch, self.distance = (0.5, 0.5, 0.5), 30.0, 25.0, 6.0
        self.hover = None
        self.drag = None
        self.last = QPointF()
        self.gl = None
        self.broken = False
        self.program = self.buffer = None
        self.texture = 0
        self.places = {}            # mesh -> where it is in the buffer
        self.vertices = array("f")
        self.upload = True

    # ---- what to show
    def set_assets(self, assets):
        self.assets = assets
        self.pieces = []
        self.places, self.vertices, self.upload = {}, array("f"), True
        if assets:
            assets.atlas.changed = True
        self.update()

    def set_scene(self, pieces, selected, outlines, gizmo):
        """pieces: (node, matrix) to draw; outlines: boxes (8 corners) around what is selected."""
        self.pieces = [Drawn(n, m, self.assets.mesh(n)) for n, m in pieces] if self.assets else []
        self.selected, self.outlines, self.gizmo = selected, outlines, gizmo
        self.update()

    # ---- camera
    def camera(self):
        """(eye, right, up, forward)"""
        a, b = math.radians(self.yaw), math.radians(self.pitch)
        # yaw 0 looks north, like standing south of the model
        back = (math.sin(a) * math.cos(b), math.sin(b), math.cos(a) * math.cos(b))
        right = (math.cos(a), 0.0, -math.sin(a))
        return add(self.target, back, self.distance), right, cross(back, right), \
            (-back[0], -back[1], -back[2])

    def lens(self):
        return 1 / math.tan(math.radians(25))

    def view_matrix(self):
        eye, r, u, f = self.camera()
        look = [r[0], r[1], r[2], -dot(r, eye), u[0], u[1], u[2], -dot(u, eye),
                -f[0], -f[1], -f[2], dot(f, eye), 0.0, 0.0, 0.0, 1.0]
        k, near, far = self.lens(), max(0.01, self.distance * .01), self.distance * 10 + 200
        shape = max(1, self.width()) / max(1, self.height())
        return model.mul([k / shape, 0.0, 0.0, 0.0, 0.0, k, 0.0, 0.0,
                          0.0, 0.0, (far + near) / (near - far), 2 * far * near / (near - far),
                          0.0, 0.0, -1.0, 0.0], look)

    def depth(self, p):
        eye, _r, _u, f = self.camera()
        return dot(sub(p, eye), f)

    def screen(self, p):
        """Where a point is on the widget, or None behind the camera."""
        eye, r, u, f = self.camera()
        v = sub(p, eye)
        w = dot(v, f)
        if w < 1e-3:
            return None
        k = self.lens() * self.height() / 2 / w
        return QPointF(self.width() / 2 + dot(v, r) * k, self.height() / 2 - dot(v, u) * k)

    def ray(self, at):
        eye, r, u, f = self.camera()
        k = 2 / (self.lens() * max(1, self.height()))
        x, y = (at.x() - self.width() / 2) * k, (self.height() / 2 - at.y()) * k
        return eye, unit(add(add(f, r, x), u, y))

    def frame(self, corners=None):
        """Points the camera at these points, or at everything."""
        pts = corners or [model.apply(d.matrix, c) for d in self.pieces
                          for c in box_corners(d.mesh.low, d.mesh.high)]
        if pts:
            low, high = [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]
            self.target = tuple((a + b) / 2 for a, b in zip(low, high))
            self.distance = max(1.0, math.dist(low, high) * 1.4)
        else:
            self.target, self.distance = (0.5, 0.5, 0.5), 6.0
        self.update()

    # ---- drawing
    def initializeGL(self):
        # called again when the window moves to another context
        try:
            profile = QOpenGLVersionProfile()
            profile.setVersion(2, 0)
            self.gl = QOpenGLVersionFunctionsFactory.get(profile, self.context())
            if self.gl is None:
                raise RuntimeError("OpenGL 2 is not available")
            self.program = QOpenGLShaderProgram(self)
            for kind, text in ((QOpenGLShader.ShaderTypeBit.Vertex, VERTEX),
                               (QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT)):
                if not self.program.addShaderFromSourceCode(kind, text):
                    raise RuntimeError(self.program.log())
            for i, name in enumerate(("place", "normal", "uv", "color")):
                self.program.bindAttributeLocation(name, i)
            if not self.program.link():
                raise RuntimeError(self.program.log())
            self.at = {n: self.program.uniformLocation(n) for n in ("view", "model", "turn", "atlas")}
            self.buffer = QOpenGLBuffer()
            self.buffer.create()
            self.lines = QOpenGLBuffer()
            self.lines.create()
            self.lines.bind()
            grid = self.grid_lines()
            self.lines.allocate(grid.tobytes(), len(grid) * 4)
            self.line_count = len(grid) // FLOATS
            self.lines.release()
            t = self.gl.glGenTextures(1)
            self.texture = t[0] if isinstance(t, (tuple, list)) else t
            self.upload = True
            if self.assets:
                self.assets.atlas.changed = True
        except (RuntimeError, AttributeError, TypeError) as e:
            self.gl, self.broken = None, True
            self.failed.emit(str(e))

    def grid_lines(self):
        out = array("f")
        for i in range(-GRID, GRID + 1):
            for a, b in (((i, 0, -GRID), (i, 0, GRID)), ((-GRID, 0, i), (GRID, 0, i))):
                c = (.62, .62, .62, .55) if i else (.75, .75, .75, .9)
                for p in (a, b):
                    out.extend((*p, 0, 0, 0, 0, 0, *c))
        return out

    def place_of(self, mesh):
        p = self.places.get(id(mesh))
        if p is None:
            first = len(self.vertices) // FLOATS
            solid, clear = len(mesh.solid) // FLOATS, len(mesh.clear) // FLOATS
            self.vertices.extend(mesh.solid)
            self.vertices.extend(mesh.clear)
            p = self.places[id(mesh)] = (first, solid, first + solid, clear)
            self.upload = True
        return p

    def attributes(self):
        at = 0
        for i, n in enumerate((3, 3, 2, 4)):
            self.program.enableAttributeArray(i)
            self.program.setAttributeBuffer(i, 0x1406, at * 4, n, FLOATS * 4)
            at += n

    def paintGL(self):
        if self.gl:
            self.paint_pieces()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint_over(p)
        p.end()

    def paint_pieces(self):
        gl = self.gl
        # looked up first: it can add textures and corners
        places = [self.place_of(d.mesh) for d in self.pieces]
        bg = self.palette().color(QPalette.ColorRole.Base).darker(108)
        gl.glClearColor(bg.redF(), bg.greenF(), bg.blueF(), 1.0)
        gl.glDepthMask(True)
        gl.glClear(GL_COLOR | GL_DEPTH)
        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthFunc(GL_LEQUAL)
        gl.glEnable(GL_CULL)            # as in the game: text has no back, a mirrored block is inside out
        gl.glEnable(GL_BLEND)
        gl.glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS, GL_ONE, GL_ONE_MINUS)
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(GL_TEXTURE_2D, self.texture)
        if self.assets and self.assets.atlas.changed:
            im = self.assets.atlas.image
            bits = im.constBits()
            bits.setsize(im.sizeInBytes())
            gl.glPixelStorei(0x0CF5, 4)
            gl.glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, Atlas.SIZE, Atlas.SIZE, 0, GL_RGBA, GL_UNSIGNED_BYTE,
                            bytes(bits))
            for k, v in ((0x2801, GL_NEAREST), (0x2800, GL_NEAREST), (0x2802, GL_CLAMP), (0x2803, GL_CLAMP)):
                gl.glTexParameteri(GL_TEXTURE_2D, k, v)
            self.assets.atlas.changed = False
        self.program.bind()
        self.program.setUniformValue(self.at["view"], QMatrix4x4(*self.view_matrix()))
        self.program.setUniformValue(self.at["atlas"], 0)

        if self.pieces:
            self.buffer.bind()
            if self.upload:
                self.buffer.allocate(self.vertices.tobytes(), len(self.vertices) * 4)
                self.upload = False
            self.attributes()
            clear = []
            for d, (first, count, cfirst, ccount) in zip(self.pieces, places):
                if count:
                    self.program.setUniformValue(self.at["model"], d.qt)
                    self.program.setUniformValue(self.at["turn"], d.turn)
                    gl.glDrawArrays(GL_TRIANGLES, first, count)
                if ccount:
                    clear.append((-self.depth(d.middle), len(clear), d, cfirst, ccount))
        else:
            clear = []
        self.draw_grid()
        if clear:
            # see-through things last, the furthest first
            self.buffer.bind()
            self.attributes()
            gl.glDepthMask(False)
            for _far, _i, d, first, count in sorted(clear, key=lambda c: c[:2]):
                self.program.setUniformValue(self.at["model"], d.qt)
                self.program.setUniformValue(self.at["turn"], d.turn)
                gl.glDrawArrays(GL_TRIANGLES, first, count)
            gl.glDepthMask(True)
        for i in range(4):
            self.program.disableAttributeArray(i)
        self.buffer.release()
        self.program.release()
        gl.glBindTexture(GL_TEXTURE_2D, 0)
        gl.glDisable(GL_DEPTH_TEST)
        gl.glDisable(GL_CULL)

    def draw_grid(self):
        gl = self.gl
        # plain colour: the white corner of the texture
        if self.assets is None:
            return
        w = self.assets.atlas.white
        self.lines.bind()
        self.attributes()
        self.program.disableAttributeArray(2)
        self.program.setAttributeValue(2, (w.x + 2) / Atlas.SIZE, (w.y + 2) / Atlas.SIZE)
        one = QMatrix4x4()
        self.program.setUniformValue(self.at["model"], one)
        self.program.setUniformValue(self.at["turn"], one.normalMatrix())
        gl.glDrawArrays(GL_LINES, 0, self.line_count)
        self.lines.release()

    def line(self, p, a, b):
        """A line in the world, cut off where it goes behind the camera."""
        da, db = self.depth(a), self.depth(b)
        near = self.distance * .01 + 1e-3
        if da < near and db < near:
            return
        if da < near:
            a = add(a, sub(b, a), (near - da) / (db - da))
        elif db < near:
            b = add(b, sub(a, b), (near - db) / (da - db))
        a, b = self.screen(a), self.screen(b)
        if a and b:
            p.drawLine(a, b)

    def paint_over(self, p):
        # which way is which
        p.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
        for text, at in (("North", (0, 0, -GRID - .4)), ("South", (0, 0, GRID + .4)),
                         ("West", (-GRID - .4, 0, 0)), ("East", (GRID + .4, 0, 0))):
            s = self.screen(at)
            if s:
                p.drawText(QRectF(s.x() - 40, s.y() - 10, 80, 20), Qt.AlignmentFlag.AlignCenter, text)
        # where the command puts the model
        p.setPen(QPen(ACTIVE, 2))
        for d in ((.15, 0, 0), (0, .15, 0), (0, 0, .15)):
            self.line(p, (-d[0], -d[1], -d[2]), d)
        p.setPen(QPen(SELECTED, 1.6))
        for corners in self.outlines:
            for a, b in BOX_EDGES:
                self.line(p, corners[a], corners[b])
        self.paint_gizmo(p)
        if self.drag and self.drag["kind"] == "box":
            r = QRectF(self.drag["from"], self.last).normalized()
            c = QColor(SELECTED)
            c.setAlpha(40)
            p.setPen(QPen(SELECTED, 1))
            p.setBrush(c)
            p.drawRect(r)

    # ---- the handles
    def handle_size(self):
        return max(1e-3, self.depth(self.gizmo[0])) * 95 / (self.lens() * max(1, self.height()) / 2)

    def ring(self, axis):
        """Points around a turning ring."""
        middle, axes = self.gizmo
        r = self.handle_size() * .9
        a, b = axes[(axis + 1) % 3], axes[(axis + 2) % 3]
        return [add(add(middle, a, r * math.cos(t * math.tau / 64)), b, r * math.sin(t * math.tau / 64))
                for t in range(65)]

    def planes(self, axis):
        """The little square that moves along two axes at once."""
        middle, axes = self.gizmo
        s = self.handle_size()
        a, b = axes[(axis + 1) % 3], axes[(axis + 2) % 3]
        return [add(add(middle, a, s * x), b, s * y) for x, y in ((.25, .25), (.45, .25), (.45, .45), (.25, .45))]

    def paint_gizmo(self, p):
        if not self.gizmo or self.depth(self.gizmo[0]) < self.distance * .01:
            return
        middle, axes = self.gizmo
        now = self.drag["handle"] if self.drag and self.drag["kind"] == "handle" else self.hover
        size = self.handle_size()
        at = self.screen(middle)
        _eye, _r, _u, f = self.camera()
        if self.tool == "rotate":
            for i in range(3):
                pts = self.ring(i)
                c = ACTIVE if now == i else AXIS_COLORS[i]
                for a, b in zip(pts, pts[1:]):
                    faint = QColor(c)
                    # the far half of a ring is behind the piece
                    if dot(sub(a, middle), f) > size * .05:
                        faint.setAlpha(70)
                    p.setPen(QPen(faint, 4 if now == i else 2.6))
                    self.line(p, a, b)
            return
        for i in range(3):
            c = ACTIVE if now == i else AXIS_COLORS[i]
            tip = self.screen(add(middle, axes[i], size))
            if not tip:
                continue
            p.setPen(QPen(c, 4 if now == i else 3))
            self.line(p, middle, add(middle, axes[i], size))
            p.setBrush(c)
            p.setPen(Qt.PenStyle.NoPen)
            if self.tool == "move":
                d = tip - at
                n = math.hypot(d.x(), d.y())
                if n > 6:
                    d /= n
                    side = QPointF(-d.y(), d.x())
                    p.drawPolygon(QPolygonF([tip + d * 12, tip + side * 6, tip - side * 6]))
                else:
                    p.drawEllipse(tip, 6, 6)
            else:
                p.drawRect(QRectF(tip.x() - 6, tip.y() - 6, 12, 12))
        if self.tool == "move":
            for i in range(3):
                pts = [self.screen(q) for q in self.planes(i)]
                if all(pts) and abs(dot(axes[i], f)) > .15:
                    c = QColor(ACTIVE if now == 3 + i else AXIS_COLORS[i])
                    c.setAlpha(200 if now == 3 + i else 120)
                    p.setBrush(c)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawPolygon(QPolygonF(pts))
        else:
            p.setBrush(ACTIVE if now == -1 else QColor("#ededed"))
            p.setPen(QPen(QColor(0, 0, 0, 120), 1))
            p.drawRect(QRectF(at.x() - 8, at.y() - 8, 16, 16))

    def handle_at(self, at):
        """The handle under the mouse: 0-2 an axis, 3-5 a plane, -1 the middle, or None."""
        if not self.gizmo or self.depth(self.gizmo[0]) < self.distance * .01:
            return None
        middle, axes = self.gizmo
        _eye, _r, _u, f = self.camera()

        def near(a, b):
            """Pixels between the mouse and a line on screen."""
            if not a or not b:
                return math.inf
            d, v = b - a, at - a
            n = d.x() * d.x() + d.y() * d.y()
            t = max(0.0, min(1.0, (v.x() * d.x() + v.y() * d.y()) / n)) if n else 0.0
            return math.hypot(v.x() - d.x() * t, v.y() - d.y() * t)

        if self.tool == "rotate":
            best = (9.0, None)
            size = self.handle_size()
            for i in range(3):
                pts = self.ring(i)
                on = [self.screen(q) for q in pts]
                for j in range(64):
                    behind = dot(sub(pts[j], middle), f) > size * .05
                    far = near(on[j], on[j + 1]) + (4 if behind else 0)
                    if far < best[0]:
                        best = (far, i)
            return best[1]
        o = self.screen(middle)
        if self.tool == "scale" and o and abs(at.x() - o.x()) < 10 and abs(at.y() - o.y()) < 10:
            return -1
        if self.tool == "move":
            for i in range(3):
                pts = [self.screen(q) for q in self.planes(i)]
                if all(pts) and abs(dot(axes[i], f)) > .15:
                    path = QPainterPath()
                    path.addPolygon(QPolygonF(pts))
                    if path.contains(at):
                        return 3 + i
        size = self.handle_size()
        far, i = min((near(o, self.screen(add(middle, axes[i], size * 1.12))), i) for i in range(3))
        return i if far < 9 else None

    def along(self, at, middle, axis):
        """How far along an axis the mouse is."""
        o, d = self.ray(at)
        w = sub(o, middle)
        b, e, g = dot(axis, d), dot(axis, w), dot(d, w)
        below = 1 - b * b
        return (e - b * g) / below if below > 1e-4 else None

    def on_plane(self, at, middle, normal):
        o, d = self.ray(at)
        n = dot(d, normal)
        if abs(n) < 1e-4:
            return None
        t = dot(sub(middle, o), normal) / n
        return add(o, d, t) if 0 < t < 1e5 else None

    def start_handle(self, handle, at):
        middle, axes = self.gizmo
        d = self.drag = {"kind": "handle", "handle": handle, "from": at, "middle": middle, "axes": axes,
                         "tool": self.tool, "total": 0.0}
        if self.tool == "rotate":
            d["angle"] = self.angle(at)
        elif 0 <= handle < 3:
            d["start"] = self.along(at, middle, axes[handle])
        elif handle >= 3:
            d["start"] = self.on_plane(at, middle, axes[handle - 3])
        self.drag_started.emit()

    def angle(self, at):
        """The mouse's angle around the ring being dragged."""
        d = self.drag
        axes, i = d["axes"], d["handle"]
        _eye, _r, _u, f = self.camera()
        if abs(dot(axes[i], f)) > .2:
            p = self.on_plane(at, d["middle"], axes[i])
            if p is None:
                return None
            v = sub(p, d["middle"])
            return math.degrees(math.atan2(dot(v, axes[(i + 2) % 3]), dot(v, axes[(i + 1) % 3])))
        # seen from the side a ring is a line: turn by how far the mouse goes along it
        o = self.screen(d["middle"])
        tip = self.screen(add(d["middle"], axes[i], self.handle_size()))
        if not o or not tip:
            return None
        x, y = tip.x() - o.x(), tip.y() - o.y()
        n = math.hypot(x, y) or 1.0
        return ((at.x() - o.x()) * -y + (at.y() - o.y()) * x) / n * .6

    def move_handle(self, at, free):
        d = self.drag
        i, axes = d["handle"], d["axes"]
        if d["tool"] == "rotate":
            a = self.angle(at)
            if a is None or d["angle"] is None:
                d["angle"] = a
                return
            step = a - d["angle"]
            d["total"] += (step + 180) % 360 - 180      # so it can go round and round
            d["angle"] = a
            self.turned.emit(axes[i], d["total"], free)
        elif d["tool"] == "move":
            if i < 3:
                now = self.along(at, d["middle"], axes[i])
                if now is not None and d["start"] is not None:
                    self.moved.emit(tuple(now - d["start"] if j == i else 0.0 for j in range(3)), free)
            else:
                now = self.on_plane(at, d["middle"], axes[i - 3])
                if now and d["start"]:
                    v = sub(now, d["start"])
                    self.moved.emit(tuple(0.0 if j == i - 3 else dot(v, axes[j]) for j in range(3)), free)
        elif i == -1:
            pixels = (at.x() - d["from"].x()) - (at.y() - d["from"].y())
            self.scaled.emit(-1, max(.01, 2 ** (pixels / 100)), free)
        else:
            now = self.along(at, d["middle"], axes[i])
            if now is not None and d["start"]:
                self.scaled.emit(i, now / d["start"], free)

    # ---- finding pieces
    def piece_at(self, at):
        o, v = self.ray(at)
        best = (math.inf, None)
        for d in self.pieces:
            back = model.inverse(d.matrix)
            if not back:
                continue
            # not made a unit vector, so distances stay the world's
            a, b = model.apply(back, o), model.direction(back, v)
            if not hit_box(a, b, d.mesh.low, d.mesh.high):
                continue
            for t in d.mesh.triangles:
                far = hit_triangle(a, b, *t)
                if far is not None and far < best[0]:
                    best = (far, d.node)
        return best[1]

    # ---- mouse and keys
    def mousePressEvent(self, e):
        self.setFocus()
        at = self.last = e.position()
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self.drag:
            return
        if e.button() == Qt.MouseButton.LeftButton:
            if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.drag = {"kind": "pan" if shift else "orbit"}
                return
            handle = self.handle_at(at)
            if handle is not None:
                self.start_handle(handle, at)
            else:
                self.drag = {"kind": "press", "from": at}
        elif e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self.drag = {"kind": "pan" if shift else "orbit"}
        self.update()

    def mouseMoveEvent(self, e):
        at = e.position()
        d = self.drag
        if not d:
            hover = self.handle_at(at)
            if hover != self.hover:
                self.hover = hover
                self.update()
            self.last = at
            return
        step = at - self.last
        if d["kind"] == "orbit":
            self.yaw = (self.yaw - step.x() * .4) % 360
            self.pitch = max(-89.9, min(89.9, self.pitch + step.y() * .4))
        elif d["kind"] == "pan":
            _eye, r, u, _f = self.camera()
            k = 2 * self.distance / (self.lens() * max(1, self.height()))
            self.target = add(add(self.target, r, -step.x() * k), u, step.y() * k)
        elif d["kind"] == "press":
            if (at - d["from"]).manhattanLength() > 5:
                d["kind"] = "box"
        elif d["kind"] == "handle":
            self.move_handle(at, bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
        self.last = at
        self.update()

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        more = bool(e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        if d["kind"] == "handle":
            self.drag_finished.emit(True)
        elif d["kind"] == "press":
            self.clicked.emit(self.piece_at(e.position()), more)
        elif d["kind"] == "box":
            r = QRectF(d["from"], e.position()).normalized()
            self.boxed.emit([x.node for x in self.pieces
                             if (s := self.screen(x.middle)) and r.contains(s)], more)
        self.update()

    def cancel(self):
        """Stops what the mouse is doing. True if there was something to stop."""
        d, self.drag = self.drag, None
        if d and d["kind"] == "handle":
            self.drag_finished.emit(False)
        self.update()
        return bool(d)

    def leaveEvent(self, e):
        if self.hover is not None and not self.drag:
            self.hover = None
            self.update()
        super().leaveEvent(e)

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120 or e.pixelDelta().y() / 60
        self.distance = max(.2, min(400.0, self.distance * .88 ** steps))
        self.update()
        e.accept()
