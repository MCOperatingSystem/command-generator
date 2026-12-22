# SPDX-License-Identifier: GPL-3.0-or-later
"""3D models: the maths, the commands for each version, reading them back, data packs."""
import json
import os
import sys
import unittest
import zipfile
from io import BytesIO

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import mcgen_data as data  # noqa: E402
import mcgen_model as model  # noqa: E402


def piece(kind, what="", pos=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), **props):
    n = model.new_piece(kind, what)
    n.props.update(props)
    n.pos, n.rot, n.scale = list(pos), list(rot), list(scale)
    return n


def project(*pieces, name="My model"):
    p = model.Project(name)
    for n in pieces:
        p.root.add(n)
    return p


class Maths(unittest.TestCase):
    def same(self, a, b, places=6):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places)

    def test_turns_come_back(self):
        for rot in ((10, 20, 30), (170, -80, 45), (0, 90, 30), (15, -90, 60), (0, 0, 180), (100, 135, -200)):
            m = model.euler_matrix(rot)
            for near in ((0, 0, 0), rot):
                self.same(model.euler_matrix(model.matrix_euler(m, near)), m)

    def test_turning_counts_past_a_full_turn(self):
        angles = [0.0, 0.0, 0.0]
        for d in range(0, 721, 30):
            angles = model.matrix_euler(model.euler_matrix((0, d, 0)), angles)
        self.same(angles, (0, 720, 0), 4)

    def test_quaternion(self):
        for rot in ((10, 20, 30), (180, 0, 0), (0, 180, 0), (0, 0, 180), (170, 80, -100)):
            m = model.euler_matrix(rot)
            self.same(model.quaternion_matrix(model.quaternion(m)), m)

    def test_inverse(self):
        n = piece("block", "stone", (1, 2, 3), (10, 20, 30), (1, -2, .5))
        self.same(model.mul(n.local(), model.inverse(n.local())), model.IDENTITY)
        self.assertIsNone(model.inverse(model.scaling(1, 0, 1)))

    def test_pivot_moves_nothing(self):
        n = piece("block", "stone", (1, 2, 3), (10, 20, 30), (1, 2, .5))
        n.set_key(10, n.pose())
        before = n.local(), n.local(5)
        n.set_pivot((3, 0, -1))
        self.same(n.local(), before[0])
        self.same(n.local(5), before[1])

    def test_groups_keep_pieces_in_place(self):
        a = piece("block", "stone", (1, 0, 0), (0, 45, 0), (1, 2, 1))
        p = project(a)
        g = p.root.add(piece("group", "g", (5, 1, 0), (20, 30, 40), (2, 1, .5)))
        before = a.world()
        a.move_to(g)        # slanted by the group: needs a base
        self.same(a.world(), before)
        a.move_to(p.root)
        self.same(a.world(), before)

    def test_leaving_an_animated_group(self):
        a = piece("block", "stone", (1, 0, 0))
        p = project()
        g = p.root.add(piece("group", "g"))
        g.add(a)
        g.keys = {0: g.copy_pose(([0, 0, 0], [0, 0, 0], [1, 1, 1])), 40: g.copy_pose(([0, 0, 0], [0, 90, 0], [1, 1, 1]))}
        end = a.world(40)
        a.move_to(p.root)
        self.assertEqual(sorted(a.keys), [0, 40])
        self.same(a.world(40), end)


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.new = data.VersionData("26.4")
        cls.mid = data.VersionData("1.21.4")
        cls.old = data.VersionData("1.20.1")

    def one(self, node, d):
        return model.summon_commands(project(node), d)[0]

    def test_block_states(self):
        n = piece("block", "oak_stairs", state={"facing": "east", "half": "bottom"})
        self.assertIn('block_state:{Name:"minecraft:oak_stairs",Properties:{facing:"east"}}', self.one(n, self.old))
        # 26.3 renamed the keys; "bottom" is the usual half, so it is left out
        self.assertIn('block_state:{id:"minecraft:oak_stairs",properties:{facing:"east"}}', self.one(n, self.new))

    def test_items_and_heads(self):
        self.assertIn('item:{id:"minecraft:stick",Count:1b}', self.one(piece("item", "stick"), self.old))
        self.assertIn('item:{id:"minecraft:stick",count:1}', self.one(piece("item", "stick"), self.mid))
        self.assertIn('tag:{SkullOwner:"Notch"}', self.one(piece("head", "Notch"), self.old))
        self.assertIn('"minecraft:profile":{name:"Notch"}', self.one(piece("head", "Notch"), self.new))
        n = piece("head", "Notch", texture="abc=")
        self.assertIn('properties:[{name:"textures",value:"abc="}]', self.one(n, self.new))
        self.assertIn('Properties:{textures:[{Value:"abc="}]}', self.one(n, self.old))

    def test_text(self):
        n = piece("text", parts=[{"text": 'two\n"lines"', "bold": True}], background=0xFF102030, opacity=128)
        for d in (self.new, self.mid, self.old):
            c = self.one(n, d)
            self.assertNotIn("\n", c)
            self.assertIn(f"background:{0xFF102030 - (1 << 32)}", c)
            self.assertIn("text_opacity:-128b", c)
            back = model.read_commands(c)[0]
            self.assertEqual(back.props["parts"], n.props["parts"])
            self.assertEqual(back.props["background"], 0xFF102030)
            self.assertEqual(back.props["opacity"], 128)

    def test_there_and_back(self):
        g = piece("group", "g", (1, 2, 3), (10, 20, 30), (1, 2, .5))
        g.add(piece("block", "chest", (0, 1, 0), (0, 45, 0), state={"facing": "east"}, brightness=7,
                    glow="#ff8000", billboard="center", view_range=2.5))
        g.add(piece("item", "bow", context="gui"))
        g.add(piece("head", "Notch"))
        for d in (self.new, self.mid, self.old):
            p = project(g)
            back = model.read_commands(model.summon_commands(p, d)[0])
            for a, b in zip(p.root.pieces(), back):
                self.assertEqual(a.kind, b.kind)
                self.assertEqual({k: v for k, v in a.props.items() if v},
                                 {k: v for k, v in b.props.items() if v})
                for x, y in zip(a.world(), b.world()):
                    self.assertAlmostEqual(x, y, 3)

    def test_big_models_are_split(self):
        p = project(*(piece("block", "stone", (i, 0, 0)) for i in range(500)))
        c = model.summon_commands(p, self.new)
        self.assertGreater(len(c), 1)
        self.assertTrue(all(len(x) <= model.COMMAND_LIMIT for x in c))
        self.assertTrue(c[1].startswith("execute at @e[tag=my_model.root,sort=nearest,limit=1] run summon"))
        back = model.read_commands("\n".join(c))
        self.assertEqual([round(n.pos[0]) for n in back], list(range(500)))

    def test_empty(self):
        self.assertEqual(model.summon_commands(project(), self.new), [])


