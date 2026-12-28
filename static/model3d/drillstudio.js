// drillstudio.js — استودیو اسمبل سوراخ‌کاری: بارگذاری محصول واقعی و اصلاح
// شمارهٔ سوراخ‌ها. صحنهٔ مستقل (رندر فروشگاه بی‌تأثیر)؛ پیلود از سرور با
// فریم جهانی هر قطعه می‌آید: مکان/اندازهٔ باکس + سوراخ‌ها با نقطهٔ ورود و
// جهت محور در فضای جهانی. کلیک روی برچسب/سوراخ = انتخاب اتصال؛ ویرایش در
// فرم کناری؛ ذخیره = POST مانیفست به product_drillgen_manifest و بازخوانی.
//
// ویرایش مختصات scx (x/y) سوراخ‌ها را هم پشتیبانی می‌کند؛ نقطهٔ جهانی با
// همان فرمول سرور (entry) بازمحاسبه می‌شود تا برچسب‌ها و نشانگرها همان
// لحظه جابه‌جا شوند.

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const el = (id) => document.getElementById(id);
const payloadEl = el('id-drill-payload');
const canvasHost = el('drill-canvas');
if (!payloadEl || !canvasHost) throw new Error('drill payload missing');

const payload = JSON.parse(payloadEl.textContent);
if (!payload.ok) throw new Error(payload.errors && payload.errors.join('، '));

// ── وضعیت ────────────────────────────────────────────────────────────
// conns = کپی ویرایش‌پذیر اتصال‌ها (شکل مانیفست + فیلدهای نمایشی)
const conns = payload.connections.map((c) => JSON.parse(JSON.stringify(c)));
const panelsByName = {};
payload.panels.forEach((p) => { panelsByName[p.name] = p; });
const csrf = (document.cookie.split('; ').find((r) => r.startsWith('csrftoken=')) || '').split('=')[1];
const postUrl = `/product/${window.__DRILL_PID__}/drillgen/manifest/`;

let selectedId = null;
let dirty = false;

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function colorFor(id) {
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return new THREE.Color().setHSL(h / 360, 0.62, 0.5);
}
const isConn = (tag) => String(tag || '').startsWith('J-');

// ── صحنه ─────────────────────────────────────────────────────────────
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf3efe8);
const camera = new THREE.PerspectiveCamera(38, 1, 10, 30000);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
canvasHost.appendChild(renderer.domElement);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;

scene.add(new THREE.AmbientLight(0xffffff, 0.85));
const sun = new THREE.DirectionalLight(0xffffff, 0.75);
sun.position.set(900, 2600, 2400);
scene.add(sun);
const sun2 = new THREE.DirectionalLight(0xffffff, 0.3);
sun2.position.set(-1400, 900, -1800);
scene.add(sun2);

// زمین مرجع
const B = payload.bounds;
const grid = new THREE.GridHelper(Math.max(B.w, B.h, B.d) * 2.2, 22, 0xcfc8ba, 0xe3ddd0);
grid.position.y = -2;
scene.add(grid);

const PALETTE = {
  'وادار': 0xc9a876, 'کفه': 0xb8956a, 'سقف': 0xb8956a,
  'طبقه': 0xd6b98c, 'پشت': 0x9c8a6e, 'پاسنگ': 0xa99172, 'درب': 0xcbb189,
};
function panelColor(name) {
  for (const key in PALETTE) if (name.includes(key)) return PALETTE[key];
  return 0xcbb189;
}

const boxMeshes = [];
const holeMeshes = [];     // {mesh, tag}
const labelSprites = [];   // {sprite, cid}
const connGroup = new THREE.Group();
const holeGroup = new THREE.Group();
const labelGroup = new THREE.Group();
scene.add(connGroup, holeGroup, labelGroup);

function buildBoxes() {
  connGroup.clear(); holeGroup.clear(); labelGroup.clear();
  boxMeshes.length = 0; holeMeshes.length = 0; labelSprites.length = 0;
  payload.panels.forEach((p) => {
    const geo = new THREE.BoxGeometry(p.size[0], p.size[1], p.size[2]);
    // درب شفاف تا اتصال‌های داخل کابینت هنگام ویرایش دیده بمانند
    const transparent = p.name.includes('درب');
    const mat = new THREE.MeshLambertMaterial({
      color: panelColor(p.name),
      transparent, opacity: transparent ? 0.22 : 1,
      depthWrite: !transparent,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(p.pos[0], p.pos[1], p.pos[2]);
    mesh.userData.panel = p.name;
    connGroup.add(mesh);
    boxMeshes.push(mesh);
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geo),
      new THREE.LineBasicMaterial({
        color: transparent ? 0x9a8f7d : 0x6e6255,
        transparent, opacity: transparent ? 0.5 : 1 }));
    mesh.add(edges);
  });
  rebuildHoles();
}

