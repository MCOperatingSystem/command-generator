# SPDX-License-Identifier: GPL-3.0-or-later
"""The 3D model editor in a real (offscreen) window, with a tiny made-up Minecraft jar
instead of Mojang's."""
import base64
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)

try:
    from PyQt6.QtCore import QBuffer, QPointF
    from PyQt6.QtGui import QColor, QImage
    from PyQt6.QtWidgets import QApplication
    import mcgen_assets as looks
    import mcgen_editor3d as editor
    from test_form import load_app
except ImportError:     # PyQt6, its OpenGL part or system libraries missing
    QApplication = None
import mcgen_data as data  # noqa: E402
import mcgen_model as model  # noqa: E402


def png(color, w=16, h=16):
    im = QImage(w, h, QImage.Format.Format_ARGB32)
    im.fill(QColor(color))
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    im.save(b, "PNG")
    return bytes(b.data())


def make_jar(path):
    cube = {"from": [0, 0, 0], "to": [16, 16, 16], "faces": {s: {"texture": "#all"} for s in looks.FACES}}
    files = {
        "blockstates/stone": {"variants": {"": {"model": "minecraft:block/stone"}}},
        "blockstates/oak_stairs": {"variants": {
            "facing=north": {"model": "block/half"}, "facing=east": {"model": "block/half", "y": 90, "uvlock": True}}},
        "models/block/cube_all": {"elements": [cube]},
        "models/block/stone": {"parent": "block/cube_all", "textures": {"all": "block/stone"}},
        "models/block/half": {"textures": {"all": "block/stone"}, "elements": [{**cube, "to": [16, 16, 8]}]},
        "items/stick": {"model": {"type": "minecraft:model", "model": "minecraft:item/stick"}},
        "items/stone": {"model": {"type": "minecraft:model", "model": "minecraft:block/stone"}},
        "models/item/stick": {"parent": "builtin/generated", "textures": {"layer0": "item/stick"}},
        "font/default": {"providers": [{"type": "space", "advances": {" ": 4}},
                                       {"type": "bitmap", "file": "minecraft:font/a.png", "ascent": 7, "chars": ["ab"]}]},
    }
    with zipfile.ZipFile(path, "w") as z:
        for name, d in files.items():
            z.writestr(f"assets/minecraft/{name}.json", json.dumps(d))
        for name, size in (("block/stone", (16, 16)), ("item/stick", (16, 16)), ("font/a", (16, 8))):
            z.writestr(f"assets/minecraft/textures/{name}.png", png("#808080", *size))


