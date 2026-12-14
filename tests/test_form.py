# SPDX-License-Identifier: GPL-3.0-or-later
"""The command form in a real (offscreen) window: every step with several choices
must let the player pick (issue 4: only "add" could be picked)."""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:  # PyQt6 or its system libraries missing
    QApplication = None


def load_app():
    loader = importlib.machinery.SourceFileLoader("mcgen_app", os.path.join(SRC, "mcos-command-generator"))
    spec = importlib.util.spec_from_loader("mcgen_app", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@unittest.skipIf(QApplication is None, "PyQt6 is not available")
class Form(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.mod = load_app()
        cls.win = cls.mod.Window()
        cls.win.version.setCurrentText("26.4")

    def test_choices_can_be_changed(self):
        for cmd in ("time", "scoreboard", "effect", "xp", "gamerule", "execute"):
            self.win.select(cmd)
            for step in self.win.form.steps:
                if step.several:
                    self.assertTrue(step.choice.isEnabled(), f"/{cmd}: {step.chosen()} is stuck")

    def test_time_set(self):
        self.win.select("xp")
        first = self.win.form.steps[0]
        first.choice.setCurrentIndex(first.choice.findData("set"))
        self.assertTrue(self.win.output.toPlainText().lstrip("/").startswith("xp set"))


if __name__ == "__main__":
    unittest.main()
