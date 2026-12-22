# SPDX-License-Identifier: GPL-3.0-or-later
"""The 3D model editor: build something out of blocks, items, text and player heads,
move it with handles, animate it, and get the /summon command or a data pack."""

import json
import math
import os
import re
import tempfile
import time

from PyQt6.QtCore import (
    QAbstractListModel, QMimeData, QModelIndex, QPointF, QRectF, QSize, QSortFilterProxyModel,
    QStandardPaths, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QActionGroup, QColor, QGuiApplication, QIcon, QImage, QKeySequence, QPainter,
    QPalette, QPen, QPixmap, QTransform,
)
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListView, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

import mcgen_assets as looks
import mcgen_model as model
from mcgen_view3d import View, box_corners

NODE = Qt.ItemDataRole.UserRole
PIECES_MIME = "application/x-mcos-model-pieces"
KIND_NAMES = {"group": "Group", "block": "Block", "item": "Item", "text": "Text", "head": "Player head"}
MOVE_STEPS = [("1 pixel (1/16)", 1 / 16), ("1/8 block", 1 / 8), ("1/4 block", 1 / 4),
              ("1/2 block", 1 / 2), ("1 block", 1.0)]
TURN_STEPS = [("1°", 1.0), ("5°", 5.0), ("15°", 15.0), ("22.5°", 22.5), ("45°", 45.0), ("90°", 90.0)]
MAX_UNDO = 200


def user_file():
    """Where the model being worked on is kept between runs."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return os.path.join(base, "mcos-command-generator", "current.mcmodel")


def write_file(path, data):
    """All or nothing, so a full disk never eats the old file."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    mode = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644
    fd, part = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(part, mode)
        os.replace(part, path)
    except OSError:
        os.unlink(part)
        raise