// نقطهٔ ورود جهانی — همان فرمول سرور
function worldEntry(panel, u, v, face, zOff) {
  const sum = (hat, len) => [0, 1, 2].map((i) => hat[i] * len);
  const add = (a, b) => a.map((x, i) => x + b[i]);
  const L = Math.abs(panel.u_hat[0]) * panel.size[0] + Math.abs(panel.u_hat[1]) * panel.size[1] + Math.abs(panel.u_hat[2]) * panel.size[2];
  const Wd = Math.abs(panel.v_hat[0]) * panel.size[0] + Math.abs(panel.v_hat[1]) * panel.size[1] + Math.abs(panel.v_hat[2]) * panel.size[2];
  const t = Math.abs(panel.n6[0]) * panel.size[0] + Math.abs(panel.n6[1]) * panel.size[1] + Math.abs(panel.n6[2]) * panel.size[2];
  let p = [panel.pos[0], panel.pos[1], panel.pos[2]];
  p = add(p, sum(panel.u_hat, u - L / 2));
  p = add(p, sum(panel.v_hat, v - Wd / 2));
  const off = zOff != null ? zOff - t / 2 : 0;
  const f = String(face);
  if (f === '6') p = add(p, sum(panel.n6, t / 2));
  else if (f === '5') p = add(p, sum(panel.n6, -t / 2));
  else if (f === '3') p = add(add(p, sum(panel.u_hat, L / 2)), sum(panel.n6, off));
  else if (f === '4') p = add(add(p, sum(panel.u_hat, -L / 2)), sum(panel.n6, off));
  else if (f === '1') p = add(add(p, sum(panel.v_hat, Wd / 2)), sum(panel.n6, off));
  else if (f === '2') p = add(add(p, sum(panel.v_hat, -Wd / 2)), sum(panel.n6, off));
  return p;
}
function worldDir(panel, face) {
  const n = [0, 1, 0];
  const f = String(face);
  const neg = (a) => a.map((x) => -x);
  if (f === '6') return neg(panel.n6);
  if (f === '5') return panel.n6.slice();
  if (f === '3') return neg(panel.u_hat);
  if (f === '4') return panel.u_hat.slice();
  if (f === '1') return neg(panel.v_hat);
  if (f === '2') return panel.v_hat.slice();
  return n;
}

function makeMarker(hole, panelName) {
  if (hole.kind === 'groove') return null;
  const dia = hole.dia || 6;
  const depth = hole.depth || 8;
  const dir = hole.dir || worldDir(panelsByName[panelName], hole.face);
  const world = hole.world || worldEntry(panelsByName[panelName], hole.x, hole.y, hole.face, hole.z);
  const geo = new THREE.CylinderGeometry(Math.max(dia / 2, 1.2), Math.max(dia / 2, 1.2), depth, 14);
  const mat = new THREE.MeshLambertMaterial({ color: 0x555555 });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.set(
    world[0] + dir[0] * depth / 2,
    world[1] + dir[1] * depth / 2,
    world[2] + dir[2] * depth / 2);
  const q = new THREE.Quaternion().setFromUnitVectors(
    new THREE.Vector3(0, 1, 0), new THREE.Vector3(dir[0], dir[1], dir[2]).normalize());
  mesh.quaternion.copy(q);
  mesh.userData = { tag: hole.tag || '', panel: panelName };
  return mesh;
}

