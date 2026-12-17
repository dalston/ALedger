"""Journal editor polish: gutter alignment, block cursor,
bold current line, Ctrl capture policy, visual selection.

Pure JS logic runs under Node (journal-core.js); CSS/vimrc/
page contracts are asserted on the shipped assets."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def _node(script: str) -> dict:
    node = shutil.which("node")
    assert node, "node required for journal-core tests"
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "journal-core.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_ctrl_capture_predicate_via_node():
    out = _node("""
const c = require(process.argv[1]);
const ev = (key, extra) => Object.assign(
  {key, ctrlKey: true, altKey: false, metaKey: false}, extra);
const keys = "wrvduoi[]axeyfbghjklps".split("");
const out = {
  captured: keys.map(k => c.shouldCaptureCtrl(ev(k), true)),
  unfocused: c.shouldCaptureCtrl(ev("r"), false),
  plainKey: c.shouldCaptureCtrl(
    {key: "r", ctrlKey: false}, true),
  altCtrl: c.shouldCaptureCtrl(ev("r", {altKey: true}), true),
  metaCtrl: c.shouldCaptureCtrl(ev("r", {metaKey: true}), true),
  ctrlT: c.shouldCaptureCtrl(ev("t"), true),
  ctrlN: c.shouldCaptureCtrl(ev("n"), true),
  reservedW: c.isBrowserReserved(ev("w")),
  reservedT: c.isBrowserReserved(ev("t")),
  reservedR: c.isBrowserReserved(ev("r")),
  editorInput: c.isEditorTarget({id: "vim-input"}),
  editorText: c.isEditorTarget({id: "journal-text"}),
  editorOther: c.isEditorTarget({id: "journal-save"}),
  suppressFocused: c.suppressGlobalShortcut(ev("9"), true),
  suppressUnfocused: c.suppressGlobalShortcut(ev("9"), false),
};
console.log(JSON.stringify(out));
""")
    assert all(out["captured"]), out
    assert out["unfocused"] is False
    assert out["plainKey"] is False
    assert out["altCtrl"] is False
    assert out["metaCtrl"] is False
    # Reserved tab/window combos stay the browser's (Ctrl+W is
    # attempted only because some browsers deliver it).
    assert out["ctrlT"] is False and out["ctrlN"] is False
    assert out["reservedW"] is True
    assert out["reservedT"] is True
    assert out["reservedR"] is False
    assert out["editorInput"] is True
    assert out["editorText"] is True
    assert out["editorOther"] is False
    assert out["suppressFocused"] is True
    assert out["suppressUnfocused"] is False


def test_visual_mode_logic_via_node():
    out = _node("""