# ---- little pictures -------------------------------------------------------
def draw_icon(assets, mesh, size, matrix=None):
    """A piece from the front, as items look in the inventory."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    n = looks.FLOATS
    quads = []
    for data in (mesh.solid, mesh.clear):
        for i in range(0, len(data), n * 6):
            v = [data[i + j * n:i + j * n + n] for j in (0, 1, 2, 5)]
            pts = [model.apply(matrix, c[:3]) for c in v] if matrix else [tuple(c[:3]) for c in v]
            normal = model.direction(matrix, v[0][3:6]) if matrix else v[0][3:6]
            if normal[2] > .01:
                quads.append((sum(p[2] for p in pts), pts, normal, v))
    quads.sort(key=lambda q: q[0])
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    base = QTransform(size, 0, 0, -size, size / 2, size / 2)
    atlas = assets.atlas
    for _z, pts, normal, v in quads:
        us, vs = [c[6] * atlas.SIZE for c in v], [c[7] * atlas.SIZE for c in v]
        x0, y0 = round(min(us)), round(min(vs))
        w, h = max(1, round(max(us)) - x0), max(1, round(max(vs)) - y0)
        im = atlas.image.copy(x0, y0, w, h).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        length = math.sqrt(sum(c * c for c in normal)) or 1
        light = .55 + .45 * max(0.0, (normal[1] * .8 + normal[2] * .5 - normal[0] * .3) / length)
        light = 1.0 if normal[2] / length > .99 else min(1.0, light)
        r, g, b = (min(255, int(c * light * 255)) for c in v[0][8:11])
        if (r, g, b) != (255, 255, 255):
            mask = im.copy()
            q = QPainter(im)
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            q.fillRect(im.rect(), QColor(r, g, b))
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            q.drawImage(0, 0, mask)
            q.end()
        # the turn that puts three corners of the picture on three corners of the side
        a, b, c = v[0], v[1], v[2]
        t = quad_transform([(us[i] - x0, vs[i] - y0) for i in range(3)], [q[:2] for q in pts[:3]])
        if t is None or not (a and b and c):
            continue
        p.setTransform(t * base)
        p.drawImage(0, 0, im)
    p.end()
    return pm


def quad_transform(src, dst):
    """The flat transform that takes three points to three points."""
    (x0, y0), (x1, y1), (x2, y2) = src
    d = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(d) < 1e-9:
        return None
    out = []
    for i in range(2):
        a, b, c = (q[i] for q in dst)
        mx = ((b - a) * (y2 - y0) - (c - a) * (y1 - y0)) / d
        my = ((c - a) * (x1 - x0) - (b - a) * (x2 - x0)) / d
        out.append((mx, my, a - mx * x0 - my * y0))
    (a, b, c), (d, e, f) = out
    return QTransform(a, d, b, e, c, f)


BLOCK_ICON = model.mul(model.mul(model.scaling(.62, .62, .62), looks.turn(30, 225)),
                       model.translation(-.5, -.5, -.5))


def icon_of(assets, kind, name, size=40):
    try:
        if kind == "block" and name not in assets.d.ids.get("item", []):
            mesh, m = looks.Mesh(), BLOCK_ICON
            assets.build_block(mesh, name, {})
        else:
            # the game turns shown items around, the inventory doesn't
            mesh = assets.build_item(looks.Mesh(), name, "gui")
            m = looks.turn(0, 180) if assets.d.v >= (1, 20, 0) else None
        return draw_icon(assets, mesh, size, m)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        return pm


class IconList(QAbstractListModel):
    """Blocks or items with their pictures, each drawn when it comes into sight."""

    def __init__(self, assets, kind, names, parent=None):
        super().__init__(parent)
        self.assets, self.kind, self.names, self.icons = assets, kind, names, {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.names)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        name = self.names[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return name.replace("_", " ")
        if role in (Qt.ItemDataRole.ToolTipRole, NODE):
            return name
        if role == Qt.ItemDataRole.DecorationRole:
            if name not in self.icons:
                self.icons[name] = QIcon(icon_of(self.assets, self.kind, name))
            return self.icons[name]
        return None


class Picker(QDialog):
    """Pick a block or an item from pictures."""

    def __init__(self, assets, kind, parent=None, current=""):
        super().__init__(parent)
        self.setWindowTitle("Pick a block" if kind == "block" else "Pick an item")
        self.resize(680, 520)
        d = assets.d
        names = sorted(b for b in d.blocks if not looks.invisible(b, d.v)) if kind == "block" else \
            [i for i in d.ids.get("item", []) if i != "air"]
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.shown = QSortFilterProxyModel(self)
        self.shown.setSourceModel(IconList(assets, kind, names, self))
        self.shown.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.list = QListView()
        self.list.setModel(self.shown)
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(True)
        self.list.setIconSize(QSize(40, 40))
        self.list.setGridSize(QSize(96, 84))
        self.list.doubleClicked.connect(self.accept)
        lay.addWidget(self.list)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.search.textChanged.connect(self.filter)
        self.list.selectionModel().selectionChanged.connect(self.check)
        at = names.index(current) if current in names else 0
        self.list.setCurrentIndex(self.shown.index(at, 0))
        self.check()

    def filter(self, text):
        self.shown.setFilterFixedString(text.strip().replace("_", " "))
        self.list.setCurrentIndex(self.shown.index(0, 0))
        self.check()

    def check(self, *_):
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.value()))

    def value(self):
        i = self.list.currentIndex()
        return i.data(NODE) if i.isValid() else ""

    def accept(self):
        if self.value():
            super().accept()


# ---- the list of pieces ----------------------------------------------------
class Tree(QTreeWidget):
    dropped = pyqtSignal(object, int)       # group node, place in it

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.DoubleClicked)
        self.setIndentation(14)
        self.root = None

    def dropEvent(self, e):
        # the editor moves the pieces; the list is made again from them
        item = self.itemAt(e.position().toPoint())
        where = self.dropIndicatorPosition()
        spot = QAbstractItemView.DropIndicatorPosition
        if item is None or where == spot.OnViewport:
            target, index = self.root, len(self.root.children)
        else:
            node = item.data(0, NODE)
            if where == spot.OnItem and node.kind == "group":
                target, index = node, len(node.children)
            else:
                target = node.parent
                index = target.children.index(node) + (0 if where == spot.AboveItem else 1)
        e.setDropAction(Qt.DropAction.IgnoreAction)
        e.accept()
        self.dropped.emit(target, index)


# ---- the timeline ----------------------------------------------------------
class Timeline(QWidget):
    """The moments of the animation: click to go there, drag a mark to move it."""
    sought = pyqtSignal(int)
    retimed = pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.length, self.tick = 40, 0
        self.marks, self.others = set(), set()
        self.held = None
        self.setToolTip("Click to go to a moment. The marks are where the selected pieces have a pose; "
                        "drag one to change when it happens.")

    def x(self, tick):
        return 12 + tick * (self.width() - 24) / max(1, self.length)

    def tick_at(self, x):
        return max(0, min(self.length, round((x - 12) * self.length / max(1, self.width() - 24))))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        text, line = pal.color(QPalette.ColorRole.Text), pal.color(QPalette.ColorRole.Mid)
        p.fillRect(self.rect(), pal.color(QPalette.ColorRole.Base))
        step = next(s for s in (1, 2, 5, 10, 20, 40, 100, 200, 400, 1000, 2000, 10 ** 6)
                    if s * (self.width() - 24) / max(1, self.length) >= 8)
        for i, t in enumerate(range(0, self.length + 1, step)):
            x = self.x(t)
            big = i % 5 == 0
            p.setPen(line)
            p.drawLine(QPointF(x, 16), QPointF(x, 22 if big else 19))
            if big:
                p.setPen(text)
                p.drawText(QRectF(x - 25, 0, 50, 15), Qt.AlignmentFlag.AlignCenter, str(t))
        for marks, color, r in ((self.others - self.marks, line, 4), (self.marks, QColor("#ff8a3d"), 6)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            for t in marks:
                p.save()
                p.translate(self.x(t), 33)
                p.rotate(45)
                p.drawRect(QRectF(-r * .7, -r * .7, r * 1.4, r * 1.4))
                p.restore()
        p.setPen(QPen(pal.color(QPalette.ColorRole.Highlight), 2))
        p.drawLine(QPointF(self.x(self.tick), 14), QPointF(self.x(self.tick), self.height()))

    def mousePressEvent(self, e):
        near = min(self.marks, key=lambda t: abs(self.x(t) - e.position().x()), default=None)
        if near is not None and e.position().y() > 22 and abs(self.x(near) - e.position().x()) < 8:
            self.held = near
            self.sought.emit(near)
        else:
            self.sought.emit(self.tick_at(e.position().x()))

    def mouseMoveEvent(self, e):
        t = self.tick_at(e.position().x())
        if self.held is None:
            self.sought.emit(t)
        elif t != self.held:
            old, self.held = self.held, t
            self.retimed.emit(old, t)

    def mouseReleaseEvent(self, _e):
        if self.held is not None:
            self.held = None
            self.retimed.emit(-1, -1)       # let go


# ---- the settings of what is selected --------------------------------------
class Numbers(QWidget):
    """X, Y and Z."""
    changed = pyqtSignal(int, float)

    def __init__(self, step, decimals=4, suffix=""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.spins = []
        for i, color in enumerate(("#e5484d", "#46a758", "#3e7bfa")):
            s = QDoubleSpinBox()
            s.setDecimals(decimals)
            s.setRange(-100000, 100000)
            s.setSingleStep(step)
            s.setSuffix(suffix)
            s.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            s.setKeyboardTracking(False)
            s.setMinimumWidth(62)
            s.setToolTip("XYZ"[i])
            s.setStyleSheet(f"QDoubleSpinBox {{ border: 1px solid palette(mid); border-left: 3px solid {color}; }}")
            s.valueChanged.connect(lambda v, i=i: self.changed.emit(i, v))
            lay.addWidget(s)
            self.spins.append(s)

    def show_values(self, values):
        for s, v in zip(self.spins, values):
            if not s.hasFocus() or abs(s.value() - v) > 1e-4:
                s.blockSignals(True)
                s.setValue(v)
                s.blockSignals(False)


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        if it.widget():
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout():
            clear_layout(it.layout())


class ColorButton(QPushButton):
    picked = pyqtSignal(str)

    def __init__(self, color):
        super().__init__()
        self.setMinimumWidth(80)
        self.show_color(color)
        self.clicked.connect(self.pick)

    def show_color(self, color):
        self.color = color
        self.setText(color)
        pm = QPixmap(16, 16)
        pm.fill(QColor(color))
        self.setIcon(QIcon(pm))

    def pick(self):
        c = QColorDialog.getColor(QColor(self.color), self)
        if c.isValid():
            self.show_color(c.name())
            self.picked.emit(c.name())


class ModelEditor(QWidget):
    output = pyqtSignal(list, list)         # commands, notes

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.d = self.assets = None
        self.project = model.Project()
        self.selected = []
        self.animating, self.tick = False, 0
        self.path = ""
        self.history, self.now, self.last_change = [], -1, ("", 0.0)
        self.held = {}                      # the pieces as they were when a drag began
        self.for_block = False
        self.skin_jobs = {}
        self.failed_skins = set()
        self.download = None
        self.view = None
        self.missing_view = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self.stack.addWidget(self.make_gate())
        self.work = QWidget()
        self.stack.addWidget(self.work)
        self.made = False

        self.out_timer = QTimer(self, singleShot=True, interval=200)
        self.out_timer.timeout.connect(self.send_output)
        self.save_timer = QTimer(self, singleShot=True, interval=1200)
        self.save_timer.timeout.connect(self.autosave)
        self.play_timer = QTimer(self, interval=33)
        self.play_timer.timeout.connect(self.play_step)

    # ---- before there is something to show
    def make_gate(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addStretch()
        self.gate_text = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.gate_text.setWordWrap(True)
        lay.addWidget(self.gate_text)
        row = QHBoxLayout()
        self.gate_button = QPushButton()
        self.gate_button.clicked.connect(self.get_minecraft)
        row.addStretch()
        row.addWidget(self.gate_button)
        row.addStretch()
        lay.addLayout(row)
        self.gate_bar = QProgressBar()
        self.gate_bar.setMaximumWidth(400)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.gate_bar, 1)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        return w

    def gate(self, text, button="", bar=False):
        self.stop()
        self.gate_text.setText(text)
        self.gate_button.setText(button)
        self.gate_button.setVisible(bool(button))
        self.gate_bar.setVisible(bar)
        self.stack.setCurrentIndex(0)
        self.output.emit([], [])

    def set_version(self, d):
        """Called when the editor is opened and when another version is picked."""
        if self.d is d and self.stack.currentIndex() == 1:
            self.send_output()
            return
        self.d = d
        if d.v < model.DISPLAYS:
            self.gate("3D models need Minecraft 1.19.4 or newer.\nPick a newer version at the top.")
            return
        jar = looks.find_jar(d.version)
        if jar:
            self.open_with(jar)
        elif self.download and self.download.isRunning() and self.download.version == d.version:
            self.gate(f"Getting Minecraft {d.version} from Mojang…", bar=True)
        else:
            self.gate(f"The 3D editor shows the blocks and items of your own Minecraft, but "
                      f"Minecraft {d.version} was not found on this computer.",
                      f"Download it from Mojang ({d.version})")

    def get_minecraft(self):
        if self.download and self.download.isRunning():
            self.download.requestInterruption()
            self.download.wait(5000)
        self.gate(f"Getting Minecraft {self.d.version} from Mojang…", bar=True)
        self.gate_bar.setValue(0)
        self.download = t = looks.Download(self.d.version, self)
        t.progress.connect(self.gate_bar.setValue)
        t.done.connect(lambda jar, v=t.version: self.open_with(jar) if self.d.version == v else None)
        t.failed.connect(lambda why, v=t.version: self.gate(
            f"Minecraft could not be downloaded. Check the internet connection and try again.\n({why})",
            "Try again") if self.d.version == v else None)
        t.start()

    def open_with(self, jar):
        old = self.assets
        try:
            self.assets = looks.Assets(self.d, jar)
        except (OSError, looks.zipfile.BadZipFile) as e:
            self.gate(f"The Minecraft files could not be read.\n({e})", "Download them again")
            return
        if old:
            self.assets.skins = old.skins
            old.close()
        if not self.made:
            self.made = True
            self.make_work()
            self.load_last()
        if self.view:
            self.view.set_assets(self.assets)
        self.stack.setCurrentIndex(1)
        self.show_settings()
        self.refresh()
        self.send_output()

    # ---- the editor's window
    def make_work(self):
        lay = QVBoxLayout(self.work)
        lay.setContentsMargins(0, 0, 0, 0)
        self.actions_ = {}

        def action(key, text, slot, icon="", keys=(), tip="", check=False):
            a = QAction(QIcon.fromTheme(icon) if icon else QIcon(), text, self)
            a.triggered.connect(lambda _on=False: slot())
            a.setCheckable(check)
            if keys:
                a.setShortcuts([QKeySequence(k) for k in keys])
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                tip = (tip or text) + f"  ({QKeySequence(keys[0]).toString()})"
            a.setToolTip(tip or text)
            self.actions_[key] = a
            return a

        action("block", "Block", lambda: self.add_piece("block"), "list-add", tip="Add a block")
        action("item", "Item", lambda: self.add_piece("item"), "list-add", tip="Add an item")
        action("text", "Text", lambda: self.add_piece("text"), "list-add", tip="Add floating text")
        action("head", "Player head", lambda: self.add_piece("head"), "list-add",
               tip="Add a head with a player's skin")
        action("undo", "Undo", self.undo, "edit-undo", ["Ctrl+Z"])
        action("redo", "Redo", self.redo, "edit-redo", ["Ctrl+Shift+Z", "Ctrl+Y"])
        action("double", "Duplicate", self.duplicate, "edit-duplicate", ["Ctrl+D"])
        action("delete", "Delete", self.delete, "edit-delete", ["Del", "Backspace"])
        action("group", "Group", self.group, "object-group", ["Ctrl+G"],
               "Group the selected pieces, so they move together")
        action("ungroup", "Ungroup", self.ungroup, "object-ungroup", ["Ctrl+Shift+G"])
        action("copy", "Copy pieces", self.copy, "edit-copy", ["Ctrl+C"])
        action("paste", "Paste", self.paste, "edit-paste", ["Ctrl+V"],
               "Paste pieces, or a /summon command from the internet")
        action("all", "Select all", self.select_all, "edit-select-all", ["Ctrl+A"])
        action("none", "Select nothing", self.escape, keys=["Esc"])
        action("frame", "Look at it", self.frame, "zoom-fit-best", ["F"], "Point the camera at the selected pieces")
        action("play", "Play", self.play, "media-playback-start", ["Space"])
        tools = QActionGroup(self)
        for key, text, k, icon in (("move", "Move", "G", "transform-move"), ("rotate", "Rotate", "R", "transform-rotate"),
                                   ("scale", "Scale", "S", "transform-scale")):
            a = action(key, text, lambda key=key: self.set_tool(key), icon, [k], check=True)
            tools.addAction(a)
        self.actions_["move"].setChecked(True)

        def bar(*things):
            row = QHBoxLayout()
            row.setSpacing(3)
            for t in things:
                if isinstance(t, str) and t in self.actions_:
                    b = QToolButton()
                    b.setDefaultAction(self.actions_[t])
                    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                    b.setAutoRaise(True)
                    row.addWidget(b)
                elif isinstance(t, str):
                    row.addWidget(QLabel(t))
                elif t is None:
                    row.addSpacing(10)
                elif t == 0:
                    row.addStretch()
                else:
                    row.addWidget(t)
            return row

        menu = QMenu(self)
        for text, slot, icon in (
                ("New model", self.new, "document-new"), ("Open…", self.open, "document-open"),
                ("Save as…", self.save_as, "document-save-as"), ("", None, ""),
                ("Paste a /summon command…", self.paste_dialog, "edit-paste"), ("", None, ""),
                ("Save as data pack…", self.save_pack, "package-x-generic")):
            if text:
                menu.addAction(QIcon.fromTheme(icon), text, slot)
            else:
                menu.addSeparator()
        self.model_button = QToolButton()
        self.model_button.setText("Model")
        self.model_button.setIcon(QIcon.fromTheme("document-properties"))
        self.model_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.model_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.model_button.setMenu(menu)
        lay.addLayout(bar(self.model_button, None, "Add:", "block", "item", "text", "head", 0, "undo", "redo"))

        self.snap = QCheckBox("Snap")
        self.snap.setToolTip("Move and turn in steps. Hold Ctrl while dragging for the opposite.")
        self.snap.setChecked(self.settings.value("model/snap", True, type=bool))
        self.move_step, self.turn_step = QComboBox(), QComboBox()
        for box, steps, key, usual in ((self.move_step, MOVE_STEPS, "model/move_step", 0),
                                       (self.turn_step, TURN_STEPS, "model/turn_step", 2)):
            for text, v in steps:
                box.addItem(text, v)
            box.setCurrentIndex(max(0, min(box.count() - 1, self.settings.value(key, usual, type=int))))
            box.currentIndexChanged.connect(lambda i, k=key: self.settings.setValue(k, i))
        self.snap.toggled.connect(lambda on: self.settings.setValue("model/snap", on))
        self.own_axes = QCheckBox("Along the piece")
        self.own_axes.setToolTip("The handles follow the way the piece is turned, instead of the world")
        self.own_axes.toggled.connect(self.refresh)
        self.animate = QToolButton()
        self.animate.setText("Animate")
        self.animate.setIcon(QIcon.fromTheme("media-record"))
        self.animate.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.animate.setCheckable(True)
        self.animate.setToolTip("Make the model move: pick a moment, then move a piece")
        self.animate.toggled.connect(self.set_animating)
        lay.addLayout(bar("move", "rotate", "scale", None, self.snap, self.move_step, self.turn_step,
                          self.own_axes, 0, "double", "group", "ungroup", "delete", None, self.animate))

        split = QSplitter()
        lay.addWidget(split, 1)
        self.tree = Tree()
        self.tree.itemSelectionChanged.connect(self.tree_selected)
        self.tree.itemChanged.connect(self.tree_edited)
        self.tree.dropped.connect(self.tree_dropped)
        split.addWidget(self.tree)

        middle = QWidget()
        ml = QVBoxLayout(middle)
        ml.setContentsMargins(0, 0, 0, 0)
        self.view = View()
        self.view.clicked.connect(self.clicked)
        self.view.boxed.connect(self.boxed)
        self.view.drag_started.connect(self.drag_started)
        self.view.moved.connect(self.dragged_move)
        self.view.turned.connect(self.dragged_turn)
        self.view.scaled.connect(self.dragged_scale)
        self.view.drag_finished.connect(self.drag_finished)
        self.view.failed.connect(self.no_graphics)
        ml.addWidget(self.view, 1)
        self.hint = QLabel("Right-drag: look around.  Shift + right-drag: slide.  Wheel: zoom.  "
                           "Click a piece to select it, Shift-click for more.")
        self.hint.setWordWrap(True)
        self.hint.setEnabled(False)
        ml.addWidget(self.hint)
        self.time_box = QWidget()
        tl = QVBoxLayout(self.time_box)
        tl.setContentsMargins(0, 0, 0, 0)
        self.length = QDoubleSpinBox()
        self.length.setRange(.1, 600)
        self.length.setDecimals(2)
        self.length.setSingleStep(.5)
        self.length.setSuffix(" s")
        self.length.setKeyboardTracking(False)
        self.length.valueChanged.connect(self.set_length)
        self.loop, self.smooth = QCheckBox("Loop"), QCheckBox("Smooth")
        self.smooth.setToolTip("Start and stop each movement gently")
        self.loop.toggled.connect(lambda on: self.set_project("loop", on))
        self.smooth.toggled.connect(lambda on: self.set_project("smooth", on))
        self.moment = QLabel()
        self.moment.setMinimumWidth(110)
        keep = QPushButton("Keep this pose")
        keep.setToolTip("Mark this moment for the selected pieces, so they stand like this now")
        keep.clicked.connect(self.keep_pose)
        self.drop_pose = QPushButton("Remove pose")
        self.drop_pose.clicked.connect(self.remove_pose)
        tl.addLayout(bar("play", self.moment, keep, self.drop_pose, 0, "Length", self.length, self.loop, self.smooth))
        self.timeline = Timeline()
        self.timeline.sought.connect(self.seek)
        self.timeline.retimed.connect(self.retime)
        tl.addWidget(self.timeline)
        self.time_box.hide()
        ml.addWidget(self.time_box)
        split.addWidget(middle)

        self.panel_scroll = QScrollArea()
        self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.panel_scroll.setMinimumWidth(250)
        self.panel = QWidget()
        self.panel_lay = QVBoxLayout(self.panel)
        self.panel_scroll.setWidget(self.panel)
        split.addWidget(self.panel_scroll)
        split.setSizes([150, 560, 260])
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setCollapsible(1, False)

        # keys work in the view, the list and the timeline, never while typing in a field
        for w in (self.tree, middle):
            for a in self.actions_.values():
                w.addAction(a)
        self.commit("", force=True)

    def no_graphics(self, why):
        self.missing_view = why
        self.hint.setText("The 3D picture can't be shown: this computer's graphics driver has no OpenGL 2. "
                          f"({why.strip()}) The list and the numbers on the right still work.")
        self.hint.setEnabled(True)

    # ---- keeping track
    def commit(self, what, force=False):
        """Remembers the model for undo, once per change (a run of the same kind is one)."""
        state = json.dumps(self.project.to_dict())
        if not force and self.now >= 0 and state == self.history[self.now][0]:
            return
        chosen = [self.path_of(n) for n in self.selected]
        again = what and what == self.last_change[0] and time.monotonic() - self.last_change[1] < 1.0
        del self.history[self.now + 1:]
        if again and self.now > 0:
            self.history[self.now] = (state, chosen)
        else:
            self.history.append((state, chosen))
            del self.history[:-MAX_UNDO]
        self.now = len(self.history) - 1
        self.last_change = (what, time.monotonic())
        self.actions_["undo"].setEnabled(self.now > 0)
        self.actions_["redo"].setEnabled(False)
        self.out_timer.start()
        self.save_timer.start()

    @staticmethod
    def path_of(node):
        out = []
        while node.parent:
            out.insert(0, node.parent.children.index(node))
            node = node.parent
        return out

    def node_at(self, path):
        n = self.project.root
        for i in path:
            if i >= len(n.children):
                return None
            n = n.children[i]
        return n

    def step_history(self, by):
        if self.view.drag or not 0 <= self.now + by < len(self.history):
            return
        self.now += by
        state, chosen = self.history[self.now]
        self.last_change = ("", 0.0)
        self.project = model.Project.from_dict(json.loads(state))
        self.selected = [n for n in map(self.node_at, chosen) if n and n is not self.project.root]
        self.show_project()
        self.actions_["undo"].setEnabled(self.now > 0)
        self.actions_["redo"].setEnabled(self.now < len(self.history) - 1)
        self.out_timer.start()
        self.save_timer.start()

    def undo(self):
        self.step_history(-1)

    def redo(self):
        self.step_history(1)

    def autosave(self):
        try:
            write_file(user_file(), self.project.save().encode())
        except OSError:
            pass        # only a safety net; Save as tells about a full disk

    def finish(self):
        """The window is closing."""
        self.stop()
        if self.made:
            self.autosave()
        for t in [self.download, *self.skin_jobs.values()]:
            if t and t.isRunning():
                t.requestInterruption()
                if not t.wait(3000):
                    t.terminate()
                    t.wait()
        if self.assets:
            self.assets.close()

    def load_last(self):
        try:
            with open(user_file(), encoding="utf-8") as f:
                self.project = model.Project.load(f.read())
        except (OSError, ValueError):
            pass
        self.history, self.now = [], -1
        self.commit("", force=True)
        self.show_project()
        self.view.frame()

    # ---- showing
    def show_project(self):
        """After the model was replaced or its list changed."""
        for box, v in ((self.loop, self.project.loop), (self.smooth, self.project.smooth)):
            box.blockSignals(True)
            box.setChecked(v)
            box.blockSignals(False)
        self.length.blockSignals(True)
        self.length.setValue(self.project.length / 20)
        self.length.blockSignals(False)
        self.tick = min(self.tick, self.project.length)
        self.fill_tree()
        self.show_settings()
        self.refresh()

    def fill_tree(self):
        self.tree.blockSignals(True)
        closed = {id(it.data(0, NODE)) for it in self.tree_items() if not it.isExpanded()}
        self.tree.clear()
        self.tree.root = self.project.root

        def put(node, parent):
            it = QTreeWidgetItem(parent)
            it.setText(0, node.name or KIND_NAMES[node.kind])
            it.setData(0, NODE, node)
            it.setToolTip(0, KIND_NAMES[node.kind] + ". Double-click to rename; untick to hide it here.")
            it.setCheckState(0, Qt.CheckState.Unchecked if node.hidden else Qt.CheckState.Checked)
            flags = it.flags() | Qt.ItemFlag.ItemIsEditable
            it.setFlags(flags if node.kind == "group" else flags & ~Qt.ItemFlag.ItemIsDropEnabled)
            for c in node.children:
                put(c, it)
            it.setExpanded(id(node) not in closed)

        for n in self.project.root.children:
            put(n, self.tree)
        self.tree.blockSignals(False)
        self.show_selection()

    def tree_items(self):
        todo = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while todo:
            it = todo.pop()
            yield it
            todo += [it.child(i) for i in range(it.childCount())]

    def show_selection(self):
        self.tree.blockSignals(True)
        for it in self.tree_items():
            on = it.data(0, NODE) in self.selected
            it.setSelected(on)
            if on and len(self.selected) == 1:
                self.tree.scrollToItem(it)
                self.tree.setCurrentItem(it)
        self.tree.blockSignals(False)

    def select(self, nodes):
        self.selected = list(dict.fromkeys(nodes))
        self.show_selection()
        self.show_settings()
        self.refresh()

    def moment_now(self):
        return self.tick if self.animating else None

    def world(self, node):
        return node.world(self.moment_now(), self.project.smooth)

    def top(self):
        """The selected pieces, without those inside a selected group."""
        def inside(n):
            while n.parent:
                n = n.parent
                if n in self.selected:
                    return True
            return False
        return [n for n in self.selected if not inside(n)]

    def refresh(self, *_):
        """Draws the model as it is now."""
        if not self.made or not self.assets:
            return
        pieces, outlines, boxes = [], [], []

        def visit(node, matrix, hidden):
            matrix = model.mul(matrix, node.local(self.moment_now(), self.project.smooth))
            hidden = hidden or node.hidden
            corners = []
            if node.kind == "group":
                for c in node.children:
                    corners += visit(c, matrix, hidden)
            elif not hidden:
                pieces.append((node, matrix))
                mesh = self.assets.mesh(node)
                corners = [model.apply(matrix, c) for c in box_corners(mesh.low, mesh.high)]
                if node in self.selected:
                    outlines.append(corners)
            if node.kind == "group" and node in self.selected and corners:
                # the box turns with the group
                back = model.inverse(matrix)
                inside = [model.apply(back, c) for c in corners] if back else corners
                low = [min(c[i] for c in inside) for i in range(3)]
                high = [max(c[i] for c in inside) for i in range(3)]
                outlines.append([model.apply(matrix, c) if back else c for c in box_corners(low, high)])
            if node in self.selected:
                boxes.extend(corners)
            return corners

        for n in self.project.root.children:
            visit(n, model.IDENTITY, False)
        self.boxes = boxes
        self.view.tool = next(t for t in ("move", "rotate", "scale") if self.actions_[t].isChecked())
        self.view.set_scene(pieces, set(self.selected), outlines, self.gizmo())
        self.show_numbers()
        some = bool(self.selected)
        for k in ("double", "delete", "copy"):
            self.actions_[k].setEnabled(some)
        self.actions_["group"].setEnabled(some)
        self.actions_["ungroup"].setEnabled(any(n.kind == "group" for n in self.selected))
        t = self.timeline
        t.length, t.tick = self.project.length, self.tick
        t.marks = {k for n in self.selected for k in n.keys}
        t.others = {k for n in self.project.root.walk() for k in n.keys}
        t.update()
        self.moment.setText(f"{self.tick / 20:.2f} s (tick {self.tick})")
        self.drop_pose.setEnabled(self.tick in t.marks)

    def gizmo(self):
        top = self.top()
        if not top:
            return None
        spots = [n.pivot_world(self.moment_now(), self.project.smooth) for n in top]
        middle = tuple(sum(p[i] for p in spots) / len(spots) for i in range(3))
        axes = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        # a piece grows along its own sides, whichever way it is turned
        if len(top) == 1 and (self.own_axes.isChecked() or self.actions_["scale"].isChecked()):
            n = top[0]
            m = n.parent.world(self.moment_now(), self.project.smooth)
            m = model.mul(m, model.euler_matrix(n.pose(self.moment_now(), self.project.smooth)[1]))
            own = []
            for a in axes:
                v = model.direction(m, a)
                size = math.sqrt(sum(x * x for x in v))
                own.append(tuple(x / size for x in v) if size > 1e-9 else a)
            axes = own
        return middle, axes

    # ---- picking and moving in the view
    def clicked(self, node, more):
        if node is None:
            if not more:
                self.select([])
            return
        # the whole group first; clicking it again goes one step further in
        line = [node]
        while line[0].parent.parent:
            line.insert(0, line[0].parent)
        chosen = line[0]
        if not more:
            for outer, inner in zip(line, line[1:]):
                if self.selected == [outer] or (len(self.selected) == 1 and self.selected[0].parent is outer):
                    chosen = inner
        if more:
            self.select([n for n in self.selected if n is not chosen] if chosen in self.selected
                        else self.selected + [chosen])
        else:
            self.select([chosen])

    def boxed(self, nodes, more):
        found = []
        for n in nodes:
            while n.parent.parent:
                n = n.parent
            found.append(n)
        self.select((self.selected if more else []) + found)

    def set_tool(self, _key):
        self.refresh()

    def drag_started(self):
        self.stop()
        self.held = {n: (self.world(n), n.pose(self.moment_now(), self.project.smooth), n.to_dict())
                     for n in self.top()}

    def snapped(self, value, box, free):
        step = box.currentData()
        return round(value / step) * step if self.snap.isChecked() != free else value

    def put(self, node, world):
        """Stands a piece somewhere in the world, now or for good."""
        undo = model.inverse(node.parent.world(self.moment_now(), self.project.smooth))
        if not undo:
            return
        local = model.mul(undo, world)
        near = node.pose(self.moment_now(), self.project.smooth)[1]
        if self.animating:
            pose = node.split(local, near, keep=True)
            if pose:
                node.set_key(self.tick, pose[:3])
        else:
            node.pos, node.rot, node.scale, node.base = node.split(local, near)

    def set_pose(self, node, pose):
        if self.animating:
            node.set_key(self.tick, pose)
        else:
            node.pos, node.rot, node.scale = (list(p) for p in pose)

    def dragged_move(self, far, free):
        axes = self.view.drag["axes"]
        far = [self.snapped(v, self.move_step, free) for v in far]
        d = [sum(axes[j][i] * far[j] for j in range(3)) for i in range(3)]
        for n, (world, _pose, _all) in self.held.items():
            self.put(n, model.mul(model.translation(*d), world))
        self.refresh()

    def dragged_turn(self, axis, degrees, free):
        x, y, z = self.view.drag["middle"]
        turn = model.axis_rotation(axis, self.snapped(degrees, self.turn_step, free))
        turn = looks.around(turn, x, y, z)
        for n, (world, _pose, _all) in self.held.items():
            self.put(n, model.mul(turn, world))
        self.refresh()

    def dragged_scale(self, axis, factor, free):
        which = range(3) if axis == -1 else (axis,)
        if len(self.held) == 1:
            (n, (_world, (pos, rot, scale), _all)), = self.held.items()
            new = list(scale)
            for i in which:
                v = scale[i] * factor
                if self.snap.isChecked() != free:
                    v = round(v * 16) / 16 or math.copysign(1 / 16, scale[i])
                new[i] = v if abs(v) > 1e-3 else math.copysign(1e-3, scale[i])
            self.set_pose(n, (pos, rot, new))
        else:
            x, y, z = self.view.drag["middle"]
            factor = max(.01, factor)
            if self.snap.isChecked() != free:
                factor = max(1 / 16, round(factor * 16) / 16)
            grow = looks.around(model.scaling(*(factor if i in which else 1.0 for i in range(3))), x, y, z)
            for n, (world, _pose, _all) in self.held.items():
                self.put(n, model.mul(grow, world))
        self.refresh()

    def drag_finished(self, keep):
        if not keep:
            for n, (_world, _pose, was) in self.held.items():
                old = model.Node.from_dict({**was, "children": []})
                n.pos, n.rot, n.scale, n.base, n.keys = old.pos, old.rot, old.scale, old.base, old.keys
        self.held = {}
        self.refresh()
        self.commit("")

    def escape(self):
        if not self.view.cancel():
            self.select([])

    def frame(self):
        self.view.frame(self.boxes)

    # ---- the list
    def tree_selected(self):
        self.selected = [it.data(0, NODE) for it in self.tree.selectedItems()]
        self.show_settings()
        self.refresh()

    def tree_edited(self, item, _column):
        node = item.data(0, NODE)
        node.name = item.text(0).strip() or KIND_NAMES[node.kind]
        node.hidden = item.checkState(0) == Qt.CheckState.Unchecked
        self.refresh()
        self.commit("")

    def tree_dropped(self, target, index):
        moving = [n for n in self.project.root.walk() if n in self.top()]
        if any(target is x for n in moving for x in n.walk()):
            return          # a group can't go inside itself
        before = target.children[index:]
        spot = next((c for c in before if c not in moving), None)
        for n in moving:
            n.move_to(target, target.children.index(spot) if spot else len(target.children), self.project.smooth)
        QTimer.singleShot(0, self.fill_tree)
        self.refresh()
        self.commit("")

    # ---- changing the model
    def place_for_new(self):
        """The group new pieces go in: the one being worked in."""
        if len(self.selected) == 1:
            n = self.selected[0]
            return n if n.kind == "group" else n.parent
        return self.project.root

    def insert(self, nodes, what=""):
        parent = self.place_for_new()
        for n in nodes:
            parent.add(n)
        self.selected = nodes
        self.show_project()
        self.commit(what)
        self.fetch_skins()

    def add_piece(self, kind):
        if kind in ("block", "item"):
            p = Picker(self.assets, kind, self)
            if p.exec() != QDialog.DialogCode.Accepted:
                return
            self.insert([model.new_piece(kind, p.value())])
        elif kind == "head":
            name, ok = QInputDialog.getText(self, "Player head", "Whose head? (a Minecraft player's name)")
            if ok:
                n = model.new_piece("head", name.strip())
                n.pos = [.5, .5, .5]
                self.insert([n])
        else:
            n = model.new_piece("text")
            n.pos = [.5, 1.25, .5]
            self.insert([n])

    def fresh(self, nodes):
        return [model.Node.from_dict(n.to_dict()) for n in nodes]

    def duplicate(self):
        top = self.top()
        if not top:
            return
        copies = self.fresh(top)
        for n, c in zip(top, copies):
            n.parent.add(c, n.parent.children.index(n) + 1)
        self.selected = copies
        self.show_project()
        self.commit("")

    def delete(self):
        if not self.selected or self.view.drag:
            return
        for n in self.top():
            n.remove()
        self.selected = []
        self.show_project()
        self.commit("")

    def group(self):
        top = [n for n in self.project.root.walk() if n in self.top()]
        if not top:
            return
        parent = top[0].parent
        g = parent.add(model.new_piece("group"), parent.children.index(top[0]))
        for n in top:
            n.move_to(g, smooth=self.project.smooth)
        spots = [model.apply(n.local(), c) for n in top for c in self.corners(n)]
        if spots:
            g.pivot = [(min(p[i] for p in spots) + max(p[i] for p in spots)) / 2 for i in range(3)]
        self.selected = [g]
        self.show_project()
        self.commit("")

    def corners(self, node):
        """The corners of a piece or of everything in a group, in its own space."""
        if node.kind != "group":
            mesh = self.assets.mesh(node)
            return box_corners(mesh.low, mesh.high)
        return [model.apply(c.local(), p) for c in node.children for p in self.corners(c)]

    def ungroup(self):
        out = []
        for g in self.top():
            if g.kind != "group":
                out.append(g)
                continue
            for c in list(g.children):
                c.move_to(g.parent, g.parent.children.index(g), self.project.smooth)
                out.append(c)
            g.remove()
        self.selected = out
        self.show_project()
        self.commit("")

    def select_all(self):
        self.select(list(self.project.root.children))

    def copy(self):
        top = self.top()
        if top:
            m = QMimeData()
            m.setData(PIECES_MIME, json.dumps([n.to_dict() for n in top]).encode())
            QGuiApplication.clipboard().setMimeData(m)

    def paste(self):
        m = QGuiApplication.clipboard().mimeData()
        if m and m.hasFormat(PIECES_MIME):
            try:
                self.insert([model.Node.from_dict(d) for d in json.loads(bytes(m.data(PIECES_MIME)))])
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        elif m and m.hasText() and "summon" in m.text():
            self.read_command(m.text())
        else:
            self.paste_dialog()

    def paste_dialog(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "Paste a /summon command", "Paste one or more /summon commands of a model made of display entities:")
        if ok and text.strip():
            self.read_command(text)

    def read_command(self, text):
        try:
            nodes = model.read_commands(text)
        except (ValueError, RecursionError) as e:
            QMessageBox.warning(self, "Paste a /summon command", f"That command could not be read: {e}.")
            return
        if len(nodes) > 1:
            g = model.new_piece("group", "Pasted model")
            for n in nodes:
                g.add(n)
            spots = self.corners(g)
            g.pivot = [(min(p[i] for p in spots) + max(p[i] for p in spots)) / 2 for i in range(3)]
            nodes = [g]
        self.selected = []
        self.insert(nodes)
        self.frame()

    # ---- files
    def sure(self):
        """Asks before a model that is not in a file goes away."""
        if not self.project.root.children:
            return True
        try:
            with open(self.path, encoding="utf-8") as f:
                if self.path and f.read() == self.project.save():
                    return True
        except OSError:
            pass
        b = QMessageBox.StandardButton
        got = QMessageBox.question(self, "3D model", "Save this model first?", b.Save | b.Discard | b.Cancel)
        return got == b.Discard or (got == b.Save and self.save_as())

    def replace(self, project, path):
        self.stop()
        self.project, self.path, self.selected, self.tick = project, path, [], 0
        self.history, self.now = [], -1
        self.show_project()
        self.commit("", force=True)
        self.fetch_skins()
        self.view.frame()

    def new(self):
        if self.sure():
            self.replace(model.Project(), "")

    def open(self):
        if not self.sure():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open a model", os.path.dirname(self.path), "Models (*.mcmodel)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                project = model.Project.load(f.read())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Open a model", f"That file could not be opened: {e}.")
            return
        self.replace(project, path)

    def ask_name(self, title):
        name, ok = QInputDialog.getText(self, title, "Name of the model:", text=self.project.name)
        if not ok or not name.strip():
            return False
        self.project.name = name.strip()
        self.commit("")
        return True

    def save_as(self):
        start = self.path or os.path.join(os.path.expanduser("~"), model.slug(self.project.name) + ".mcmodel")
        path, _ = QFileDialog.getSaveFileName(self, "Save the model", start, "Models (*.mcmodel)")
        if not path:
            return False
        if not path.endswith(".mcmodel"):
            path += ".mcmodel"
        if not self.path:
            self.project.name = os.path.basename(path)[:-len(".mcmodel")]
            self.commit("")
        try:
            write_file(path, self.project.save().encode())
        except OSError as e:
            QMessageBox.warning(self, "Save the model", f"The model could not be saved: {e}.")
            return False
        self.path = path
        return True

    def save_pack(self):
        if not self.project.root.pieces():
            QMessageBox.information(self, "Data pack", "The model is empty. Add a block first.")
            return
        if not self.ask_name("Data pack"):
            return
        ns = model.slug(self.project.name)
        start = os.path.join(self.settings.value("model/pack_folder", os.path.expanduser("~")), ns + ".zip")
        path, _ = QFileDialog.getSaveFileName(self, "Save the data pack", start, "Data packs (*.zip)")
        if not path:
            return
        if not path.endswith(".zip"):
            path += ".zip"
        try:
            write_file(path, model.datapack_zip(model.datapack(self.project, self.d)))
        except OSError as e:
            QMessageBox.warning(self, "Data pack", f"The data pack could not be saved: {e}.")
            return
        self.settings.setValue("model/pack_folder", os.path.dirname(path))
        more = f"\n/function {ns}:play and /function {ns}:stop start and stop the nearest one." \
            if self.project.animated else ""
        QMessageBox.information(
            self, "Data pack",
            f"Saved for Minecraft {self.d.version}. Put it in the world's datapacks folder and run /reload, then:\n\n"
            f"/function {ns}:summon places the model where you stand.\n"
            f"/function {ns}:remove takes the nearest one away.{more}")

    # ---- animation
    def set_animating(self, on):
        self.stop()
        self.animating = on
        self.time_box.setVisible(on)
        self.refresh()

    def seek(self, tick):
        if self.play_timer.isActive():
            self.stop()
        self.tick = max(0, min(self.project.length, tick))
        self.refresh()

    def play(self):
        if self.play_timer.isActive():
            self.stop()
            return
        if not self.animate.isChecked():
            self.animate.setChecked(True)
        if self.tick >= self.project.length:
            self.tick = 0
        self.play_from = (time.monotonic(), self.tick)
        self.play_timer.start()
        self.actions_["play"].setText("Stop")
        self.actions_["play"].setIcon(QIcon.fromTheme("media-playback-stop"))

    def play_step(self):
        if not self.isVisible():
            self.stop()
            return
        began, at = self.play_from
        t = at + (time.monotonic() - began) * 20
        if t >= self.project.length:
            if not self.project.loop:
                self.tick = self.project.length
                self.stop()
                self.refresh()
                return
            t %= self.project.length
        whole, self.tick = self.tick, t
        if whole != t:
            self.draw_only()

    def draw_only(self):
        """A moment while playing: just the picture and the timeline."""
        exact, smooth = self.tick, self.project.smooth
        pieces = []
        for n in self.project.root.pieces():
            at, hidden = n, False
            while at:
                hidden, at = hidden or at.hidden, at.parent
            if not hidden:
                pieces.append((n, n.world(exact, smooth)))
        self.view.set_scene(pieces, set(), [], None)
        self.timeline.tick = exact
        self.timeline.update()

    def stop(self):
        if self.play_timer.isActive():
            self.play_timer.stop()
            self.tick = max(0, min(self.project.length, round(self.tick)))
            self.actions_["play"].setText("Play")
            self.actions_["play"].setIcon(QIcon.fromTheme("media-playback-start"))
            self.refresh()

    def set_project(self, key, value):
        setattr(self.project, key, value)
        self.refresh()
        self.commit(key)

    def set_length(self, seconds):
        length = max(1, round(seconds * 20))
        last = max((t for n in self.project.root.walk() for t in n.keys), default=0)
        if length < last:
            length = last           # never cut poses off
            self.length.blockSignals(True)
            self.length.setValue(length / 20)
            self.length.blockSignals(False)
        self.tick = min(self.tick, length)
        self.set_project("length", length)

    def keep_pose(self):
        self.stop()
        for n in self.selected:
            n.set_key(self.tick, n.pose(self.tick, self.project.smooth))
        self.refresh()
        self.commit("")

    def remove_pose(self):
        self.stop()
        for n in self.selected:
            n.keys.pop(self.tick, None)
        self.refresh()
        self.commit("")

    def retime(self, old, new):
        if old < 0:
            self.commit("")
            return
        for n in self.selected:
            if old in n.keys and new not in n.keys:
                n.keys[new] = n.keys.pop(old)
        self.tick = new
        self.refresh()

    # ---- the settings on the right
    def show_settings(self):
        if not self.made or not self.d:
            return
        clear_layout(self.panel_lay)
        self.numbers = {}
        if len(self.selected) != 1:
            text = "Nothing is selected.\n\nAdd a block, an item, text or a player head at the top, or click a piece." \
                if not self.selected else \
                f"{len(self.selected)} pieces are selected.\n\nMove them with the handles, or press Group to keep them together."
            label = QLabel(text)
            label.setWordWrap(True)
            self.panel_lay.addWidget(label)
            self.panel_lay.addStretch()
            return
        node = self.selected[0]
        title = QLabel(KIND_NAMES[node.kind])
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        self.panel_lay.addWidget(title)
        look = QFormLayout()
        look.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        getattr(self, "settings_" + node.kind)(node, look)
        self.panel_lay.addLayout(look)

        place = QFormLayout()
        place.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        for key, text, step, tip in (("pos", "Position", 1 / 16, "In blocks. 1 pixel is 0.0625."),
                                     ("rot", "Rotation", 5, "In degrees. More than 360 is fine in an animation."),
                                     ("scale", "Size", 1 / 16, "1 is normal size."),
                                     ("pivot", "Turning point", 1 / 16, "The point it turns and grows around.")):
            w = Numbers(step, 2 if key == "rot" else 4, "°" if key == "rot" else "")
            w.setToolTip(tip)
            w.changed.connect(lambda i, v, key=key: self.number_changed(node, key, i, v))
            place.addRow(text, w)
            self.numbers[key] = w
        self.panel_lay.addLayout(place)

        if node.kind != "group":
            more = QFormLayout()
            more.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            light = QSpinBox()
            light.setRange(-1, 15)
            light.setSpecialValueText("like the place it is in")
            light.setValue(-1 if node.props.get("brightness") is None else node.props["brightness"])
            light.valueChanged.connect(lambda v: self.set_prop(node, "brightness", v if v >= 0 else None))
            more.addRow("Light", light)
            glow, color = QCheckBox("Outline"), ColorButton(node.props.get("glow") or "#ffffff")
            glow.setChecked(bool(node.props.get("glow")))
            color.setEnabled(glow.isChecked())
            glow.toggled.connect(color.setEnabled)
            glow.toggled.connect(lambda on: self.set_prop(node, "glow", color.color if on else None))
            color.picked.connect(lambda c: self.set_prop(node, "glow", c))
            row = QHBoxLayout()
            row.addWidget(glow)
            row.addWidget(color)
            more.addRow("Glow", row)
            board = QComboBox()
            for text, v in (("Never", "fixed"), ("Left and right", "vertical"), ("Up and down", "horizontal"),
                            ("Always", "center")):
                board.addItem(text, v)
            board.setCurrentIndex(max(0, board.findData(node.props.get("billboard", "fixed"))))
            board.setToolTip("Turn to whoever looks at it. Seen only in the game, not here.")
            board.currentIndexChanged.connect(lambda _i: self.set_prop(node, "billboard", board.currentData()))
            more.addRow("Face the player", board)
            far = QDoubleSpinBox()
            far.setRange(.1, 100)
            far.setSingleStep(.5)
            far.setPrefix("× ")
            far.setValue(node.props.get("view_range", 1.0))
            far.setToolTip("How far away it can be seen. 1 is normal.")
            far.valueChanged.connect(lambda v: self.set_prop(node, "view_range", v))
            more.addRow("Seen from", far)
            self.panel_lay.addLayout(more)
        self.panel_lay.addStretch()
        self.show_numbers()

    def show_numbers(self):
        if len(self.selected) == 1 and getattr(self, "numbers", None):
            n = self.selected[0]
            pos, rot, scale = n.pose(self.moment_now(), self.project.smooth)
            for key, v in (("pos", pos), ("rot", rot), ("scale", scale), ("pivot", n.pivot)):
                self.numbers[key].show_values(v)

    def number_changed(self, node, key, i, value):
        if key == "pivot":
            p = list(node.pivot)
            p[i] = value
            node.set_pivot(p)
        else:
            pose = [list(p) for p in node.pose(self.moment_now(), self.project.smooth)]
            pose[("pos", "rot", "scale").index(key)][i] = value
            self.set_pose(node, pose)
        self.refresh()
        self.commit(f"{key}{i}{id(node)}")

    def set_prop(self, node, key, value):
        if value is None:
            node.props.pop(key, None)
        else:
            node.props[key] = value
        self.refresh()
        self.commit(f"{key}{id(node)}")

    def renamed(self, node, old, new):
        """The name follows what the piece is, unless the player gave it one."""
        if node.name == old:
            node.name = new
            for it in self.tree_items():
                if it.data(0, NODE) is node:
                    self.tree.blockSignals(True)
                    it.setText(0, new)
                    self.tree.blockSignals(False)

    def change_what(self, node):
        p = Picker(self.assets, node.kind, self, node.props[node.kind])
        if p.exec() == QDialog.DialogCode.Accepted and p.value() != node.props[node.kind]:
            self.renamed(node, node.props[node.kind], p.value())
            node.props[node.kind] = p.value()
            for k in ("extra", "extra_new"):
                node.props.pop(k, None)
            if node.kind == "block":
                known = self.d.blocks.get(p.value(), {})
                node.props["state"] = {k: v for k, v in node.props["state"].items() if v in known.get(k, [])}
            self.show_settings()
            self.refresh()
            self.commit("")

    def what_button(self, node):
        name = node.props[node.kind]
        b = QPushButton(QIcon(icon_of(self.assets, node.kind, name)), name.replace("_", " "))
        b.setIconSize(QSize(32, 32))
        b.setToolTip("Pick another one")
        b.clicked.connect(lambda: self.change_what(node))
        return b

    def settings_group(self, node, form):
        label = QLabel(f"{len(node.pieces())} pieces that move together. Click a piece again in the view to "
                       "work on it alone.")
        label.setWordWrap(True)
        form.addRow(label)

    def settings_block(self, node, form):
        form.addRow(self.what_button(node))
        usual = self.d.defaults.get(node.props["block"], {})
        for key, values in self.d.blocks.get(node.props["block"], {}).items():
            box = QComboBox()
            box.addItems(values)
            box.setCurrentText(node.props["state"].get(key) or usual.get(key, values[0]))

            def set_state(v, key=key):
                node.props["state"] = {**node.props["state"], key: v}
                self.refresh()
                self.commit("")

            box.currentTextChanged.connect(set_state)
            form.addRow(key.replace("_", " ").capitalize(), box)

    def context_box(self, node, form):
        box = QComboBox()
        for text, v in (("As it is", "none"), ("Worn on a head", "head"), ("In the inventory", "gui"),
                        ("Dropped", "ground"), ("In an item frame", "fixed"),
                        ("In the right hand", "thirdperson_righthand"), ("In the left hand", "thirdperson_lefthand"),
                        ("Right hand, own view", "firstperson_righthand"),
                        ("Left hand, own view", "firstperson_lefthand")):
            box.addItem(text, v)
        box.setCurrentIndex(max(0, box.findData(node.props.get("context", "none"))))
        box.currentIndexChanged.connect(lambda _i: self.set_prop(node, "context", box.currentData()))
        form.addRow("Shown", box)

    def settings_item(self, node, form):
        form.addRow(self.what_button(node))
        self.context_box(node, form)

    def settings_head(self, node, form):
        name = QLineEdit(node.props.get("owner", ""))
        name.setPlaceholderText("a player's name")
        texture = QLineEdit(node.props.get("texture", ""))
        texture.setPlaceholderText("from a head website")
        texture.setToolTip("The long “Value” text that head websites give. It keeps the look even if the "
                           "player changes skin.")

        def set_owner():
            if name.text().strip() != node.props.get("owner", ""):
                self.renamed(node, node.props.get("owner") or "head", name.text().strip() or "head")
                node.props.update(owner=name.text().strip(), texture="")
                self.head_changed()

        def set_texture():
            if texture.text().strip() != node.props.get("texture", ""):
                node.props["texture"] = texture.text().strip()
                self.head_changed()

        name.editingFinished.connect(set_owner)
        texture.editingFinished.connect(set_texture)
        form.addRow("Player", name)
        form.addRow("Skin texture", texture)
        key = (node.props.get("owner", ""), node.props.get("texture", ""))
        if key in self.failed_skins:
            why = QLabel(f"No skin found: {self.failed_why}. The game may still show it.")
            why.setWordWrap(True)
            form.addRow(why)
        self.context_box(node, form)

    def head_changed(self):
        self.failed_skins.clear()
        self.refresh()
        self.commit("")
        self.fetch_skins()

    def fetch_skins(self):
        for n in self.project.root.pieces():
            key = (n.props.get("owner", ""), n.props.get("texture", ""))
            if n.kind != "head" or not any(key) or key in self.assets.skins or key in self.skin_jobs \
                    or key in self.failed_skins:
                continue
            job = self.skin_jobs[key] = looks.SkinFetch(*key, self)
            job.done.connect(lambda _owner, texture, png, why, key=key: self.got_skin(key, texture, png, why))
            job.start()

    def got_skin(self, key, texture, png, why):
        job = self.skin_jobs.pop(key)
        job.wait()
        job.deleteLater()
        im = QImage.fromData(png) if png else QImage()
        if im.isNull() or im.width() != 64 or im.height() not in (32, 64):
            self.failed_skins.add(key)
            self.failed_why = why or "the picture is not a skin"
        else:
            self.assets.skins[(key[0], texture)] = im
            for n in self.project.root.pieces():
                if n.kind == "head" and (n.props.get("owner", ""), n.props.get("texture", "")) == key:
                    n.props["texture"] = texture
        if any(n.kind == "head" for n in self.selected):
            self.show_settings()
        self.refresh()
        self.commit("skin")

    def settings_text(self, node, form):
        p = node.props
        parts = p["parts"]
        edit = QPlainTextEdit("".join(x["text"] for x in parts))
        edit.setMaximumHeight(90)

        def set_text():
            # several styles in one text (from a pasted command) become the first one
            first = {k: v for k, v in node.props["parts"][0].items() if k != "text"}
            old = "".join(x["text"] for x in node.props["parts"])
            new = edit.toPlainText()
            if new != old:
                node.props["parts"] = [{"text": new or " ", **first}]
                self.renamed(node, text_name(old), text_name(new))
                self.refresh()
                self.commit(f"text{id(node)}")

        edit.textChanged.connect(set_text)
        form.addRow(edit)

        def set_style(key, value):
            new = [dict(x) for x in node.props["parts"]]
            for x in new:
                if value:
                    x[key] = value
                else:
                    x.pop(key, None)
            node.props["parts"] = new
            self.refresh()
            self.commit(f"{key}{id(node)}")

        color = ColorButton(f"#{looks.text_color(parts[0].get('color', 'white')):06x}")
        color.picked.connect(lambda c: set_style("color", c))
        form.addRow("Colour", color)
        row = QHBoxLayout()
        for key, text in (("bold", "B"), ("italic", "I"), ("underlined", "U"), ("strikethrough", "S")):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(key.capitalize())
            b.setCheckable(True)
            f = b.font()
            f.setBold(key == "bold")
            f.setItalic(key == "italic")
            f.setUnderline(key == "underlined")
            f.setStrikeOut(key == "strikethrough")
            b.setFont(f)
            b.setChecked(bool(parts[0].get(key)))
            b.toggled.connect(lambda on, key=key: set_style(key, on))
            row.addWidget(b)
        row.addStretch()
        form.addRow("Style", row)
        align = QComboBox()
        align.addItems(["center", "left", "right"])
        align.setCurrentText(p.get("align", "center"))
        align.currentTextChanged.connect(lambda v: self.set_prop(node, "align", v))
        form.addRow("Align", align)
        width = QSpinBox()
        width.setRange(1, 10000)
        width.setValue(p.get("width", 200))
        width.setToolTip("The longest a line can be before it breaks, in pixels")
        width.valueChanged.connect(lambda v: self.set_prop(node, "width", v))
        form.addRow("Line width", width)
        back = p.get("background", model.DEFAULT_BACKGROUND)
        shade, solid = ColorButton(f"#{back & 0xFFFFFF:06x}"), QSpinBox()
        solid.setRange(0, 100)
        solid.setSuffix(" %")
        solid.setToolTip("How solid the background is. 0 is none.")
        solid.setValue(round((back >> 24) / 2.55))

        def set_back(*_):
            self.set_prop(node, "background", round(solid.value() * 2.55) << 24 | int(shade.color[1:], 16))

        shade.picked.connect(set_back)
        solid.valueChanged.connect(set_back)
        row = QHBoxLayout()
        row.addWidget(shade)
        row.addWidget(solid)
        form.addRow("Background", row)
        faint = QSpinBox()
        faint.setToolTip("How solid the letters are")
        faint.setRange(11, 100)
        faint.setSuffix(" %")
        faint.setValue(round(p.get("opacity", 255) / 2.55))
        faint.valueChanged.connect(lambda v: self.set_prop(node, "opacity", round(v * 2.55)))
        form.addRow("Letters", faint)
        for key, text in (("shadow", "Shadow"), ("see_through", "Seen through walls")):
            box = QCheckBox(text)
            box.setChecked(bool(p.get(key)))
            box.toggled.connect(lambda on, key=key: self.set_prop(node, key, on))
            form.addRow(box)

    # ---- the command
    def set_for_block(self, on):
        """For a command block the model stands on top of it, lined up with the blocks."""
        self.for_block = on
        if self.made and self.stack.currentIndex() == 1:
            self.send_output()

    def send_output(self):
        if not self.made or self.stack.currentIndex() != 1:
            return
        where = "~-0.5 ~0.5 ~-0.5" if self.for_block else "~ ~ ~"
        commands = model.summon_commands(self.project, self.d, where)
        notes = []
        if not commands:
            notes.append("Add a block, an item, text or a player head to begin.")
        lists = {"block": self.d.blocks, "item": set(self.d.ids.get("item", []))}
        gone = sorted({n.props[n.kind] for n in self.project.root.pieces()
                       if n.kind in lists and n.props[n.kind] not in lists[n.kind]})
        if gone:
            notes.append(f"Not in Minecraft {self.d.version}: {', '.join(gone[:5])}.")
        unseen = sorted({n.props["block"] for n in self.project.root.pieces()
                         if n.kind == "block" and n.props["block"] not in gone
                         and looks.invisible(n.props["block"], self.d.v)})
        if unseen:
            notes.append(f"Minecraft {self.d.version} can't show these as a block, add them as an item: "
                         f"{', '.join(unseen[:5])}.")
        if self.project.animated:
            notes.append("The command places the model standing still. To see it move, use Model → Save as data pack.")
        self.output.emit(commands, notes)


def text_name(text):
    """What a text piece is called in the list."""
    return re.sub(r"\s+", " ", text).strip()[:30] or "text"