function makeLabel(text, pos, color, cid) {
  const cnv = document.createElement('canvas');
  const ctx = cnv.getContext('2d');
  const font = '700 44px Vazirmatn, Tahoma, sans-serif';
  ctx.font = font;
  const w = Math.ceil(ctx.measureText(text).width) + 36;
  cnv.width = w; cnv.height = 72;
  const ctx2 = cnv.getContext('2d');
  ctx2.font = font;
  ctx2.fillStyle = color;
  ctx2.beginPath();
  ctx2.roundRect(0, 0, w, 72, 14);
  ctx2.fill();
  ctx2.fillStyle = '#fff';
  ctx2.textBaseline = 'middle';
  ctx2.textAlign = 'center';
  ctx2.fillText(text, w / 2, 38);
  const tex = new THREE.CanvasTexture(cnv);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
  sprite.userData = { cid, w };
  sprite.scale.set(w * 1.05, 72 * 1.05, 1);
  sprite.position.set(pos[0], pos[1], pos[2]);
  return sprite;
}

function connPoint(c) {
  // نقطهٔ برچسب: ورود پایهٔ قطعهٔ دوم (یا کانال قطعهٔ اول) + بیرون‌زدگی
  const pb = panelsByName[c.part_b && c.part_b.name];
  const hb = c.part_b && c.part_b.holes && c.part_b.holes[0];
  if (pb && hb) {
    const dir = worldDir(pb, hb.face);
    return [hb.world[0] + dir[0] * 26, hb.world[1] + dir[1] * 26, hb.world[2] + dir[2] * 26];
  }
  const pa = panelsByName[c.part_a && c.part_a.name];
  const ha = c.part_a && c.part_a.holes && c.part_a.holes.find((h) => h.kind === 'pocket') || (c.part_a && c.part_a.holes && c.part_a.holes[0]);
  if (pa && ha) {
    const dir = worldDir(pa, ha.face);
    return [ha.world[0] + dir[0] * 26, ha.world[1] + dir[1] * 26, ha.world[2] + dir[2] * 26];
  }
  return [B.w / 2, B.h / 2, B.d];
}

function rebuildHoles() {
  holeGroup.clear(); labelGroup.clear();
  holeMeshes.length = 0; labelSprites.length = 0;
  // سوراخ‌های ثابت قطعه‌ها (شیار/پایه/علامت)؛ سوراخ‌های اتصال از conns
  // می‌آیند تا همیشه آخرین ویرایش را نشان بدهند
  payload.panels.forEach((p) => {
    p.holes.forEach((h) => {
      if (isConn(h.tag)) return;
      const m = makeMarker(h, p.name);
      if (m) { holeGroup.add(m); holeMeshes.push(m); }
    });
  });
  conns.forEach((c) => {
    ['part_a', 'part_b'].forEach((side) => {
      const pn = panelsByName[c[side].name];
      (c[side].holes || []).forEach((h) => {
        if (!pn) return;
        if (h.world == null) {
          h.world = worldEntry(pn, Number(h.x) || 0, Number(h.y) || 0, h.face, h.z);
          h.dir = worldDir(pn, h.face);
        }
        const m = makeMarker(Object.assign({}, h, { tag: c.id }), c[side].name);
        if (m) { holeGroup.add(m); holeMeshes.push(m); }
      });
    });
    const bad = c.status && c.status.ok === false;
    const spr = makeLabel(c.id, connPoint(c), bad ? '#c62828' : '#2e7d32', c.id);
    labelGroup.add(spr);
    labelSprites.push(spr);
  });
  applySelection();
}

function applySelection() {
  // نشانگرها: اتصال انتخاب‌شده قرمز، بقیهٔ اتصال‌ها نارنجی/کرم، ثابت خاکستری
  holeMeshes.forEach((m) => {
    const tag = m.userData.tag;
    const mat = m.material;
    if (selectedId && tag === selectedId) mat.color.set(0xd32f2f);
    else if (isConn(tag)) mat.color.set(0xe8a13a);
    else mat.color.set(0x6d6d6d);
  });
  labelSprites.forEach((s) => {
    const sel = s.userData.cid === selectedId;
    s.scale.set(s.userData.w * (sel ? 1.5 : 1.05), 72 * (sel ? 1.5 : 1.05), 1);
  });
}

// دوربین: کل کابینت در قاب (بلندترین بعد تعیین‌کننده است)
function fitCamera() {
  const h = B.h, w = B.w, d = B.d;
  const target = new THREE.Vector3(w / 2, h * 0.45, d / 2);
  const dir = new THREE.Vector3(1.15, 0.42, 1.5).normalize();
  const dist = Math.max(h / (2 * Math.tan((camera.fov / 2) * Math.PI / 180)) * 1.28, w * 3);
  camera.position.copy(target).addScaledVector(dir, dist);
  controls.target.copy(target);
  controls.update();
}