const c = require(process.argv[1]);
const t = "alpha\\nbeta\\ngamma\\n";
const out = {
  charRange: c.visualRange(t, 1, 3, false),
  charBackwards: c.visualRange(t, 3, 1, false),
  lineRange: c.visualRange(t, 7, 13, true),
  yank: c.applyVisualOp(t, 0, 4, false, "y"),
  delChar: c.applyVisualOp(t, 0, 4, false, "d"),
  delLine: c.applyVisualOp(t, 6, 6, true, "d"),
  changeLine: c.applyVisualOp(t, 6, 6, true, "c"),
  delLastLine: c.applyVisualOp("a\\nb", 2, 2, true, "d"),
  cursorLines: [0, 5, 6, 10, 11].map(
    p => c.cursorLine(t, p)),
  gutter: c.gutterHtml(3, {2: true}, 3),
  tabCol: c.visualColumn("\\tx", 2, 4),
};
console.log(JSON.stringify(out));
""")
    assert out["charRange"] == {
        "start": 1, "end": 4, "linewise": False}
    assert out["charBackwards"] == out["charRange"]
    assert out["lineRange"] == {
        "start": 6, "end": 17, "linewise": True}
    assert out["yank"]["register"] == "alpha"
    assert out["yank"]["text"] == "alpha\nbeta\ngamma\n"
    assert out["yank"]["mode"] == "normal"
    assert out["delChar"]["text"] == "\nbeta\ngamma\n"
    assert out["delChar"]["register"] == "alpha"
    assert out["delLine"]["text"] == "alpha\ngamma\n"
    assert out["delLine"]["register"] == "beta\n"
    assert out["changeLine"]["mode"] == "insert"
    assert out["changeLine"]["text"] == "alpha\ngamma\n"
    assert out["delLastLine"]["text"] == "a\n"
    assert out["cursorLines"] == [1, 1, 2, 2, 3]
    assert out["gutter"] == (
        "<span>1</span>"
        '<span class="err-line">2</span>'
        '<span class="cur-line">3</span>')
    assert out["tabCol"] == 5


def test_gutter_alignment_css_contract():
    css = _read("journal.css")
    # One shared integer metric set drives all three layers.
    assert "--journal-font-size:15px" in css
    assert "--journal-line-height:22px" in css
    for selector in ("#journal-gutter{",
                     "#journal-highlight,#journal-text{"):
        block = css.split(selector, 1)[1].split("}", 1)[0]
        assert "font-size:var(--journal-font-size)" in block
        assert "line-height:var(--journal-line-height)" in block
    # The old drift: gutter .9rem vs text .95rem, both 1.5.
    assert "font-size:.95rem" not in css
    # Each gutter number is exactly one line tall.
    assert "#journal-gutter span{display:block;" in css
    assert "height:var(--journal-line-height)" in css
    # Phone bump changes the vars, not one layer alone.
    assert "--journal-font-size:16px" in css
    assert "--journal-line-height:24px" in css
    # Bold current-line number; block cursor; hidden caret.
    assert "#journal-gutter .cur-line{color:var(--fg);" \
        "font-weight:700}" in css
    assert "#journal-block-cursor{" in css
    assert "caret-color:transparent" in css
    assert "#journal-text::selection" in css
    assert "border:" not in css


def test_editor_js_contracts():
    editor = _read("journal-editor.js")
    vim = _read("journal-vim.js")
    cursor = _read("journal-cursor.js")
    # Visual mode wired (was swallowed: v/V hit default case).
    for marker in ('case "v": startVisual(false)',
                   'case "V": startVisual(true)',
                   "visualKey", "applyVisualOp",
                   '"ydxc"', "exitVisual"):
        assert marker in editor, marker
    # Ctrl capture + horizontal-scroll gutter pin.
    assert "shouldCaptureCtrl" in editor
    assert "gutter.scrollLeft = 0" in editor
    # vim.wasm shell: capture without stealing the event,
    # focus recovery on canvas pointerdown + file open.
    assert "shouldCaptureCtrl" in vim
    assert "preventDefault" in vim
    assert ".stopPropagation(" not in vim
    assert "pointerdown" in vim and "focusVim" in vim
    # Block cursor overlay follows scroll offsets.
    assert "text.scrollLeft" in cursor
    assert "text.scrollTop" in cursor
    assert "cur-line" in cursor
    for name in ("journal-core.js", "journal-cursor.js",
                 "journal-editor.js", "journal-vim.js"):
        assert len(_read(name).splitlines()) <= 300, name


def test_vimrc_cursor_and_number_contract():
    from aledger.web.journal_page import build_vimrc
    vimrc = build_vimrc()
    for marker in ("set nocompatible number cursorline",
                   "guicursor=n-v-c-i-ci-ve-r-cr-o:block",
                   "highlight CursorLineNr cterm=bold gui=bold",
                   "set selection=inclusive"):
        assert marker in vimrc, marker
    # Nothing maps visual selection away.
    assert not re.search(r"^[nvx]noremap\s+[vV]\b", vimrc, re.M)


def test_journal_page_loads_core_no_global_shortcuts():
    from aledger.web.journal_page import render_journal_page
    html = render_journal_page("organization-1", True, False)
    for marker in ("/static/journal-core.js",
                   "/static/journal-cursor.js",
                   'id="journal-block-cursor"',
                   'id="journal-cursor-line"'):
        assert marker in html, marker
    # Core loads before the editor that consumes it.
    assert html.index("journal-core.js") < \
        html.index("journal-editor.js")
    # No global-shortcut scripts can steal editor keys here.
    for name in ("keys.js", "app.js", "interact.js"):
        assert name not in html, name
    from aledger.web.static_routes import STATIC_FILES
    for name in ("journal-core.js", "journal-cursor.js"):
        assert f"/static/{name}" in STATIC_FILES


def test_fallback_editor_dom_smoke_via_node():
    """Drive the real fallback editor (core+cursor+editor)
    against a minimal DOM stub: visual yank/delete, Esc,
    Ctrl+D, bold gutter line follows the cursor."""
    node = shutil.which("node")
    assert node
    script = r"""