@unittest.skipIf(QApplication is None, "PyQt6 with OpenGL is not available")
class Editor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.folder = tempfile.TemporaryDirectory()
        cls.jar = os.path.join(cls.folder.name, "mc.jar")
        make_jar(cls.jar)
        cls.patches = [
            mock.patch.object(looks, "find_jar", lambda _v: cls.jar),
            mock.patch.object(editor, "user_file", lambda: os.path.join(cls.folder.name, "current.mcmodel"))]
        for p in cls.patches:
            p.start()
        cls.mod = load_app()
        cls.win = cls.mod.Window()
        cls.win.version.setCurrentText("26.4")
        cls.win.select(cls.mod.MODEL)
        cls.ed = cls.win.model

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        for p in cls.patches:
            p.stop()
        cls.folder.cleanup()

    def setUp(self):
        self.ed.animate.setChecked(False)
        self.ed.replace(model.Project(), "")

    def add(self, kind, what="", pos=(0, 0, 0)):
        n = model.new_piece(kind, what)
        n.pos = list(pos)
        self.ed.select([])
        self.ed.insert([n])
        return n

    def test_command_is_shown(self):
        self.add("block", "stone")
        self.ed.send_output()
        self.assertIn('block_state:{id:"minecraft:stone"}', self.win.output.toPlainText())
        self.win.block.setChecked(True)
        self.assertTrue(self.win.output.toPlainText().startswith("summon minecraft:block_display ~-0.5 ~0.5 ~-0.5"))
        self.win.block.setChecked(False)
        self.win.select("give")
        self.assertTrue(self.win.output.toPlainText().startswith("/give"))
        self.win.select(self.mod.MODEL)
        self.assertIn("minecraft:stone", self.win.output.toPlainText())

    def test_old_version(self):
        self.win.version.setCurrentText("1.18.2")
        self.assertIn("1.19.4", self.ed.gate_text.text())
        self.assertEqual(self.win.output.toPlainText(), "")
        self.win.version.setCurrentText("26.4")
        self.assertEqual(self.ed.stack.currentIndex(), 1)

    def test_undo(self):
        self.add("block", "stone")
        self.add("item", "stick")
        self.ed.undo()
        self.assertEqual([n.name for n in self.ed.project.root.children], ["stone"])
        self.ed.undo()
        self.assertEqual(self.ed.project.root.children, [])
        self.ed.redo()
        self.ed.redo()
        self.assertEqual([n.name for n in self.ed.project.root.children], ["stone", "stick"])

    def test_group_duplicate_delete(self):
        a, b = self.add("block", "stone"), self.add("block", "stone", (3, 0, 0))
        self.ed.select([a, b])
        self.ed.group()
        g, = self.ed.project.root.children
        self.assertEqual(g.pivot, [2, .5, .5])
        self.ed.duplicate()
        self.assertEqual(len(self.ed.project.root.pieces()), 4)
        self.ed.ungroup()
        self.assertEqual(len(self.ed.project.root.children), 3)
        self.ed.delete()
        self.assertEqual(self.ed.project.root.children, [g])

    def test_dragging_a_handle(self):
        n = self.add("block", "stone")
        v = self.ed.view
        v.resize(600, 400)
        middle, axes = v.gizmo
        tip = v.screen(tuple(m + a * v.handle_size() * .8 for m, a in zip(middle, axes[0])))
        self.assertEqual(v.handle_at(tip), 0)
        v.start_handle(0, tip)
        there = v.screen((middle[0] + 1, *middle[1:])) - v.screen(middle)
        v.move_handle(tip + there, False)
        self.assertAlmostEqual(n.pos[0] * 16, round(n.pos[0] * 16))     # in whole pixels
        self.assertGreater(n.pos[0], .5)
        self.assertEqual(n.pos[1:], [0, 0])
        self.ed.escape()
        self.assertEqual(n.pos, [0, 0, 0])

    def test_picking(self):
        near, far = self.add("block", "stone", (0, 0, 2)), self.add("block", "stone")
        v = self.ed.view
        v.resize(600, 400)
        v.target, v.yaw, v.pitch, v.distance = (.5, .5, .5), 0, 0, 8
        self.assertIs(v.piece_at(QPointF(300, 200)), near)
        v.yaw = 180
        self.assertIs(v.piece_at(QPointF(300, 200)), far)
        self.assertIsNone(v.piece_at(QPointF(5, 5)))

    def test_animation_makes_poses(self):
        n = self.add("block", "stone")
        self.ed.animate.setChecked(True)
        self.ed.seek(20)
        self.ed.numbers["rot"].spins[1].setValue(360)
        self.assertEqual(sorted(n.keys), [0, 20])
        self.assertEqual(n.pose(10)[1], [0, 180, 0])
        self.assertEqual(n.rot, [0, 0, 0])
        self.ed.set_length(.5)      # poses are never cut off
        self.assertEqual(self.ed.project.length, 20)
        self.ed.seek(20)
        self.ed.remove_pose()
        self.assertEqual(sorted(n.keys), [0])

    def test_model_is_kept(self):
        self.add("block", "stone", (1, 2, 3))
        self.ed.autosave()
        self.ed.project = model.Project()
        self.ed.load_last()
        self.assertEqual(self.ed.project.root.children[0].pos, [1, 2, 3])

    def test_every_kind_has_settings(self):
        for kind, what in (("block", "oak_stairs"), ("item", "stick"), ("text", ""), ("head", "")):
            n = self.add(kind, what)
            self.assertEqual(self.ed.selected, [n])
            self.assertFalse(self.ed.assets.mesh(n).empty)
            self.assertIn("pos", self.ed.numbers)

    def test_picker(self):
        p = editor.Picker(self.ed.assets, "block")
        p.filter("oak st")
        self.assertIn("oak_st", p.value())
        p.filter("no such block")
        self.assertEqual(p.value(), "")
        names = p.shown.sourceModel().names
        self.assertNotIn("water", names)
        p.shown.sourceModel().data(p.shown.sourceModel().index(names.index("stone")),
                                   editor.Qt.ItemDataRole.DecorationRole)

    def test_shapes_face_outwards(self):
        # the game doesn't draw backs, so every side must be the right way round
        for n in (model.new_piece("block", "stone"), model.new_piece("item", "stick"),
                  model.new_piece("block", "oak_stairs", state={"facing": "east"}),
                  model.new_piece("block", "chest"), model.new_piece("block", "red_shulker_box")):
            m = self.ed.assets.mesh(n)
            volume = 0
            for a, b, c in m.triangles:
                volume += sum(a[i] * (b[(i + 1) % 3] * c[(i + 2) % 3] - b[(i + 2) % 3] * c[(i + 1) % 3])
                              for i in range(3)) / 6
            self.assertGreater(volume, 0, n.name)

    def test_uvlock_and_turn(self):
        m = self.ed.assets.mesh(model.new_piece("block", "oak_stairs", state={"facing": "east"}))
        for got, want in zip(m.low + m.high, (.5, 0, 0, 1, 1, 1)):
            self.assertAlmostEqual(got, want)

    def test_skin(self):
        value = base64.b64encode(json.dumps({"textures": {"SKIN": {
            "url": "http://textures.minecraft.net/texture/abc123"}}}).encode()).decode()
        self.assertEqual(looks.skin_url(value), "https://textures.minecraft.net/texture/abc123")
        for bad in ("", "???", base64.b64encode(b"{}").decode(), base64.b64encode(
                b'{"textures":{"SKIN":{"url":"http://example.com/x"}}}').decode()):
            self.assertIsNone(looks.skin_url(bad))
        answers = {"https://api.mojang.com/users/profiles/minecraft/Notch": b'{"id":"77"}',
                   "https://sessionserver.mojang.com/session/minecraft/profile/77":
                       json.dumps({"properties": [{"name": "textures", "value": value}]}).encode(),
                   "https://textures.minecraft.net/texture/abc123": png("#ff0000", 64, 64)}
        n = self.add("block", "stone")
        head = model.new_piece("head", "Notch")
        with mock.patch.object(looks.urllib.request, "urlopen", lambda url, timeout=0: io.BytesIO(answers[url])), \
                mock.patch.object(looks.SkinFetch, "start", looks.SkinFetch.run), \
                mock.patch.object(looks.SkinFetch, "wait", lambda *_: True):
            self.ed.insert([head])
        self.assertEqual(head.props["texture"], value)
        self.assertIn(("Notch", value), self.ed.assets.skins)
        self.assertFalse(self.ed.skin_jobs)
        self.assertIsNotNone(n)


@unittest.skipIf(QApplication is None, "PyQt6 with OpenGL is not available")
class Versions(unittest.TestCase):
    def test_what_blocks_can_be_shown(self):
        old, new = data.parse_version("1.20.1"), data.parse_version("26.4")
        self.assertTrue(looks.invisible("water", new))
        self.assertTrue(looks.invisible("creeper_head", old))
        self.assertFalse(looks.invisible("creeper_head", new))
        self.assertFalse(looks.invisible("piston_head", new))
        self.assertFalse(looks.invisible("piston_head", old))


if __name__ == "__main__":
    unittest.main()
