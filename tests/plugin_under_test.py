"""The plugin module the tests run against.

By default the source file layerling_tab.py. Set LAYERLING_PLUGIN to a built
file to run the same tests against it:

    python3 tools/build.py
    LAYERLING_PLUGIN=dist/layerling_linux.py python3 -m unittest discover -s tests
"""

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PATH = Path(os.environ.get("LAYERLING_PLUGIN") or ROOT / "layerling_tab.py").resolve()
plugin = load(PATH, "layerling_plugin_under_test")