global.window = global;
function el(id) {
  return {id, value: "", innerHTML: "", textContent: "",
    dataset: {}, style: {}, children: [], hidden: false,
    readOnly: false, scrollTop: 0, scrollLeft: 0,
    selectionStart: 0, selectionEnd: 0, handlers: {},
    classList: {add() {}, remove() {}, toggle() {}},
    addEventListener(k, f) { this.handlers[k] = f; },
    setSelectionRange(a, b) {
      this.selectionStart = a; this.selectionEnd = b; },
    focus() {}};
}
const els = {};
["journal-text", "journal-highlight", "journal-gutter",
 "journal-status", "journal-mode", "journal-cursor-line",
 "journal-block-cursor"].forEach(id => els[id] = el(id));
els["journal-text"].value = "alpha\nbeta\ngamma\n";
global.document = {
  getElementById: id => els[id],
  createElement: () => ({getContext: () => ({
    font: "", measureText: () => ({width: 9})})}),
  addEventListener() {}, activeElement: null};
global.getComputedStyle = () => ({font: "15px mono",
  lineHeight: "22px", paddingTop: "10px",
  paddingLeft: "12px"});
const fs = require("fs"), vm = require("vm");
for (const f of process.argv.slice(1))
  vm.runInThisContext(fs.readFileSync(f, "utf8"));
const text = els["journal-text"];
const key = (k, extra) => text.handlers.keydown(
  Object.assign({key: k, ctrlKey: false, metaKey: false,
    altKey: false, preventDefault() {}}, extra));
const out = {};
key("V"); key("j");
out.visualSel = [text.selectionStart, text.selectionEnd];
out.mode = els["journal-mode"].textContent;
key("y");
out.afterYankMode = els["journal-mode"].textContent;
key("p");  // paste yanked lines below current line
out.afterPaste = text.value;
key("v"); key("l"); key("l"); key("d");
out.afterVisualDelete = text.value;
key("V"); key("Escape");
out.afterEscMode = els["journal-mode"].textContent;
key("d", {ctrlKey: true});
out.afterCtrlDLine = text.value
  .slice(0, text.selectionStart).split("\n").length;
out.gutter = els["journal-gutter"].innerHTML;
out.blockLeft = els["journal-block-cursor"].style.left;
console.log(JSON.stringify(out));
"""
    files = [str(STATIC / n) for n in (
        "journal-core.js", "journal-cursor.js",
        "journal-editor.js")]
    result = subprocess.run(
        [node, "-e", script, *files],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["visualSel"] == [0, 11]  # alpha+beta lines
    assert out["mode"] == "VISUAL-LINE"
    assert out["afterYankMode"] == "NORMAL"
    assert out["afterPaste"] == \
        "alpha\nalpha\nbeta\nbeta\ngamma\n"
    assert out["afterVisualDelete"] == \
        "alpha\nha\nbeta\nbeta\ngamma\n"
    assert out["afterEscMode"] == "NORMAL"
    assert out["afterCtrlDLine"] >= 5
    assert 'class="cur-line"' in out["gutter"]
