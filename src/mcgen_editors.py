# SPDX-License-Identifier: GPL-3.0-or-later
"""The input widgets of the Command Generator: one kind per argument type of
Minecraft's command tree (who, where, item, block, text, numbers...)."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDoubleValidator
from PyQt6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QCompleter, QDoubleSpinBox, QFrame, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QToolButton,
    QVBoxLayout, QWidget,
)

import mcgen_data as data
import mcgen_format as fmt

INT_MIN, INT_MAX = -2147483648, 2147483647


def nice(i):
    """'minecraft:diamond_sword' -> 'diamond_sword'."""
    return i.replace("minecraft:", "")


class SearchCombo(QComboBox):
    """A drop-down you can also type in; typing finds any id containing the text."""

    def __init__(self, items, value="", placeholder=""):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(20)
        self.setMinimumContentsLength(18)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.addItems(items)
        c = QCompleter(items, self)
        c.setFilterMode(Qt.MatchFlag.MatchContains)
        c.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setCompleter(c)
        self.lineEdit().setPlaceholderText(placeholder)
        self.setCurrentText(value)

    def value(self):
        return self.currentText().strip()


class Editor(QWidget):
    """Base of every argument editor. value() is the command text for it, '' if unset."""
    changed = pyqtSignal()
    big = False   # big editors go under their row instead of beside it

    def value(self):
        return ""


class LineEditor(Editor):
    def __init__(self, placeholder="", text="", quote=False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(text)
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(self.changed)
        self.quote = quote
        lay.addWidget(self.edit)

    def value(self):
        t = self.edit.text()
        if self.quote and t and (not t.replace("_", "").replace("-", "").replace(".", "").replace("+", "").isalnum()):
            return fmt.snbt_str(t)
        return t.strip() if not self.quote else t


class NumberEditor(Editor):
    def __init__(self, floating=False, lo=None, hi=None, default=None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if floating:
            self.spin = QDoubleSpinBox()
            self.spin.setDecimals(3)
            self.spin.setRange(lo if lo is not None else -1e9, hi if hi is not None else 1e9)
        else:
            self.spin = QSpinBox()
            self.spin.setRange(int(lo) if lo is not None else INT_MIN, int(hi) if hi is not None else INT_MAX)
        self.floating = floating
        if default is None:
            default = 0
        if lo is not None:
            default = max(default, lo)
        if hi is not None:
            default = min(default, hi)
        self.spin.setValue(default)
        self.spin.valueChanged.connect(self.changed)
        self.spin.setMinimumWidth(110)
        lay.addWidget(self.spin)
        lay.addStretch()

    def value(self):
        v = self.spin.value()
        if self.floating:
            return f"{v:g}"
        return str(v)


class ChoiceEditor(Editor):
    def __init__(self, options, editable=False, value=None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = SearchCombo(options) if editable else QComboBox()
        if not editable:
            self.combo.addItems(options)
        if value is not None:
            self.combo.setCurrentText(value)
        self.combo.currentTextChanged.connect(self.changed)
        lay.addWidget(self.combo)
        lay.addStretch()

    def value(self):
        return self.combo.currentText().strip()


class IdEditor(Editor):
    """Pick an id from one of the game's lists (items, effects, biomes, sounds...)."""

    def __init__(self, ids, value=None, tags=False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        hint = "type to search" + (", or #tag" if tags else "")
        self.combo = SearchCombo(ids, value if value is not None else (ids[0] if ids else ""), hint)
        self.combo.currentTextChanged.connect(self.changed)
        lay.addWidget(self.combo, 1)

    def value(self):
        return self.combo.value()


class CoordEditor(Editor):
    """x y z (or two of them): exact, relative to you (~) or where you look (^)."""
    MODES = [("Relative to you  ~", "~"), ("Exact coordinates", ""), ("Where you look  ^", "^")]

    def __init__(self, axes=("X", "Y", "Z"), allow_local=True):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox()
        for label, m in self.MODES:
            if m != "^" or allow_local:
                self.mode.addItem(label, m)
        self.mode.currentIndexChanged.connect(self.changed)
        lay.addWidget(self.mode)
        self.fields = []
        v = QDoubleValidator()
        for a in axes:
            e = QLineEdit()
            e.setPlaceholderText(a)
            e.setValidator(v)
            e.setMaximumWidth(90)
            e.textChanged.connect(self.changed)
            lay.addWidget(QLabel(a))
            lay.addWidget(e)
            self.fields.append(e)
        lay.addStretch()

    def value(self):
        m = self.mode.currentData()
        return " ".join(fmt.coord(m, f.text()) for f in self.fields)


class TimeEditor(Editor):
    UNITS = [("seconds", "s"), ("ticks", "t"), ("in-game days", "d")]

    def __init__(self, lo=0):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.spin = QDoubleSpinBox()
        self.spin.setRange(max(lo, 0), 1e7)
        self.spin.setDecimals(2)
        self.spin.setValue(max(lo, 1))
        self.unit = QComboBox()
        for label, u in self.UNITS:
            self.unit.addItem(label, u)
        self.spin.valueChanged.connect(self.changed)
        self.unit.currentIndexChanged.connect(self.changed)
        lay.addWidget(self.spin)
        lay.addWidget(self.unit)
        lay.addStretch()

    def value(self):
        return f"{self.spin.value():g}{self.unit.currentData()}"


class RangeEditor(Editor):
    """A number range: 5, 1..10, ..3, 2.."""

    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lo, self.hi = QLineEdit(), QLineEdit()
        for w, t in ((self.lo, "from"), (self.hi, "to")):
            w.setPlaceholderText(t)
            w.setValidator(QDoubleValidator())
            w.setMaximumWidth(90)
            w.textChanged.connect(self.changed)
        lay.addWidget(self.lo)
        lay.addWidget(QLabel(".."))
        lay.addWidget(self.hi)
        lay.addStretch()

    def value(self):
        a, b = self.lo.text().strip(), self.hi.text().strip()
        if a and a == b:
            return a
        if not a and not b:
            return ""
        return f"{a}..{b}"


class HexColorEditor(Editor):
    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit("FFFFFF")
        self.edit.setMaxLength(6)
        self.edit.setMaximumWidth(90)
        b = QPushButton("Pick colour…")
        b.clicked.connect(self.pick)
        self.edit.textChanged.connect(self.changed)
        lay.addWidget(self.edit)
        lay.addWidget(b)
        lay.addStretch()

    def pick(self):
        c = QColorDialog.getColor(QColor("#" + self.edit.text()), self)
        if c.isValid():
            self.edit.setText(c.name()[1:].upper())

    def value(self):
        return self.edit.text().strip()


class SelectorEditor(Editor):
    """Who a command is for: a player's name, or a selector with filters."""
    big = True
    BASES = [("Nearest player  @p", "@p"), ("All players  @a", "@a"), ("Random player  @r", "@r"),
             ("Yourself  @s", "@s"), ("All entities  @e", "@e"), ("Nearest entity  @n", "@n"),
             ("A player by name", "")]

    def __init__(self, d, players_only=False, single=False, scores=False):
        super().__init__()
        self.d, self.players_only, self.single = d, players_only, single
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.base = QComboBox()
        for label, b in self.BASES:
            if b in ("@e", "@n") and players_only:
                continue
            if b == "@n" and not d.has_feature("selector_n"):
                continue
            self.base.addItem(label, b)
        if scores:
            self.base.addItem("Everyone with a score  *", "*")
        self.name = QLineEdit()
        self.name.setPlaceholderText("player name")
        self.more = QToolButton()
        self.more.setText("Filters ▾")
        self.more.setCheckable(True)
        top.addWidget(self.base)
        top.addWidget(self.name)
        top.addWidget(self.more)
        top.addStretch()
        lay.addLayout(top)

        self.box = QFrame()
        g = QGridLayout(self.box)
        g.setContentsMargins(12, 0, 0, 0)
        self.f = {}
        row = 0

        def add(key, label, w, col):
            nonlocal row
            g.addWidget(QLabel(label), row, col * 2)
            g.addWidget(w, row, col * 2 + 1)
            self.f[key] = w
            if col == 1:
                row += 1

        etype = SearchCombo([""] + d.ids.get("entity_type", []), "", "any")
        add("type", "Entity type", etype, 0)
        add("name", "Named", QLineEdit(), 1)
        add("tag", "Has tag", QLineEdit(), 0)
        add("team", "On team", QLineEdit(), 1)
        lim = QSpinBox()
        lim.setRange(0, 100000)
        lim.setSpecialValueText("no limit")
        add("limit", "At most", lim, 0)
        sort = QComboBox()
        sort.addItems(["", "nearest", "furthest", "random", "arbitrary"])
        add("sort", "Sorted by", sort, 1)
        self.dist = RangeEditor()
        add("distance", "Distance (blocks)", self.dist, 0)
        self.level = RangeEditor()
        add("level", "XP level", self.level, 1)
        gm = QComboBox()
        gm.addItems([""] + data.GAMEMODES + ["!" + m for m in data.GAMEMODES])
        add("gamemode", "Game mode", gm, 0)
        add("scores", "Scores {obj=1..}", QLineEdit(), 1)
        add("nbt", "NBT {..}", QLineEdit(), 0)
        add("predicate", "Predicate", QLineEdit(), 1)
        for w in self.f.values():
            sig = getattr(w, "textChanged", None) or getattr(w, "changed", None)
            if isinstance(w, (QComboBox,)):
                w.currentTextChanged.connect(self.changed)
            elif isinstance(w, QSpinBox):
                w.valueChanged.connect(self.changed)
            elif sig is not None:
                sig.connect(self.changed)
        self.box.setVisible(False)
        lay.addWidget(self.box)

        self.more.toggled.connect(self.box.setVisible)
        self.base.currentIndexChanged.connect(self._base_changed)
        self.name.textChanged.connect(self.changed)
        self._base_changed()

    def _base_changed(self):
        b = self.base.currentData()
        self.name.setVisible(b == "")
        self.more.setVisible(b not in ("", "*"))
        if b in ("", "*"):
            self.box.setVisible(False)
        self.changed.emit()

    def _text(self, w):
        if isinstance(w, QComboBox):
            return w.currentText().strip()
        if isinstance(w, QSpinBox):
            return str(w.value()) if w.value() else ""
        if isinstance(w, Editor):
            return w.value()
        return w.text().strip()

    def value(self):
        b = self.base.currentData()
        if b == "":
            return self.name.text().strip()
        if b == "*":
            return "*"
        args = []
        for key in ("type", "name", "tag", "team", "limit", "sort", "distance", "level",
                    "gamemode", "scores", "nbt", "predicate"):
            v = self._text(self.f[key])
            if not v:
                continue
            if key == "name" and not v.replace("_", "").isalnum():
                v = fmt.snbt_str(v)
            if key == "scores" and not v.startswith("{"):
                v = "{" + v + "}"
            if key == "nbt" and not v.startswith("{"):
                v = "{" + v + "}"
            args.append((key, v))
        if self.single and b in ("@a", "@e") and not any(k == "limit" for k, _ in args):
            args.append(("limit", "1"))
        if self.players_only and b == "@e":
            args.insert(0, ("type", "player"))
        return fmt.selector(b, args)


class TextPartRow(QWidget):
    changed = pyqtSignal()
    removed = pyqtSignal(object)

    def __init__(self, d, removable=True, text=""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.text = QLineEdit(text)
        self.text.setPlaceholderText("text")
        self.color = QComboBox()
        self.color.setEditable(d.has_feature("hex_colors"))
        self.color.addItems(["", *data.COLORS])
        if d.has_feature("hex_colors"):
            self.color.lineEdit().setPlaceholderText("colour or #hex")
        self.checks = {}
        lay.addWidget(self.text, 1)
        lay.addWidget(self.color)
        for key, label, tip in (("bold", "B", "Bold"), ("italic", "I", "Italic"),
                                ("underlined", "U", "Underlined"),
                                ("strikethrough", "S", "Strikethrough"),
                                ("obfuscated", "?", "Scrambled")):
            c = QCheckBox(label)
            c.setToolTip(tip)
            c.toggled.connect(self.changed)
            self.checks[key] = c
            lay.addWidget(c)
        if removable:
            x = QToolButton()
            x.setText("✕")
            x.setToolTip("Remove this part")
            x.clicked.connect(lambda: self.removed.emit(self))
            lay.addWidget(x)
        self.text.textChanged.connect(self.changed)
        self.color.currentTextChanged.connect(self.changed)

    def part(self, default_italic=None):
        c = {k: w.isChecked() for k, w in self.checks.items()}
        italic = True if c["italic"] else default_italic
        return fmt.text_part(self.text.text(), self.color.currentText().strip(), c["bold"], italic,
                             c["underlined"], c["strikethrough"], c["obfuscated"])


class TextParts(QWidget):
    """Coloured, styled text made of one or more parts."""
    changed = pyqtSignal()

    def __init__(self, d, text=""):
        super().__init__()
        self.d = d
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.rows = []
        self.add_btn = QPushButton("+ Add a differently styled part")
        self.add_btn.setFlat(True)
        self.add_btn.clicked.connect(lambda: self.add())
        self.lay.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.add(text, removable=False)

    def add(self, text="", removable=True):
        r = TextPartRow(self.d, removable, text)
        r.changed.connect(self.changed)
        r.removed.connect(self.remove)
        self.rows.append(r)
        self.lay.insertWidget(self.lay.count() - 1, r)
        self.changed.emit()

    def remove(self, r):
        self.rows.remove(r)
        r.deleteLater()
        self.changed.emit()

    def parts(self, default_italic=None):
        return [r.part(default_italic) for r in self.rows if r.text.text()]


class TextEditor(Editor):
    """A text component (tellraw, title, bossbar names...)."""
    big = True

    def __init__(self, d):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.parts = TextParts(d, "Hello!")
        self.parts.changed.connect(self.changed)
        lay.addWidget(self.parts)

    def value(self):
        return fmt.text_json(self.parts.parts())


class ItemEditor(Editor):
    """An item, with optional name, lore, enchantments and more."""
    big = True

    def __init__(self, d, predicate=False):
        super().__init__()
        self.d = d
        self.predicate = predicate
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        items = d.ids.get("item", [])
        self.item = SearchCombo(items, "diamond_sword" if "diamond_sword" in items else (items[0] if items else ""),
                                "item (type to search)" + (", or #tag" if predicate else ""))
        self.item.currentTextChanged.connect(self._item_changed)
        top.addWidget(self.item, 1)
        self.more = QToolButton()
        self.more.setText("Customise ▾")
        self.more.setCheckable(True)
        top.addWidget(self.more)
        lay.addLayout(top)
        if predicate:
            self.more.setVisible(False)
            return

        self.box = QGroupBox()
        g = QGridLayout(self.box)
        r = 0
        g.addWidget(QLabel("Name"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.name = TextParts(d)
        self.name.changed.connect(self.changed)
        g.addWidget(self.name, r, 1, 1, 3)
        r += 1
        g.addWidget(QLabel("Lore lines"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.lore_box = QVBoxLayout()
        self.lore = []
        lw = QWidget()
        lw.setLayout(self.lore_box)
        self.lore_box.setContentsMargins(0, 0, 0, 0)
        add_lore = QPushButton("+ Add a lore line")
        add_lore.setFlat(True)
        add_lore.clicked.connect(self.add_lore)
        self.lore_box.addWidget(add_lore, 0, Qt.AlignmentFlag.AlignLeft)
        g.addWidget(lw, r, 1, 1, 3)
        r += 1
        g.addWidget(QLabel("Enchantments"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.ench_box = QVBoxLayout()
        self.ench = []
        ew = QWidget()
        ew.setLayout(self.ench_box)
        self.ench_box.setContentsMargins(0, 0, 0, 0)
        add_e = QPushButton("+ Add an enchantment")
        add_e.setFlat(True)
        add_e.clicked.connect(self.add_ench)
        self.ench_box.addWidget(add_e, 0, Qt.AlignmentFlag.AlignLeft)
        g.addWidget(ew, r, 1, 1, 3)
        r += 1
        self.unbreakable = QCheckBox("Unbreakable")
        self.unbreakable.toggled.connect(self.changed)
        g.addWidget(self.unbreakable, r, 1)
        self.glint = QComboBox()
        self.glint.addItems(["Normal shine", "Always shiny", "Never shiny"])
        self.glint.currentIndexChanged.connect(self.changed)
        if d.has_feature("components"):
            g.addWidget(self.glint, r, 2)
        r += 1
        g.addWidget(QLabel("Damage taken"), r, 0)
        self.damage = QSpinBox()
        self.damage.setRange(0, 100000)
        self.damage.valueChanged.connect(self.changed)
        g.addWidget(self.damage, r, 1)
        g.addWidget(QLabel("Custom model data"), r, 2)
        self.cmd = QSpinBox()
        self.cmd.setRange(0, INT_MAX)
        self.cmd.setSpecialValueText("none")
        self.cmd.valueChanged.connect(self.changed)
        g.addWidget(self.cmd, r, 3)
        r += 1
        g.addWidget(QLabel("Leather dye"), r, 0)
        self.color = None
        dye = QHBoxLayout()
        self.dye_btn = QPushButton("Pick colour…")
        self.dye_btn.clicked.connect(self.pick_dye)
        self.dye_clear = QPushButton("No dye")
        self.dye_clear.clicked.connect(lambda: self.set_dye(None))
        dye.addWidget(self.dye_btn)
        dye.addWidget(self.dye_clear)
        g.addLayout(dye, r, 1)
        self.max_stack = QSpinBox()
        self.max_stack.setRange(0, 99)
        self.max_stack.setSpecialValueText("normal")
        self.max_stack.valueChanged.connect(self.changed)
        if d.has_feature("components"):
            g.addWidget(QLabel("Stacks up to"), r, 2)
            g.addWidget(self.max_stack, r, 3)
        r += 1
        self.potion_label = QLabel("Potion")
        self.potion = SearchCombo([""] + d.ids.get("potion", []), "", "potion type")
        self.potion.currentTextChanged.connect(self.changed)
        g.addWidget(self.potion_label, r, 0)
        g.addWidget(self.potion, r, 1, 1, 3)
        r += 1
        g.addWidget(QLabel("Extra (advanced)"), r, 0)
        self.extra = QLineEdit()
        self.extra.setPlaceholderText(
            "more components, e.g. rarity=epic" if d.has_feature("components") else "more NBT, e.g. HideFlags:1")
        self.extra.textChanged.connect(self.changed)
        g.addWidget(self.extra, r, 1, 1, 3)
        self.box.setVisible(False)
        lay.addWidget(self.box)
        self.more.toggled.connect(self.box.setVisible)
        self._item_changed()

    def _item_changed(self):
        if not self.predicate:
            potion = any(k in self.item.value() for k in ("potion", "tipped_arrow"))
            self.potion.setVisible(potion)
            self.potion_label.setVisible(potion)
        self.changed.emit()

    def add_lore(self):
        row = TextPartRow(self.d)
        row.changed.connect(self.changed)
        row.removed.connect(lambda w: (self.lore.remove(w), w.deleteLater(), self.changed.emit()))
        self.lore.append(row)
        self.lore_box.insertWidget(self.lore_box.count() - 1, row)

    def add_ench(self):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        e = SearchCombo(self.d.ids.get("enchantment", []), "sharpness", "enchantment")
        lv = QSpinBox()
        lv.setRange(1, 255)
        lv.setPrefix("level ")
        x = QToolButton()
        x.setText("✕")
        h.addWidget(e, 1)
        h.addWidget(lv)
        h.addWidget(x)
        row.e, row.lv = e, lv
        e.currentTextChanged.connect(self.changed)
        lv.valueChanged.connect(self.changed)
        x.clicked.connect(lambda: (self.ench.remove(row), row.deleteLater(), self.changed.emit()))
        self.ench.append(row)
        self.ench_box.insertWidget(self.ench_box.count() - 1, row)
        self.changed.emit()

    def pick_dye(self):
        c = QColorDialog.getColor(QColor(self.color or 0xA06540), self)
        if c.isValid():
            self.set_dye(c.rgb() & 0xFFFFFF)

    def set_dye(self, rgb):
        self.color = rgb
        self.dye_btn.setText("Pick colour…" if rgb is None else f"#{rgb:06X}")
        self.changed.emit()

    def build_item(self):
        it = fmt.Item(self.item.value())
        if self.predicate:
            return it
        it.name = self.name.parts()
        it.lore = [[r.part()] for r in self.lore if r.text.text()]
        it.enchantments = {r.e.value(): r.lv.value() for r in self.ench if r.e.value()}
        it.unbreakable = self.unbreakable.isChecked()
        it.damage = self.damage.value()
        it.glint = {0: None, 1: True, 2: False}[self.glint.currentIndex()] if self.d.has_feature("components") else None
        it.custom_model_data = self.cmd.value() or None
        it.color = self.color
        it.potion = self.potion.value() if self.potion.isVisible() else ""
        it.max_stack = self.max_stack.value() or None if self.d.has_feature("components") else None
        it.extra = self.extra.text()
        return it

    def value(self):
        if not self.item.value():
            return ""
        if self.predicate:
            return self.item.value()
        return fmt.item_stack(self.build_item(), self.d.v)


class BlockEditor(Editor):
    """A block, with its states (facing, half, waterlogged...) and optional NBT."""
    big = True

    def __init__(self, d, predicate=False):
        super().__init__()
        self.d = d
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        blocks = sorted(d.blocks)
        self.block = SearchCombo(blocks, "stone" if "stone" in d.blocks else "",
                                 "block (type to search)" + (", or #tag" if predicate else ""))
        top.addWidget(self.block, 1)
        lay.addLayout(top)
        self.states = QWidget()
        self.sl = QHBoxLayout(self.states)
        self.sl.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.states)
        self.nbt = QLineEdit()
        self.nbt.setPlaceholderText("block NBT (advanced, optional), e.g. {Items:[...]}")
        self.nbt.textChanged.connect(self.changed)
        lay.addWidget(self.nbt)
        self.combos = {}
        self.block.currentTextChanged.connect(self._block_changed)
        self._block_changed()

    def _block_changed(self):
        while self.sl.count():
            w = self.sl.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.combos = {}
        props = self.d.blocks.get(self.block.value().replace("minecraft:", ""), {})
        for k, vals in props.items():
            self.sl.addWidget(QLabel(k))
            c = QComboBox()
            c.addItems(["(default)"] + vals)
            c.currentTextChanged.connect(self.changed)
            self.sl.addWidget(c)
            self.combos[k] = c
        self.sl.addStretch()
        self.changed.emit()

    def value(self):
        b = self.block.value()
        if not b:
            return ""
        st = [f"{k}={c.currentText()}" for k, c in self.combos.items() if c.currentIndex() > 0]
        out = b + (f"[{','.join(st)}]" if st else "")
        n = self.nbt.text().strip()
        if n:
            out += n if n.startswith("{") else "{" + n + "}"
        return out


class EntityEditor(Editor):
    """The NBT of /summon: name, behaviour, effects, gear and more."""
    big = True
    SLOTS = [("mainhand", "Main hand"), ("offhand", "Off hand"), ("head", "Head"),
             ("chest", "Chest"), ("legs", "Legs"), ("feet", "Feet")]
    FLAGS = [("NoAI", "No AI (stands still)"), ("Silent", "Silent"), ("Invulnerable", "Can't be hurt"),
             ("Glowing", "Glowing outline"), ("NoGravity", "No gravity"),
             ("PersistenceRequired", "Never despawns")]

    def __init__(self, d, entity_of):
        super().__init__()
        self.d, self.entity_of = d, entity_of
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        g = QGridLayout()
        lay.addLayout(g)
        r = 0
        g.addWidget(QLabel("Name"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.name = TextParts(d)
        self.name.changed.connect(self.changed)
        g.addWidget(self.name, r, 1, 1, 3)
        r += 1
        self.name_visible = QCheckBox("Always show the name")
        self.name_visible.toggled.connect(self.changed)
        g.addWidget(self.name_visible, r, 1)
        self.baby = QCheckBox("Baby")
        self.baby.toggled.connect(self.changed)
        g.addWidget(self.baby, r, 2)
        r += 1
        self.flags = {}
        for i, (k, label) in enumerate(self.FLAGS):
            c = QCheckBox(label)
            c.toggled.connect(self.changed)
            self.flags[k] = c
            g.addWidget(c, r + i // 3, 1 + i % 3)
        r += 2
        g.addWidget(QLabel("Health"), r, 0)
        self.health = QDoubleSpinBox()
        self.health.setRange(0, 1024)
        self.health.setSpecialValueText("normal")
        self.health.valueChanged.connect(self.changed)
        g.addWidget(self.health, r, 1)
        g.addWidget(QLabel("On fire (ticks)"), r, 2)
        self.fire = QSpinBox()
        self.fire.setRange(0, 32767)
        self.fire.valueChanged.connect(self.changed)
        g.addWidget(self.fire, r, 3)
        r += 1
        g.addWidget(QLabel("Tags"), r, 0)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("comma separated, e.g. boss, arena")
        self.tags.textChanged.connect(self.changed)
        g.addWidget(self.tags, r, 1, 1, 3)
        r += 1
        g.addWidget(QLabel("Riding on it"), r, 0)
        self.passenger = SearchCombo([""] + d.summonable(), "", "entity riding on top")
        self.passenger.currentTextChanged.connect(self.changed)
        g.addWidget(self.passenger, r, 1, 1, 3)
        r += 1

        gear = QGroupBox("Gear")
        gg = QGridLayout(gear)
        items = [""] + d.ids.get("item", [])
        self.gear = {}
        for i, (slot, label) in enumerate(self.SLOTS):
            c = SearchCombo(items, "", "nothing")
            c.currentTextChanged.connect(self.changed)
            gg.addWidget(QLabel(label), i // 2, (i % 2) * 2)
            gg.addWidget(c, i // 2, (i % 2) * 2 + 1)
            self.gear[slot] = c
        lay.addWidget(gear)

        eff = QGroupBox("Effects")
        self.eff_box = QVBoxLayout(eff)
        self.effects = []
        b = QPushButton("+ Add an effect")
        b.setFlat(True)
        b.clicked.connect(self.add_effect)
        self.eff_box.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(eff)

        att = QGroupBox("Attributes")
        self.att_box = QVBoxLayout(att)
        self.attrs = []
        b = QPushButton("+ Add an attribute")
        b.setFlat(True)
        b.clicked.connect(self.add_attr)
        self.att_box.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(att)

        h = QHBoxLayout()
        h.addWidget(QLabel("Extra NBT (advanced)"))
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("e.g. Size:5")
        self.extra.textChanged.connect(self.changed)
        h.addWidget(self.extra)
        lay.addLayout(h)

    def _row(self, box, lst, widgets):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        for w in widgets:
            h.addWidget(w)
            for sig in ("currentTextChanged", "valueChanged", "toggled"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(self.changed)
                    break
        x = QToolButton()
        x.setText("✕")
        x.clicked.connect(lambda: (lst.remove(row), row.deleteLater(), self.changed.emit()))
        h.addWidget(x)
        row.w = widgets
        lst.append(row)
        box.insertWidget(box.count() - 1, row)
        self.changed.emit()

    def add_effect(self):
        e = SearchCombo(self.d.ids.get("mob_effect", []), "speed", "effect")
        amp = QSpinBox()
        amp.setRange(1, 256)
        amp.setPrefix("level ")
        secs = QSpinBox()
        secs.setRange(-1, 1000000)
        secs.setValue(30)
        secs.setSuffix(" s")
        secs.setSpecialValueText("forever")
        hide = QCheckBox("Hide particles")
        self._row(self.eff_box, self.effects, [e, amp, secs, hide])

    def add_attr(self):
        ids = self.d.id_list("attribute")
        default = next((a for a in ids if a.endswith("max_health") or a.endswith("maxHealth")), ids[0] if ids else "")
        a = SearchCombo(ids, default, "attribute")
        v = QDoubleSpinBox()
        v.setRange(-1e6, 1e6)
        v.setDecimals(3)
        v.setValue(40)
        self._row(self.att_box, self.attrs, [a, v])

    def value(self):
        e = fmt.Entity(self.entity_of())
        e.name = self.name.parts()
        e.name_visible = self.name_visible.isChecked()
        e.baby = self.baby.isChecked()
        e.flags = {k for k, c in self.flags.items() if c.isChecked()}
        e.health = self.health.value() or None
        e.fire = self.fire.value()
        e.tags = [t.strip() for t in self.tags.text().split(",") if t.strip()]
        e.passenger = self.passenger.value()
        e.equipment = {s: c.value() for s, c in self.gear.items() if c.value()}
        e.effects = [(r.w[0].value(), r.w[1].value() - 1, r.w[2].value(), r.w[3].isChecked())
                     for r in self.effects if r.w[0].value()]
        e.attributes = {r.w[0].value(): r.w[1].value() for r in self.attrs if r.w[0].value()}
        e.extra = self.extra.text()
        return fmt.entity_nbt(e, self.d.v) or "{}"


def make_editor(d, node, name, context):
    """The editor for one argument of the command tree.
    context: dict with 'command' (first word) and 'previous' (name -> editor)."""
    p = node.get("p", "")
    o = node.get("o", {})
    cmd = context.get("command")

    if p == "minecraft:entity":
        players, single = data.entity_kind(node)
        return SelectorEditor(d, players, single)
    if p == "minecraft:score_holder":
        return SelectorEditor(d, False, not o.get("multiple", o.get("amount") == "multiple"), scores=True)
    if p == "minecraft:game_profile":
        return SelectorEditor(d, True, False)
    if p == "minecraft:nbt_compound_tag" and cmd == "summon":
        prev = context["previous"].get("entity")
        return EntityEditor(d, lambda: prev.value() if prev else "pig")
    if p == "minecraft:item_stack":
        return ItemEditor(d)
    if p == "minecraft:item_predicate":
        return ItemEditor(d, predicate=True)
    if p in ("minecraft:block_state", "minecraft:block_predicate"):
        return BlockEditor(d, predicate=p.endswith("predicate"))
    if p == "minecraft:component":
        return TextEditor(d)
    if p in ("minecraft:vec3", "minecraft:block_pos"):
        return CoordEditor()
    if p in ("minecraft:vec2", "minecraft:column_pos"):
        return CoordEditor(("X", "Z"))
    if p == "minecraft:rotation":
        return CoordEditor(("Yaw", "Pitch"), allow_local=False)
    if p in ("brigadier:integer", "minecraft:integer", "brigadier:long"):
        default = None
        if name in ("count", "amount", "level", "maxCount") and o.get("min", 0) <= 1:
            default = 1
        if name == "seconds":
            default = 30
        return NumberEditor(False, o.get("min"), o.get("max"), default)
    if p in ("brigadier:float", "brigadier:double", "minecraft:float", "minecraft:double",
             "minecraft:angle"):
        return NumberEditor(True, o.get("min"), o.get("max"))
    if p in ("brigadier:bool", "minecraft:bool"):
        return ChoiceEditor(["true", "false"])
    if p == "minecraft:time":
        return TimeEditor(o.get("min", 0))
    if p in ("minecraft:int_range", "minecraft:float_range"):
        return RangeEditor()
    if p == "minecraft:hex_color":
        return HexColorEditor()
    if p in ("minecraft:color", "minecraft:team_color"):
        return ChoiceEditor(data.COLORS + ["reset"])
    if p == "minecraft:gamemode":
        return ChoiceEditor(data.GAMEMODES)
    if p == "minecraft:entity_anchor":
        return ChoiceEditor(["eyes", "feet"])
    if p == "minecraft:heightmap":
        return ChoiceEditor(data.HEIGHTMAPS)
    if p == "minecraft:swizzle":
        return ChoiceEditor(["xyz", "xy", "xz", "yz", "x", "y", "z"])
    if p == "minecraft:operation":
        return ChoiceEditor(data.OPERATIONS)
    if p == "minecraft:scoreboard_slot":
        return ChoiceEditor(data.SCOREBOARD_SLOTS, editable=True)
    if p == "minecraft:template_mirror":
        return ChoiceEditor(["none", "front_back", "left_right"])
    if p == "minecraft:template_rotation":
        return ChoiceEditor(["none", "clockwise_90", "counterclockwise_90", "180"])
    if p == "minecraft:swing_animation":
        return ChoiceEditor(["mainhand", "offhand"])
    if p == "minecraft:objective_criteria":
        return ChoiceEditor(data.CRITERIA, editable=True)
    if p in ("minecraft:item_slot", "minecraft:item_slots"):
        return ChoiceEditor(data.SLOTS + ["armor.*", "hotbar.*", "inventory.*", "container.*"]
                            if p.endswith("slots") else data.SLOTS, editable=True)
    if p == "minecraft:style":
        return LineEditor('e.g. {color:"red",bold:true}')
    if p == "minecraft:uuid":
        return LineEditor("uuid, e.g. 0-0-0-0-1")
    reg = d.registry_of(node)
    if reg:
        ids = d.summonable() if reg == "entity_type" and cmd == "summon" else d.id_list(reg)
        default = {"entity_type": "pig", "mob_effect": "speed", "enchantment": "sharpness",
                   "particle_type": "flame", "dimension": "overworld"}.get(reg)
        if default not in ids:
            default = ids[0] if ids else ""
        tags = p in ("minecraft:resource_or_tag", "minecraft:resource_or_tag_key")
        return IdEditor(ids, default, tags)
    if node.get("sv"):
        return ChoiceEditor(node["sv"], editable=True)
    if p == "brigadier:string":
        t = o.get("type", "word")
        return LineEditor("text" if t != "word" else "one word", quote=(t == "phrase"))
    if p in ("minecraft:quoted_string",):
        return LineEditor("text", quote=True)
    if p in ("minecraft:message", "minecraft:greedy_string"):
        return LineEditor("message")
    if p == "minecraft:objective":
        return LineEditor("scoreboard objective name")
    if p == "minecraft:team":
        return LineEditor("team name")
    if p == "minecraft:function":
        return LineEditor("namespace:function or #tag")
    if p == "minecraft:nbt_path":
        return LineEditor("NBT path, e.g. Inventory[0].id")
    if p in ("minecraft:nbt_compound_tag",):
        return LineEditor("NBT, e.g. {Glowing:1b}")
    if p == "minecraft:nbt_tag":
        return LineEditor('NBT value, e.g. 5 or "text"')
    return LineEditor(name)
