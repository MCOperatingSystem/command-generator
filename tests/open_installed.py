# SPDX-License-Identifier: GPL-3.0-or-later
"""Opens the 3D model editor of the installed app (not of this checkout) with real OpenGL,
places a block and checks that it is drawn. Needs a display, such as xvfb-run gives:

    cp -r tests /tmp/installed && cd /tmp/installed
    PYTHONPATH=/usr/share/mcos-command-generator QT_QPA_PLATFORM=xcb xvfb-run -a python3 open_installed.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
from unittest import mock

from PyQt6.QtWidgets import QApplication

import mcgen_assets as looks
import mcgen_editor3d as editor
import mcgen_model as model
from test_editor3d import make_jar

APP = "/usr/bin/mcos-command-generator"


def main():
    assert editor.__file__.startswith("/usr/share/"), editor.__file__
    app = QApplication([])
    folder = tempfile.mkdtemp()
    jar = os.path.join(folder, "mc.jar")
    make_jar(jar)
    loader = importlib.machinery.SourceFileLoader("mcgen_app", APP)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mcgen_app", loader))
    loader.exec_module(mod)
    assert mod.ModelEditor, mod.NO_MODEL
    problems = []
    with mock.patch.object(looks, "find_jar", lambda _v: jar), \
            mock.patch.object(editor, "user_file", lambda: os.path.join(folder, "current.mcmodel")), \
            mock.patch.object(editor.ModelEditor, "no_graphics", lambda _s, why: problems.append(why)):
        win = mod.Window()
        win.resize(1200, 800)
        win.version.setCurrentText("26.4")
        win.show()
        win.select(mod.MODEL)
        view = win.model.view

        def picture():
            for _ in range(20):
                app.processEvents()
            return view.grabFramebuffer()

        win.model.replace(model.Project(), "")
        empty = picture()
        win.model.insert([model.new_piece("block", "stone")])
        win.model.select([])
        full = picture()
        assert not problems, problems
        assert view.context() and view.context().isValid(), "no OpenGL"
        changed = sum(empty.pixel(x, y) != full.pixel(x, y)
                      for x in range(0, full.width(), 4) for y in range(0, full.height(), 4))
        print(f"{full.width()}x{full.height()}, {changed} of the checked dots changed")
        assert changed > 20, "the block is not drawn"
        win.close()


if __name__ == "__main__":
    main()
    sys.stdout.flush()