function resize() {
  const w = canvasHost.clientWidth || 600;
  const h = canvasHost.clientHeight || 420;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);

let needsRender = true;
controls.addEventListener('change', () => { needsRender = true; });
function tick() {
  requestAnimationFrame(tick);
  if (needsRender) { needsRender = false; controls.update(); renderer.render(scene, camera); }
}

// ── کلیک: انتخاب اتصال ───────────────────────────────────────────────
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let downAt = null;
renderer.domElement.addEventListener('pointerdown', (e) => { downAt = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) return;
  const r = renderer.domElement.getBoundingClientRect();
  pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects([...labelSprites, ...holeMeshes], false);
  for (const hit of hits) {
    const cid = hit.object.userData.cid || hit.object.userData.tag;
    if (isConn(cid)) { select(cid); return; }
  }
});

// ── فهرست و ویرایشگر ─────────────────────────────────────────────────
const listEl = el('drill-list');
const editorEl = el('drill-editor');
const alertEl = el('drill-alert');

function connLabel(c) {
  return `<span class="dc-id">${esc(c.id)}</span>
    <span class="dc-desc">${esc(c.desc || '')}</span>
    ${c.status && c.status.ok === false
    ? `<span class="badge bg-danger dc-bad">${esc(c.status.dist_mm)}mm</span>`
    : (c.status && c.status.dist_mm != null
      ? '<span class="badge bg-success dc-bad">✓</span>'
      : '<span class="badge bg-secondary dc-bad">—</span>')}`;
}

function renderList() {
  listEl.innerHTML = conns.map((c, i) => `
    <div class="list-group-item ${c.id === selectedId ? 'active' : ''}" data-i="${i}">
      ${connLabel(c)}
    </div>`).join('');
  const okN = conns.filter((c) => !c.status || c.status.ok !== false).length;
  const badN = conns.length - okN;
  el('drill-count-ok').textContent = `${okN} هم‌راستا`;
  const badBadge = el('drill-count-bad');
  badBadge.hidden = badN === 0;
  badBadge.textContent = `${badN} ناهم‌راستا`;
  const tabBad = el('drill-tab-bad');
  tabBad.hidden = badN === 0;
  tabBad.textContent = badN ? String(badN) : '';
}

function holeRow(h, side, idx) {
  return `<tr data-side="${side}" data-hi="${idx}">
    <td><input class="form-control form-control-sm" data-hf="x" value="${esc(h.x)}"></td>
    <td><input class="form-control form-control-sm" data-hf="y" value="${esc(h.y)}"></td>
    <td><input class="form-control form-control-sm" data-hf="dia" value="${esc(h.dia == null ? '' : h.dia)}"></td>
    <td><input class="form-control form-control-sm" data-hf="depth" value="${esc(h.depth == null ? '' : h.depth)}"></td>
    <td><input class="form-control form-control-sm" data-hf="face" value="${esc(h.face)}" style="width:44px"></td>
    <td>
      <button type="button" class="btn btn-outline-secondary btn-sm btn-move" data-move="${side}:${idx}" title="انتقال به اتصال دیگر">⇄</button>
      <button type="button" class="btn btn-outline-danger btn-sm" data-del-hole="${side}:${idx}" title="حذف سوراخ">✕</button>
    </td></tr>`;
}

