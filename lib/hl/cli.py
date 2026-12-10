"""hl.cli — entry point for ``pip install`` / ``project.scripts``."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import types


def main(argv: list[str] | None = None) -> int:
    """Load bin/hl and delegate to its main()."""
    launcher = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        os.pardir, os.pardir, "bin", "hl",
    )
    launcher = os.path.normpath(launcher)
    if not os.path.isfile(launcher):
        print(f"hl: launcher not found at {launcher}", file=sys.stderr)
        return 1
    loader = importlib.util.spec_from_loader(
        "_hl_launcher",
        importlib.machinery.SourceFileLoader("_hl_launcher", launcher),
        origin=launcher,
    )
    if loader is None:
        print("hl: cannot load launcher", file=sys.stderr)
        return 1
    mod = types.ModuleType(loader.name)
    mod.__file__ = launcher
    loader.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod.main(argv)  # type: ignore[attr-defined]


if __name__ == "__main__":
    sys.exit(main())