class Reading(unittest.TestCase):
    def test_other_peoples_commands(self):
        c = ('/summon block_display ~-0.5 ~-0.5 ~-0.5 {Passengers:[{id:"minecraft:block_display",'
             'block_state:{Name:"minecraft:oak_log",Properties:{axis:"x"}},transformation:[1f,0f,0f,0.5f,'
             '0f,1f,0f,0f,0f,0f,1f,0f,0f,0f,0f,1f]},{id:"minecraft:item_display",item:{id:"minecraft:player_head",'
             "Count:1,tag:{SkullOwner:{Id:[I;1,2,3,4],Properties:{textures:[{Value:'eyJ0'}]}}}},"
             'item_display:"none",transformation:{translation:[0f,1f,0f],left_rotation:{angle:1.5707964,axis:[0,1,0]},'
             'scale:[2,2,2]}}]}')
        a, b = model.read_commands(c)
        self.assertEqual((a.props["block"], a.props["state"], a.pos), ("oak_log", {"axis": "x"}, [.5, 0, 0]))
        self.assertEqual(b.props["texture"], "eyJ0")
        self.assertAlmostEqual(b.rot[1], 90, 3)
        self.assertEqual([round(v, 4) for v in b.scale], [2, 2, 2])

    def test_several_commands_keep_their_distance(self):
        a, b = model.read_commands('summon block_display 10 64 0 {block_state:{Name:"stone"}}\n'
                                   'summon block_display 12.5 64 0 {block_state:"minecraft:dirt"}')
        self.assertEqual((a.pos, b.pos), ([0, 0, 0], [2.5, 0, 0]))

    def test_item_data_is_kept(self):
        d = data.VersionData("26.4")
        c = ('summon item_display ~ ~ ~ {item:{id:"minecraft:stick",count:1,'
             'components:{"minecraft:custom_model_data":{floats:[1f]}}}}')
        n = model.read_commands(c)[0]
        p = model.Project.load(project(n).save())
        self.assertIn('components:{"minecraft:custom_model_data":{floats:[1f]}}', model.summon_commands(p, d)[0])
        # another version writes item data another way: better none than wrong
        self.assertNotIn("custom_model_data", model.summon_commands(p, data.VersionData("1.20.1"))[0])

    def test_nonsense(self):
        for c in ("", "/give @p stone", "/summon pig ~ ~ ~", "summon block_display ~ ~ ~ {block_state:{Name:",
                  "summon block_display ~ ~ ~ {Passengers:[1,2", "summon block_display ~ ~ ~ {block_state:3}",
                  'summon block_display ~ ~ ~ {block_state:{Name:"stone"},transformation:[1f]}',
                  'summon block_display ~ ~ ~ {block_state:{Name:"stone"},transformation:{scale:["a","b"]}}',
                  "summon block_display ~ ~ ~ " + "{a:" * 20):
            with self.assertRaises(ValueError, msg=c):
                model.read_commands(c)