function renderEditor() {
  const c = conns.find((x) => x.id === selectedId);
  if (!c) {
    editorEl.innerHTML = '<div class="small text-muted">اتصالی از فهرست انتخاب کنید</div>';
    return;
  }
  editorEl.innerHTML = `
    <div class="row g-2 mb-1">
      <div class="col-4"><label class="form-label mb-0 small">شناسه</label>
        <input class="form-control form-control-sm" data-cf="id" value="${esc(c.id)}" style="direction:ltr"></div>
      <div class="col-8"><label class="form-label mb-0 small">توضیح</label>
        <input class="form-control form-control-sm" data-cf="desc" value="${esc(c.desc || '')}"></div>
    </div>
    <div class="dh">${esc(c.part_a.name)} — ۲ سوراخ</div>
    <table class="table table-sm mb-1"><thead><tr><th>x</th><th>y</th><th>قطر</th><th>عمق</th><th>صورت</th><th></th></tr></thead>
      <tbody>${(c.part_a.holes || []).map((h, i) => holeRow(h, 'a', i)).join('')}</tbody></table>
    <button type="button" class="btn btn-sm btn-outline-primary" data-add-hole="a">+ سوراخ</button>
    <div class="dh">${esc(c.part_b.name)} — ۱ سوراخ</div>
    <table class="table table-sm mb-1"><thead><tr><th>x</th><th>y</th><th>قطر</th><th>عمق</th><th>صورت</th><th></th></tr></thead>
      <tbody>${(c.part_b.holes || []).map((h, i) => holeRow(h, 'b', i)).join('')}</tbody></table>
    <button type="button" class="btn btn-sm btn-outline-primary" data-add-hole="b">+ سوراخ</button>
    <div class="d-flex gap-2 mt-3">
      <button type="button" class="btn btn-sm btn-outline-danger" data-del-conn>حذف اتصال</button>
      <span class="small text-muted ms-auto align-self-center">x/y بر حسب mm در فریم scx قطعه</span>
    </div>`;
}

function refreshSceneFor(cid) {
  // بازمحاسبهٔ نقاط جهانی سوراخ‌های قطعه‌ها از scx و بازساخت نشانگرها
  payload.panels.forEach((p) => {
    p.holes.forEach((h) => {
      h.world = worldEntry(p, Number(h.x) || 0, Number(h.y) || 0, h.face, h.z);
    });
  });
  conns.forEach((c) => {
    ['part_a', 'part_b'].forEach((side) => {
      const pn = panelsByName[c[side].name];
      if (!pn) return;
      (c[side].holes || []).forEach((h) => {
        h.world = worldEntry(pn, Number(h.x) || 0, Number(h.y) || 0, h.face, h.z);
        h.dir = worldDir(pn, h.face);
      });
    });
  });
  rebuildHoles();
  if (cid) select(cid, true);
}

function select(cid, keepList) {
  selectedId = cid;
  if (!keepList) renderList();
  renderEditor();
  applySelection();
  needsRender = true;
}

listEl.addEventListener('click', (e) => {
  const item = e.target.closest('[data-i]');
  if (!item) return;
  const c = conns[Number(item.dataset.i)];
  if (c) select(c.id);
});

editorEl.addEventListener('input', (e) => {
  const c = conns.find((x) => x.id === selectedId);
  if (!c) return;
  const t = e.target;
  if (t.dataset.cf === 'id') {
    const nv = t.value.trim();
    if (nv && nv !== c.id) {
      // تغییر شناسه = ادغام با اتصال هم‌نام (اصلاح شمارهٔ اشتباه)
      const other = conns.find((x) => x.id === nv);
      if (other) {
        other.part_a.holes = (other.part_a.holes || []).concat(c.part_a.holes || []);
        other.part_b.holes = (other.part_b.holes || []).concat(c.part_b.holes || []);
        conns.splice(conns.indexOf(c), 1);
        selectedId = nv;
        markDirty(); renderList(); renderEditor(); refreshSceneFor(nv);
      } else {
        c.id = nv;
        markDirty(); renderList(); needsRender = true;
      }
      return;
    }
  } else if (t.dataset.cf === 'desc') c.desc = t.value;
  markDirty();
});

editorEl.addEventListener('change', (e) => {
  const c = conns.find((x) => x.id === selectedId);
  if (!c) return;
  const t = e.target;
  if (t.dataset.cf) return;
  const tr = t.closest('tr[data-hi]');
  if (!tr) return;
  const side = tr.dataset.side === 'a' ? 'part_a' : 'part_b';
  const h = c[side].holes[Number(tr.dataset.hi)];
  if (!h) return;
  const f = t.dataset.hf;
  if (f === 'face') h.face = String(t.value.trim() || '6');
  else if (f === 'dia' || f === 'depth') h[f] = t.value === '' ? null : Number(t.value);
  else h[f] = Number(t.value) || 0;
  h.tag = c.id;
  markDirty();
  refreshSceneFor(c.id);
});

