/* Fallback editor cursor overlay: square block cursor,
   current-line wash, bold gutter number. Positioned from
   line/col with the same font metrics journal.css pins on
   gutter/highlight/textarea (one font-size + integer
   line-height), so the block sits exactly on its char and
   the bold number exactly beside its line, at any depth
   or horizontal scroll offset. Native caret is hidden in
   CSS; this is the only cursor, in every mode (solid block
   normal/visual, outlined block insert). */
(function () {
  "use strict";
  var core = window.hlJournalCore;
  if (!core) return;
  function create(text, gutter, lineEl, blockEl) {
    var curLine = 1, charW = 0, charFont = "";
    function metrics() {
      var cs = getComputedStyle(text);
      if (cs.font !== charFont) {
        charFont = cs.font;
        var ctx = document.createElement("canvas")
          .getContext("2d");
        ctx.font = cs.font;
        charW = ctx.measureText("M").width || 9;
      }
      return {lh: parseFloat(cs.lineHeight) || 22,
        padTop: parseFloat(cs.paddingTop) || 0,
        padLeft: parseFloat(cs.paddingLeft) || 0};
    }
    /* Gutter toggles two spans, never a full re-render. */
    function update(pos, mode, readonly) {
      var line = core.cursorLine(text.value, pos);
      if (line !== curLine) {
        var old = gutter.children[curLine - 1];
        var now = gutter.children[line - 1];
        if (old) old.classList.remove("cur-line");
        if (now) now.classList.add("cur-line");
        curLine = line;
      }
      if (!blockEl) return;
      var m = metrics();
      var top = m.padTop + (line - 1) * m.lh - text.scrollTop;
      var col = core.visualColumn(text.value, pos, 4);
      lineEl.style.top = top + "px";
      blockEl.style.top = top + "px";
      blockEl.style.left =
        (m.padLeft + col * charW - text.scrollLeft) + "px";
      blockEl.style.width = charW + "px";
      blockEl.classList.toggle("insert", mode === "insert");
      blockEl.hidden = readonly;
      lineEl.hidden = readonly;
    }
    return {update: update, metrics: metrics,
      line: function () { return curLine; },
      reset: function () { curLine = 1; }};
  }
  window.hlJournalCursor = {create: create};
})();
