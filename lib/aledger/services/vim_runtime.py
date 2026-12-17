"""services.vim_runtime — locate share/vim runtime assets.

Shared by CLI `aledger edit` and Web Journal view (vim.wasm):
syntax/ftdetect/ftplugin for hledger journals + ALedger rules.
Depends on: stdlib only. Used by: edit_cmd, web.journal_page.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["vim_runtime"]


def vim_runtime() -> Path | None:
    """share/vim: $ALEDGER_VIM_RUNTIME, repo checkout, installed."""
    env = os.environ.get("ALEDGER_VIM_RUNTIME", "").strip()
    cands = [Path(env).expanduser()] if env else []
    cands.append(Path(__file__).resolve().parents[3] / "share" / "vim")
    cands.append(Path(sys.prefix) / "share" / "aledger" / "vim")
    for cand in cands:
        if (cand / "syntax" / "hledger.vim").is_file():
            return cand
    return None
