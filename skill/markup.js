/* Mark-up mode for a design page.

   gpt_design.py markup <file.html> writes a copy of the page with this script inside it and opens
   it in Chrome. On that copy, drag a box round anything (or click it), type or dictate what should
   change, and press "Copy notes for Claude". The pasted notes say, for each mark, which section and
   element it is on, where the box is on the page, and your words. Notes are kept in the browser, so
   a reload doesn't lose them. Nothing is sent anywhere. */
(function () {
  if (window.__markup) return;
  window.__markup = true;

  // Notes belong to one version of the page: a rebuilt design starts with a clean sheet.
  var KEY = 'markup:' + location.pathname + (window.__markupBuild ? '@' + window.__markupBuild : '');
  var notes = [];
  try { notes = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { notes = []; }
  var on = true, drag = null, hover = null, editing = null;
  var RED = '#ff4d2e';

  var css = document.createElement('style');
  css.textContent =
    '#mk-layer{position:absolute;left:0;top:0;width:100%;height:0;z-index:2147483000;pointer-events:none;font:500 14px/1.35 -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial,sans-serif}' +
    '.mk-box{position:absolute;border:3px solid ' + RED + ';border-radius:14px;box-shadow:0 0 0 2px rgba(255,255,255,.85);pointer-events:none}' +
    '.mk-pin{position:absolute;min-width:28px;height:28px;padding:0 8px;margin:-14px 0 0 -14px;border-radius:14px;background:' + RED + ';color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;pointer-events:auto;cursor:pointer;box-shadow:0 0 0 2px #fff,0 4px 12px rgba(0,0,0,.35)}' +
    '.mk-say{position:absolute;max-width:300px;padding:7px 10px;border-radius:8px;background:#fff;color:#111;box-shadow:0 0 0 2px ' + RED + ',0 6px 18px rgba(0,0,0,.3);pointer-events:auto;cursor:pointer;white-space:pre-wrap}' +
    '#mk-hover{position:absolute;border:2px dashed ' + RED + ';border-radius:8px;pointer-events:none;display:none}' +
    '#mk-draw{position:absolute;border:3px solid ' + RED + ';border-radius:14px;background:rgba(255,77,46,.12);pointer-events:none;display:none}' +
    '#mk-note{position:absolute;width:320px;padding:12px;border-radius:12px;background:#fff;color:#111;box-shadow:0 0 0 3px ' + RED + ',0 12px 30px rgba(0,0,0,.4);pointer-events:auto;display:none}' +
    '#mk-note textarea{display:block;width:100%;box-sizing:border-box;height:84px;border:1px solid #bbb;border-radius:8px;padding:8px;font:400 15px/1.35 inherit;font-family:inherit;color:#111;background:#fff;resize:vertical}' +
    '#mk-note .row{display:flex;gap:8px;margin-top:8px;align-items:center}' +
    '#mk-note button,#mk-bar button{font:600 14px/1 inherit;font-family:inherit;border:0;border-radius:8px;padding:9px 12px;cursor:pointer}' +
    '#mk-note .save{background:' + RED + ';color:#fff}#mk-note .del{background:#eee;color:#333}#mk-note small{color:#666;margin-left:auto;font-size:12px}' +
    '#mk-bar{position:fixed;right:16px;bottom:16px;z-index:2147483600;display:flex;gap:8px;align-items:center;padding:10px;border-radius:14px;background:#111;color:#fff;box-shadow:0 10px 30px rgba(0,0,0,.45);font:500 14px/1.2 -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial,sans-serif}' +
    '#mk-bar .tip{padding:0 6px;max-width:250px}#mk-bar .copy{background:' + RED + ';color:#fff}#mk-bar .quiet{background:#333;color:#fff}' +
    'html.mk-on,html.mk-on *{cursor:crosshair !important}html.mk-on #mk-bar,html.mk-on #mk-bar *,html.mk-on #mk-note,html.mk-on #mk-note *{cursor:auto !important}html.mk-on .mk-pin,html.mk-on .mk-say,html.mk-on #mk-bar button,html.mk-on #mk-note button{cursor:pointer !important}';
  document.head.appendChild(css);

  var layer = el('div', { id: 'mk-layer' });
  var hoverBox = el('div', { id: 'mk-hover' });
  var drawBox = el('div', { id: 'mk-draw' });
  var noteBox = el('div', { id: 'mk-note' });
  noteBox.innerHTML = '<textarea placeholder="What do you want changed here? Type or dictate."></textarea>' +
    '<div class="row"><button class="save">Save</button><button class="del">Delete</button><small>Enter saves</small></div>';
  var bar = el('div', { id: 'mk-bar' });
  bar.innerHTML = '<span class="tip"></span><button class="copy">Copy notes for Claude</button>' +
    '<button class="quiet toggle"></button><button class="quiet clear">Clear</button>';
  document.body.appendChild(layer);
  layer.appendChild(hoverBox); layer.appendChild(drawBox); layer.appendChild(noteBox);
  document.body.appendChild(bar);
  document.documentElement.classList.add('mk-on');

  function el(tag, attrs) { var e = document.createElement(tag); for (var k in attrs) e[k] = attrs[k]; return e; }
  function ours(t) { return t && t.closest && (t.closest('#mk-bar') || t.closest('#mk-note') || t.closest('.mk-pin') || t.closest('.mk-say')); }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(notes)); } catch (e) {} }
  function clean(s) { return (s || '').replace(/\s+/g, ' ').trim(); }

  function describe(target) {
    var t = target;
    while (t && t !== document.body && !clean(t.innerText || t.getAttribute('alt') || '') && t.tagName !== 'IMG' && t.tagName !== 'svg') t = t.parentElement;
    t = t || target;
    var what = t.tagName === 'IMG' ? 'picture: ' + (t.getAttribute('alt') || t.getAttribute('src') || '') : clean(t.innerText).slice(0, 90);
    var path = [], n = t;
    while (n && n !== document.body && path.length < 4) {
      path.unshift(n.tagName.toLowerCase() + (n.id ? '#' + n.id : (n.classList && n.classList[0] ? '.' + n.classList[0] : '')));
      n = n.parentElement;
    }
    var heads = Array.prototype.slice.call(document.querySelectorAll('h1,h2,h3'));
    var top = t.getBoundingClientRect().top + window.scrollY, under = '';
    heads.forEach(function (h) { if (h.getBoundingClientRect().top + window.scrollY <= top + 4) under = clean(h.innerText).slice(0, 60); });
    var sec = t.closest('section,header,footer,main') || document.body, first = sec.querySelector('h1,h2,h3');
    return { what: what, path: path.join(' > '), section: clean(first ? first.innerText : under).slice(0, 60) || under || '(top of page)' };
  }

  function draw() {
    Array.prototype.slice.call(layer.querySelectorAll('.mk-box,.mk-pin,.mk-say')).forEach(function (n) { n.remove(); });
    notes.forEach(function (n, i) {
      var b = el('div', { className: 'mk-box' });
      b.style.cssText = 'left:' + n.x + 'px;top:' + n.y + 'px;width:' + n.w + 'px;height:' + n.h + 'px';
      var p = el('div', { className: 'mk-pin', textContent: String(i + 1) });
      p.style.cssText = 'left:' + n.x + 'px;top:' + n.y + 'px';
      var s = el('div', { className: 'mk-say', textContent: n.text });
      s.style.cssText = 'left:' + n.x + 'px;top:' + (n.y + n.h + 8) + 'px';   // under the box, so it never hides what was circled
      p.onclick = s.onclick = function (e) { e.stopPropagation(); openNote(i); };
      layer.appendChild(b); layer.appendChild(p); layer.appendChild(s);
    });
    bar.querySelector('.tip').textContent = !on ? 'Mark-up is off. The page works as normal.' :
      (notes.length ? notes.length + ' note' + (notes.length > 1 ? 's' : '') + '. Drag a box or click to add more.' : 'Drag a box round anything, or click it, then say what to change.');
    bar.querySelector('.toggle').textContent = on ? 'Pause' : 'Mark up';
    document.documentElement.classList.toggle('mk-on', on);
  }

  function openNote(i) {
    editing = i;
    var n = notes[i], ta = noteBox.querySelector('textarea');
    var left = Math.min(Math.max(8, n.x), document.documentElement.clientWidth - 336);
    noteBox.style.cssText = 'display:block;left:' + left + 'px;top:' + (n.y + n.h + 12) + 'px';
    ta.value = n.text || '';
    ta.focus({ preventScroll: true });
    setTimeout(function () { ta.focus({ preventScroll: true }); }, 0);
    setTimeout(function () { if (editing !== null && document.activeElement !== ta) ta.focus({ preventScroll: true }); }, 120);
  }
  function closeNote(keep) {
    if (editing === null) return;
    var ta = noteBox.querySelector('textarea'), text = ta.value.trim();
    if (keep && text) notes[editing].text = text; else notes.splice(editing, 1);
    editing = null; noteBox.style.display = 'none'; ta.blur(); save(); draw();
  }
  noteBox.querySelector('.save').onclick = function () { closeNote(true); };
  noteBox.querySelector('.del').onclick = function () { noteBox.querySelector('textarea').value = ''; closeNote(false); };
  noteBox.querySelector('textarea').addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); closeNote(true); }
    if (e.key === 'Escape') {            // a new note is dropped; an old one keeps what it said
      e.preventDefault();
      if (notes[editing].text) { this.value = notes[editing].text; closeNote(true); } else closeNote(false);
    }
    e.stopPropagation();
  });

  function add(rect, target) {
    if (editing !== null) closeNote(true);
    var d = describe(target);
    notes.push({ x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.w), h: Math.round(rect.h), text: '',
      what: d.what, path: d.path, section: d.section, width: document.documentElement.clientWidth });
    draw(); openNote(notes.length - 1);
  }

  document.addEventListener('mousemove', function (e) {
    if (!on) return;
    if (drag) {
      var x = Math.min(drag.x, e.pageX), y = Math.min(drag.y, e.pageY);
      drawBox.style.cssText = 'display:block;left:' + x + 'px;top:' + y + 'px;width:' + Math.abs(e.pageX - drag.x) + 'px;height:' + Math.abs(e.pageY - drag.y) + 'px';
      hoverBox.style.display = 'none';
      return;
    }
    if (ours(e.target) || editing !== null) { hoverBox.style.display = 'none'; return; }
    hover = e.target;
    var r = hover.getBoundingClientRect();
    hoverBox.style.cssText = 'display:block;left:' + (r.left + window.scrollX - 4) + 'px;top:' + (r.top + window.scrollY - 4) + 'px;width:' + (r.width + 4) + 'px;height:' + (r.height + 4) + 'px';
  }, true);
  document.addEventListener('mousedown', function (e) {
    if (!on || ours(e.target) || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    if (editing !== null) closeNote(true);
    drag = { x: e.pageX, y: e.pageY, target: e.target };
  }, true);
  document.addEventListener('mouseup', function (e) {
    if (!on || !drag) return;
    e.preventDefault(); e.stopPropagation();
    var d = drag; drag = null; drawBox.style.display = 'none';
    var w = Math.abs(e.pageX - d.x), h = Math.abs(e.pageY - d.y);
    if (w > 8 && h > 8) {
      var x = Math.min(d.x, e.pageX), y = Math.min(d.y, e.pageY);
      var mid = document.elementFromPoint(x + w / 2 - window.scrollX, y + h / 2 - window.scrollY);
      add({ x: x, y: y, w: w, h: h }, (mid && !ours(mid) && mid !== hoverBox) ? mid : d.target);
    } else {
      var r = d.target.getBoundingClientRect();
      add({ x: r.left + window.scrollX - 6, y: r.top + window.scrollY - 6, w: r.width + 12, h: r.height + 12 }, d.target);
    }
  }, true);
  document.addEventListener('keydown', function (e) {
    if (!on || editing === null) return;
    var ta = noteBox.querySelector('textarea');
    if (document.activeElement === ta || e.metaKey || e.ctrlKey || e.altKey) return;
    ta.focus({ preventScroll: true });       // the key now lands in the note, not on the page
  }, true);
  ['click', 'submit'].forEach(function (type) {
    document.addEventListener(type, function (e) { if (on && !ours(e.target)) { e.preventDefault(); e.stopPropagation(); } }, true);
  });

  function report() {
    var name = decodeURIComponent(location.pathname.split('/').slice(-3).join('/'));
    var out = ['MARK-UP NOTES on ' + name + ' (' + notes.length + ' note' + (notes.length === 1 ? '' : 's') + ', page ' + document.documentElement.clientWidth + 'px wide)'];
    notes.forEach(function (n, i) {
      out.push('');
      out.push((i + 1) + '. ' + n.text);
      out.push('   in: ' + n.section + (n.what ? '  |  on: "' + n.what + '"' : ''));
      out.push('   box: ' + n.w + ' x ' + n.h + ' at x ' + n.x + ', y ' + n.y + '  |  ' + n.path);
    });
    return out.join('\n');
  }
  window.__markupReport = report;
  bar.querySelector('.copy').onclick = function () {
    if (editing !== null) closeNote(true);
    var text = report(), btn = this;
    function done(ok) { btn.textContent = ok ? 'Copied. Paste it to Claude' : 'Copy failed: select the text below'; setTimeout(function () { btn.textContent = 'Copy notes for Claude'; }, 2600); }
    function fallback() {
      var ta = el('textarea', { value: text }); ta.style.cssText = 'position:fixed;left:16px;bottom:80px;width:420px;height:160px;z-index:2147483647';
      document.body.appendChild(ta); ta.select();
      var ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
      if (ok) ta.remove();
      done(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { done(true); }, fallback); else fallback();
  };
  bar.querySelector('.toggle').onclick = function () { if (editing !== null) closeNote(true); on = !on; hoverBox.style.display = 'none'; draw(); };
  bar.querySelector('.clear').onclick = function () {
    if (!notes.length || confirm('Remove all ' + notes.length + ' notes?')) { notes = []; editing = null; noteBox.style.display = 'none'; save(); draw(); }
  };
  function fit() { layer.style.height = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight) + 'px'; }
  window.addEventListener('resize', fit); window.addEventListener('load', fit); fit();
  draw();
})();