class Files(unittest.TestCase):
    def test_model_file(self):
        g = piece("group", "g", (1, 2, 3))
        g.add(piece("text"))
        g.set_key(10, g.pose())
        p = project(g)
        self.assertEqual(model.Project.load(p.save()).to_dict(), p.to_dict())
        for bad in ("", "[]", "{}", '{"format":"mcos-model","nodes":[{"kind":"x"}]}',
                    '{"format":"mcos-model","nodes":[{"kind":"block"}]}',
                    '{"format":"mcos-model","nodes":[{"kind":"group","pos":[1],"rot":[0,0,0],"scale":[1,1,1],"pivot":[0,0,0]}]}'):
            with self.assertRaises(ValueError, msg=bad):
                model.Project.load(bad)

    def mill(self):
        n = piece("block", "oak_planks")
        n.keys = {0: n.copy_pose(([0, 0, 0], [0, 0, 0], [1, 1, 1])),
                  40: n.copy_pose(([0, 0, 0], [0, 0, 360], [1, 1, 1]))}
        return project(n, piece("block", "stone"), name="Wind Mill!")

    def test_data_pack(self):
        for version, folder in (("1.20.1", "functions"), ("1.21.4", "function"), ("26.4", "function")):
            d = data.VersionData(version)
            files = model.datapack(self.mill(), d)
            pack = json.loads(files["pack.mcmeta"])["pack"]
            if version == "26.4":
                self.assertEqual((pack["min_format"], pack["max_format"]), (d.pack, d.pack))
            else:
                self.assertEqual(pack["pack_format"], d.pack[0])
            self.assertGreater(d.pack[0], 0)
            self.assertIn(f"data/wind_mill/{folder}/summon.mcfunction", files)
            tick = json.loads(files[f"data/minecraft/tags/{folder}/tick.json"])["values"]
            self.assertEqual(tick, ["wind_mill:tick"])
            # every function that is run exists
            text = "".join(files.values())
            for part in text.split("run function wind_mill:")[1:]:
                self.assertIn(f"data/wind_mill/{folder}/{part.split()[0]}.mcfunction", files)
            # only the piece that moves is told to
            self.assertNotIn("wind_mill.1]", text)
        with zipfile.ZipFile(BytesIO(model.datapack_zip(files))) as z:
            self.assertIn("pack.mcmeta", z.namelist())

    def test_frames(self):
        p = self.mill()
        f = model.frames(p)
        self.assertEqual(list(f), list(range(0, 40, 2)))
        p.step = 3          # the last step is shorter
        self.assertEqual([t for _i, _m, t in model.frames(p)[39]], [1])
        p.step = 2
        # a piece that ends elsewhere is brought back when it starts over
        p.root.children[0].keys = {0: p.root.children[0].copy_pose(([0, 0, 0], [0, 0, 0], [1, 1, 1])),
                                   20: p.root.children[0].copy_pose(([1, 0, 0], [0, 0, 0], [1, 1, 1]))}
        f = model.frames(p)
        self.assertEqual(max(f), 18)
        self.assertIn(0, f)

    def test_still_model_has_no_ticking(self):
        files = model.datapack(project(piece("block", "stone")), data.VersionData("26.4"))
        self.assertFalse([n for n in files if "tick" in n])


if __name__ == "__main__":
    unittest.main()