editorEl.addEventListener('click', (e) => {
  const c = conns.find((x) => x.id === selectedId);
  if (!c) return;
  const mv = e.target.closest('[data-move]');
  const dh = e.target.closest('[data-del-hole]');
  const ah = e.target.closest('[data-add-hole]');
  if (e.target.closest('[data-del-conn]')) {
    conns.splice(conns.indexOf(c), 1);
    selectedId = null;
    markDirty(); renderList(); renderEditor(); rebuildHoles();
    return;
  }
  if (mv) {
    const [side, idx] = mv.dataset.move.split(':');
    const part = side === 'a' ? 'part_a' : 'part_b';
    const target = window.prompt('شناسهٔ اتصال مقصد (مثلاً J-c2چ):', '');
    if (!target) return;
    const tc = conns.find((x) => x.id === target.trim());
    if (!tc) { alertEl.textContent = 'اتصال مقصد پیدا نشد'; return; }
    const [h] = c[part].holes.splice(Number(idx), 1);
    if (h) { h.tag = tc.id; tc[part].holes.push(h); }
    markDirty(); renderList(); renderEditor(); refreshSceneFor(tc.id);
    return;
  }
  if (dh) {
    const [side, idx] = dh.dataset.delHole.split(':');
    const part = side === 'a' ? 'part_a' : 'part_b';
    c[part].holes.splice(Number(idx), 1);
    markDirty(); renderEditor(); rebuildHoles();
    return;
  }
  if (ah) {
    const part = ah.dataset.addHole === 'a' ? 'part_a' : 'part_b';
    const pn = panelsByName[c[part].name];
    c[part].holes.push({ x: 0, y: 0, dia: 10, depth: 12, kind: 'drill',
      face: pn && Math.abs(pn.size[2]) < Math.abs(pn.size[1]) ? '6' : '6', tag: c.id,
      world: [pn ? pn.pos[0] : 0, pn ? pn.pos[1] : 0, pn ? pn.pos[2] : 0] });
    markDirty(); renderEditor(); refreshSceneFor(c.id);
  }
});

// ── ذخیره ────────────────────────────────────────────────────────────
function markDirty() {
  dirty = true;
  const b = el('drill-save');
  b.classList.remove('btn-primary');
  b.classList.add('btn-warning');
}

function serialize() {
  const clean = (h) => {
    const o = { x: Number(h.x) || 0, y: Number(h.y) || 0,
      dia: h.dia == null ? 0 : Number(h.dia),
      depth: h.depth == null ? 0 : Number(h.depth),
      kind: h.kind || 'drill', face: String(h.face || '6') };
    if (h.z != null) o.z = Number(h.z);
    return o;
  };
  return conns.map((c) => ({
    id: c.id, kind: c.kind || 'confirmat', desc: c.desc || '',
    part_a: { name: c.part_a.name, holes: (c.part_a.holes || []).map(clean) },
    part_b: { name: c.part_b.name, holes: (c.part_b.holes || []).map(clean) },
  }));
}

el('drill-save').addEventListener('click', async () => {
  alertEl.textContent = '';
  const btn = el('drill-save');
  btn.disabled = true;
  btn.textContent = 'در حال ذخیره…';
  try {
    const res = await fetch(postUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify({ connections: serialize() }),
    });
    const data = await res.json().catch(() => null);
    if (res.ok && data && data.ok) {
      dirty = false;
      location.reload();          // بازخوانی پیلود با وضعیت تازه از سرور
      return;
    }
    alertEl.innerHTML = (data && data.errors ? data.errors : ['ذخیره نشد'])
      .map((e) => `<div>• ${esc(e)}</div>`).join('');
  } catch {
    alertEl.textContent = 'خطای شبکه';
  }
  btn.disabled = false;
  btn.textContent = 'ذخیره';
});

el('drill-reset').addEventListener('click', async () => {
  if (!payload.overridden) return;
  alertEl.textContent = '';
  try {
    const res = await fetch(postUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify({ connections: [] }),
    });
    const data = await res.json().catch(() => null);
    if (res.ok && data && data.ok) { location.reload(); return; }
    alertEl.innerHTML = (data && data.errors ? data.errors : ['بازگشت انجام نشد'])
      .map((e) => `<div>• ${esc(e)}</div>`).join('');
  } catch {
    alertEl.textContent = 'خطای شبکه';
  }
});

// ── شروع ─────────────────────────────────────────────────────────────
el('drill-fid').textContent = payload.fid || '';
buildBoxes();
fitCamera();
resize();
renderList();
renderEditor();
tick();
window.DrillStudio = { select };
