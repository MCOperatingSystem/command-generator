# SPDX-License-Identifier: GPL-3.0-or-later
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import mcgen_data as data  # noqa: E402
import mcgen_format as fmt  # noqa: E402

V26 = data.parse_version("26.4")
V1214 = data.parse_version("1.21.4")
V1206 = data.parse_version("1.20.6")
V1204 = data.parse_version("1.20.4")
V1165 = data.parse_version("1.16.5")


def sword():
    it = fmt.Item("diamond_sword")
    it.name = [fmt.text_part("Slicer", "gold")]
    it.enchantments = {"sharpness": 5}
    it.unbreakable = True
    return it


class Versions(unittest.TestCase):
    def test_order(self):
        self.assertGreater(data.parse_version("26.1"), data.parse_version("1.21.11"))
        self.assertGreater(data.parse_version("1.21.11"), data.parse_version("1.21.4"))
        self.assertEqual(data.parse_version("1.20"), (1, 20, 0))

    def test_bundled_data(self):
        vs = data.available_versions()
        self.assertIn("26.4", vs)
        self.assertIn("1.14.4", vs)
        d = data.VersionData("1.20.4")
        self.assertIn("give", d.commands())
        self.assertIn("diamond_sword", d.ids["item"])
        # execute run goes back to every command
        run = d.root["c"]["execute"]["c"]["run"]
        self.assertIn("say", d.children(run))
        # tp is an alias of teleport
        self.assertIn("targets", d.children(d.root["c"]["tp"]))


class Items(unittest.TestCase):
    def test_new(self):
        self.assertEqual(
            fmt.item_stack(sword(), V26),
            'diamond_sword[custom_name={text:"Slicer",color:"gold",italic:0b},'
            'enchantments={"minecraft:sharpness":5},unbreakable={}]')

    def test_components_json_text(self):
        self.assertEqual(
            fmt.item_stack(sword(), V1206),
            'diamond_sword[custom_name=\'{"text":"Slicer","color":"gold","italic":false}\','
            'enchantments={levels:{"minecraft:sharpness":5}},unbreakable={}]')

    def test_nbt(self):
        self.assertEqual(
            fmt.item_stack(sword(), V1204),
            'diamond_sword{display:{Name:\'{"text":"Slicer","color":"gold","italic":false}\'},'
            'Enchantments:[{id:"minecraft:sharpness",lvl:5s}],Unbreakable:1b}')

    def test_plain(self):
        self.assertEqual(fmt.item_stack(fmt.Item("stone"), V26), "stone")
        self.assertEqual(fmt.item_stack(fmt.Item("stone"), V1165), "stone")

    def test_book_and_model(self):
        b = fmt.Item("enchanted_book")
        b.enchantments = {"mending": 1}
        self.assertEqual(fmt.item_stack(b, V26), 'enchanted_book[stored_enchantments={"minecraft:mending":1}]')
        self.assertIn("StoredEnchantments", fmt.item_stack(b, V1204))
        m = fmt.Item("stick")
        m.custom_model_data = 3
        self.assertEqual(fmt.item_stack(m, V26), "stick[custom_model_data={floats:[3.0f]}]")
        self.assertEqual(fmt.item_stack(m, V1206), "stick[custom_model_data=3]")


class Entities(unittest.TestCase):
    def zombie(self):
        e = fmt.Entity("zombie")
        e.name = [fmt.text_part("Bob")]
        e.flags = {"NoAI"}
        e.effects = [("speed", 1, 10, True)]
        e.equipment = {"mainhand": "iron_sword", "head": "diamond_helmet"}
        return e

    def test_new(self):
        self.assertEqual(
            fmt.entity_nbt(self.zombie(), V26),
            '{CustomName:{text:"Bob"},NoAI:1b,active_effects:[{id:"minecraft:speed",amplifier:1b,'
            'duration:200,show_particles:0b}],equipment:{mainhand:{id:"minecraft:iron_sword",count:1},'
            'head:{id:"minecraft:diamond_helmet",count:1}}}')

    def test_old(self):
        self.assertEqual(
            fmt.entity_nbt(self.zombie(), V1165),
            '{CustomName:\'{"text":"Bob"}\',NoAI:1b,ActiveEffects:[{Id:1b,Amplifier:1b,Duration:200,'
            'ShowParticles:0b}],HandItems:[{id:"minecraft:iron_sword",Count:1b},{}],'
            'ArmorItems:[{},{},{},{id:"minecraft:diamond_helmet",Count:1b}]}')

    def test_1214(self):
        out = fmt.entity_nbt(self.zombie(), V1214)
        self.assertIn('HandItems:[{id:"minecraft:iron_sword",count:1},{}]', out)
        self.assertIn("active_effects", out)

    def test_empty(self):
        self.assertEqual(fmt.entity_nbt(fmt.Entity("pig"), V26), "")

    def test_baby_and_attrs(self):
        e = fmt.Entity("cow")
        e.baby = True
        e.attributes = {"max_health": 40}
        self.assertEqual(fmt.entity_nbt(e, V26), '{Age:-24000,attributes:[{id:"minecraft:max_health",base:40.0d}]}')


class Text(unittest.TestCase):
    def test_json(self):
        self.assertEqual(fmt.text_json([fmt.text_part("Hi", "red", bold=True)]),
                         '{"text":"Hi","color":"red","bold":true}')
        self.assertEqual(fmt.text_json([fmt.text_part("a"), fmt.text_part("b")]),
                         '["",{"text":"a"},{"text":"b"}]')

    def test_quotes(self):
        self.assertEqual(fmt.snbt_str('say "hi"'), "'say \"hi\"'")
        self.assertEqual(fmt.snbt_str("it's"), '"it\'s"')

    def test_selector(self):
        self.assertEqual(fmt.selector("@e", [("type", "zombie"), ("limit", "")]), "@e[type=zombie]")
        self.assertEqual(fmt.coord("~", "0"), "~")
        self.assertEqual(fmt.coord("~", "5"), "~5")
        self.assertEqual(fmt.coord("", ""), "0")


if __name__ == "__main__":
    unittest.main()
