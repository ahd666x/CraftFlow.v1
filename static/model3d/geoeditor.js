/* ویرایشگر هندسی نقشه (مرحلهٔ دوم ممیزی — r73)
 *
 * یک منبع حقیقت: سند نقشه از GET geometry/edit می‌آید (پیش‌نویس اگر هست،
 * وگرنه نسخهٔ تأییدشده)؛ هر اصلاح همان‌جا در حافظه اعمال می‌شود،
 * «پیش‌نمایش» نتیجهٔ solve را بدون ذخیره نشان می‌دهد و «ذخیره» یک
 * بازنگری تازه (پیش‌نویس) می‌سازد — نسخهٔ تأییدشده هرگز لمس نمی‌شود.
 *
 * انتخاب قطعه از صحنهٔ سه‌بعدی (کلیک) یا از فهرست؛ سوراخِ هر طرف اتصال
 * با شناسهٔ پایدار k تعیین می‌شود (نه با شمارهٔ نمایشی).
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const toFa = (s) => String(s).replace(/\d/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[d]);
const csrf = document.querySelector('[name=csrfmiddlewaretoken]')?.value ||
  (document.cookie.split('; ').find((r) => r.startsWith('csrftoken=')) || '')
    .split('=')[1];

const INITIAL_PAYLOAD = JSON.parse(
  document.getElementById('id-drill-payload').textContent);
const host = document.getElementById('geo-canvas');
const alertEl = document.getElementById('geo-alert');
const partsEl = document.getElementById('geo-parts');
const jointsEl = document.getElementById('geo-joints');
const paramsEl = document.getElementById('geo-params');
const partEdEl = document.getElementById('geo-part-editor');
const jointEdEl = document.getElementById('geo-joint-editor');

if (!window.__GEO_EDIT_URL__) {
  throw new Error('geoeditor: URLهای ویرایشگر در قالب تعریف نشده‌اند');
}

/* ── وضعیت ─────────────────────────────────────────────────────────── */
let state = null;          // {doc, shown, revision, unapproved_parts, unapproved_joints}
let payload = INITIAL_PAYLOAD;   // پیلود جاری صحنه (آرشیو/بازنگری یا پیش‌نمایش)
let selPart = null;         // شناسهٔ قطعهٔ انتخاب‌شده (doc)
let selJoint = null;        // شناسهٔ اتصال انتخاب‌شده (doc)
let dirty = false;
let previewTimer = null;

const AXES = {
  'x': [1, 0, 0], 'y': [0, 1, 0], 'z': [0, 0, 1],
  '-x': [-1, 0, 0], '-y': [0, -1, 0], '-z': [0, 0, -1],
};
const vecKey = (v) => Object.keys(AXES).find(
  (k) => AXES[k].join(',') === (v || []).join(',')) || '';
const AXIS_OPTS = [['', 'پیش‌فرض نقش'], ...Object.keys(AXES).map((k) => [k, k])];

const ROLE_COLORS = {
  panel_v: 0xd9c9a3, bottom: 0xc9b28c, top: 0xc9b28c, shelf: 0xe3d4b0,
  post: 0xb8a47e, back_rail: 0xb8a47e, door: 0xa8b5c2, drawer_front: 0xa8b5c2,
  drawer_box: 0xcdb891, back: 0x9aa08f, part: 0xd0c8b8, slide: 0x8a94a6,
};
const HOLE_COLORS = { pocket: 0x2b6cb0, drill: 0x444444, groove: 0x7c6f5a };
const SEL_COLOR = 0xe0a11a;

const docPart = (id) => (state?.doc?.parts || []).find((p) => p.id === id);
const docJoint = (id) => (state?.doc?.joints || []).find((j) => j.id === id);
const unapprovedIds = (list) => new Set((list || []).map(([id]) => id));

/* ── صحنهٔ سه‌بعدی ──────────────────────────────────────────────────── */
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf4f1ea);
const camera = new THREE.PerspectiveCamera(45, 1, 1, 20000);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
host.appendChild(renderer.domElement);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;

const u = (v) => v / 10;
const worldG = new THREE.Group(); scene.add(worldG);
const holeG = new THREE.Group(); scene.add(holeG);
const selG = new THREE.Group(); scene.add(selG);
const visualG = new THREE.Group(); scene.add(visualG);   // روکش SketchUp (r75)
const edgeMat = new THREE.LineBasicMaterial({ color: 0x5b4a33 });
let panelMeshes = [];
let visualMap = null;      // نگاشت هندسهٔ ظاهری از سرور (GET visual)
let visualOn = false;

function frameCamera() {
  const b = payload.bounds || { w: 800, h: 1800, d: 500 };
  const dist = Math.max(u(b.w), u(b.h), u(b.d)) * 2.1;
  camera.position.set(dist * 0.75, dist * 0.55, dist * 0.85);
  controls.target.set(u(b.w) / 2, u(b.h) / 2, u(b.d) / 2);
  controls.update();
}

function resize() {
  const w = host.clientWidth || 600, h = host.clientHeight || 420;
  camera.aspect = w / h; camera.updateProjectionMatrix();
  renderer.setSize(w, h);
}

function rebuildScene() {
  [worldG, holeG, selG, visualG].forEach((g) => {
    while (g.children.length) {
      const o = g.children.pop();
      if (o.geometry) o.geometry.dispose();
      if (o.material) o.material.dispose();
    }
  });
  panelMeshes = [];
  (payload.panels || []).forEach((p) => {
    const geo = new THREE.BoxGeometry(u(p.size[0]), u(p.size[1]), u(p.size[2]));
    const mesh = new THREE.Mesh(
      geo, new THREE.MeshLambertMaterial({
        color: ROLE_COLORS[p.role] || 0xd0c8b8 }));
    mesh.position.set(u(p.pos[0]), u(p.pos[1]), u(p.pos[2]));
    mesh.userData.panel = p;
    worldG.add(mesh);
    panelMeshes.push(mesh);
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), edgeMat);
    edges.position.copy(mesh.position);
    worldG.add(edges);
    (p.holes || []).forEach((h) => {
      if (!h.world) return;
      const m = new THREE.Mesh(
        new THREE.SphereGeometry(u(3.5), 10, 8),
        new THREE.MeshBasicMaterial({ color: HOLE_COLORS[h.kind] || 0x444444 }));
      m.position.set(u(h.world[0]), u(h.world[1]), u(h.world[2]));
      holeG.add(m);
    });
  });
  highlightSelection();
  if (visualOn) drawVisualOverlay();
}

function highlightSelection() {
  const mk = (panel, color) => {
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(u(panel.size[0]) + 0.5, u(panel.size[1]) + 0.5,
                            u(panel.size[2]) + 0.5),
      new THREE.MeshBasicMaterial({
        color, transparent: true, opacity: 0.22 }));
    box.position.set(u(panel.pos[0]), u(panel.pos[1]), u(panel.pos[2]));
    selG.add(box);
  };
  if (selJoint && state) {
    const j = docJoint(selJoint);
    if (j) {
      (payload.panels || []).forEach((p) => {
        const base = (p.bid || '').split('#')[0];
        if (base === j.a?.part) mk(p, 0xd64545);
        if (base === j.b?.part) mk(p, 0x2b6cb0);
      });
    }
  } else if (selPart) {
    (payload.panels || []).forEach((p) => {
      if ((p.bid || '').split('#')[0] === selPart) mk(p, SEL_COLOR);
    });
  }
}

/* ── روکش هندسهٔ ظاهری (r75) ──────────────────────────────────────────
 * باکس‌های نگاشت‌شدهٔ SketchUp روی صحنهٔ ویرایش — حل‌کننده منبع حقیقت
 * می‌ماند؛ روکش فقط آینه است تا طراح دریفت را با چشم ببیند. */
async function loadVisualMap() {
  if (!window.__GEO_VISUAL_URL__ || visualMap !== null) return;
  const r = await api(window.__GEO_VISUAL_URL__);
  if (r.status === 200 && r.data?.ok) visualMap = r.data.visual_map;
  const btn = document.getElementById('geo-visual-toggle');
  if (btn) {
    btn.hidden = !visualMap;
    if (visualMap) {
      btn.textContent = `مدل ظاهری: ${visualOn ? 'روشن' : 'خاموش'}`;
    }
  }
}

function drawVisualOverlay() {
  (visualMap?.chain || []).forEach((c) => {
    const b = c.bbox;
    if (!b) return;
    const size = [b.hi[0] - b.lo[0], b.hi[1] - b.lo[1], b.hi[2] - b.lo[2]];
    const pos = [(b.lo[0] + b.hi[0]) / 2, (b.lo[1] + b.hi[1]) / 2,
                 (b.lo[2] + b.hi[2]) / 2];
    const bad = (c.drift?.level || 'ok') === 'bad';
    const box = new THREE.LineSegments(
      new THREE.EdgesGeometry(
        new THREE.BoxGeometry(u(size[0]), u(size[1]), u(size[2]))),
      new THREE.LineBasicMaterial({
        color: bad ? 0xc0392b : 0x27ae60 }));
    box.position.set(u(pos[0]), u(pos[1]), u(pos[2]));
    visualG.add(box);
  });
}

scene.add(new THREE.AmbientLight(0xffffff, 1.05));
const sun = new THREE.DirectionalLight(0xffffff, 0.9);
sun.position.set(30, 80, 60);
scene.add(sun);

(function loop() {
  requestAnimationFrame(loop);
  controls.update();
  renderer.render(scene, camera);
})();
window.addEventListener('resize', resize);

/* کلیک روی قطعه = انتخاب (درگ = چرخش، پس جابه‌جایی مختصر نادیده) */
let downAt = null;
renderer.domElement.addEventListener('pointerdown', (e) => {
  downAt = [e.clientX, e.clientY];
});
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) {
    return;
  }
  const rect = renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(
    ((e.clientX - rect.left) / rect.width) * 2 - 1,
    -((e.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, camera);
  const hit = ray.intersectObjects(panelMeshes, false)[0];
  if (hit) {
    const bid = hit.object.userData.panel.bid || '';
    selectPart(bid.split('#')[0]);
  }
});

/* ── درخواست‌ها ─────────────────────────────────────────────────────── */
async function api(url, body) {
  const res = await fetch(url, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : {
      'Content-Type': 'application/json', 'X-CSRFToken': csrf,
      'X-Requested-With': 'XMLHttpRequest',
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  return { status: res.status, data };
}

function showErrors(errors, tone) {
  alertEl.className = 'asu-err mb-3';
  alertEl.innerHTML = (errors || []).map((e) =>
    `<div class="${tone === 'ok' ? 'text-success' : 'text-danger'}">• ${
      e.where ? `<b dir="ltr">${e.where}</b>: ` : ''}${e.message || e}</div>`)
    .join('');
}

function updateCounts() {
  const conns = payload.connections || [];
  const okCount = conns.filter((c) => c.status?.ok !== false).length;
  const badCount = conns.length - okCount;
  const okB = document.getElementById('geo-count-ok');
  const badB = document.getElementById('geo-count-bad');
  okB.textContent = `${toFa(okCount)} اتصال سالم`;
  badB.hidden = badCount === 0;
  badB.textContent = `${toFa(badCount)} خراب`;
  const dirtyB = document.getElementById('geo-dirty');
  dirtyB.hidden = !dirty;
  const nPend = (state?.unapproved_parts?.length || 0) +
    (state?.unapproved_joints?.length || 0);
  const pendB = document.getElementById('geo-tab-pend');
  if (pendB) { pendB.hidden = nPend === 0; pendB.textContent = toFa(nPend); }
}

async function refreshEditState() {
  const r = await api(window.__GEO_EDIT_URL__);
  if (r.status !== 200 || !r.data?.ok) {
    showErrors(r.data?.errors || [
      { where: '', message: 'سند ویرایش خوانده نشد' }]);
    return;
  }
  state = r.data;
  const revB = document.getElementById('geo-rev');
  revB.textContent = `${state.shown === 'draft' ? 'پیش‌نویس' : 'تأییدشده'} #${toFa(state.revision)}`;
  renderParts();
  renderJoints();
  renderParams();
  updateCounts();
}

async function preview() {
  if (!state) return;
  const r = await api(window.__GEO_PREVIEW_URL__, { doc: state.doc });
  if (r.data?.ok) {
    payload = r.data;
    rebuildScene();
    updateCounts();
    const revB = document.getElementById('geo-rev');
    revB.textContent = `پیش‌نمایش روی بازنگری #${toFa(state.revision)}`;
    alertEl.innerHTML = '<div class="text-success small">پیش‌نمایش سالم است' +
      ' — برای اعمال، ذخیره و سپس تأیید بازنگری.</div>';
    renderJoints();   // نشانگر سالم/خراب اتصال‌ها از پیش‌نمایش تازه
  } else {
    showErrors(r.data?.errors || [{ where: '', message: 'پیش‌نمایش نشد' }]);
  }
}

function markDirty() {
  dirty = true;
  updateCounts();
  clearTimeout(previewTimer);
  previewTimer = setTimeout(preview, 1000);
}

/* ── ابزار رندر فرم ─────────────────────────────────────────────────── */
function fieldRow(label, inputHtml) {
  return `<div class="mb-2"><div class="small text-muted mb-1">${label}</div>${inputHtml}</div>`;
}
function exprInput(id, val, ph) {
  return `<input id="${id}" class="form-control form-control-sm" dir="ltr" value="${val ?? ''}" placeholder="${ph || ''}">`;
}
function selectHtml(id, opts, val) {
  return `<select id="${id}" class="form-select form-select-sm">` +
    opts.map(([v, t]) =>
      `<option value="${v}"${v === val ? ' selected' : ''}>${t}</option>`)
      .join('') + '</select>';
}

/* ── فهرست قطعه‌ها ─────────────────────────────────────────────────── */
function renderParts() {
  const pend = unapprovedIds(state.unapproved_parts);
  partsEl.innerHTML = (state.doc.parts || []).map((p) => `
    <button type="button" data-geo-part="${p.id}"
      class="list-group-item list-group-item-action d-flex align-items-center gap-2
             ${selPart === p.id ? 'active' : ''}">
      <span>${p.name || p.id}</span>
      <span class="badge bg-secondary">${p.role}</span>
      ${p.qty > 1 ? `<span class="badge bg-dark">${toFa(p.qty)}×</span>` : ''}
      ${pend.has(p.id)
        ? '<span class="badge bg-warning text-dark ms-auto">پیشنهادی <i class="bi bi-hourglass-split"></i></span>'
        : '<span class="badge bg-success ms-auto">تأییدشده</span>'}
    </button>`).join('');
  document.getElementById('geo-parts-note').textContent =
    `${toFa((state.doc.parts || []).length)} قطعه · ${toFa(pend.size)} تأییدنشده`;
  partsEl.querySelectorAll('[data-geo-part]').forEach((b) => {
    b.addEventListener('click', () => selectPart(b.dataset.geoPart));
  });
  if (pend.size) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'list-group-item list-group-item-warning small';
    btn.innerHTML = '<i class="bi bi-check2-all"></i> تأیید همهٔ قطعه‌های پیشنهادی';
    btn.addEventListener('click', () =>
      approveItems('part', [...pend]));
    partsEl.appendChild(btn);
  }
}

async function approveItems(kind, ids) {
  const r = await api(window.__GEO_APPROVE_ITEM_URL__, { kind, ids });
  if (r.data?.ok) {
    dirty = false;
    await refreshEditState();   // سند تازه (بازنگری item_ok) ملاک است
    renderPartEditor();
    renderJointEditor();
    rebuildScene();
    showErrors([{
      where: '', message: r.data.approved
        ? `${toFa(r.data.approved)} آییم تأیید شد و بازنگری #${toFa(r.data.revision)} ساخته شد — تغییرات ذخیره‌نشدهٔ سند واگذار شد.`
        : 'این شناسه‌ها در وضعیت مبهم نبودند؛ چیزی تغییر نکرد.',
    }], 'ok');
  } else {
    showErrors(r.data?.errors || [{ where: '', message: 'تأیید انجام نشد' }]);
  }
}

/* ── فهرست اتصال‌ها ────────────────────────────────────────────────── */
function renderJoints() {
  const pend = unapprovedIds(state.unapproved_joints);
  const okByBid = {};
  (payload.connections || []).forEach((c) => { okByBid[c.bid] = c.status; });
  jointsEl.innerHTML = (state.doc.joints || []).map((j) => {
    const st = okByBid[j.id];
    return `
    <button type="button" data-geo-joint="${j.id}"
      class="list-group-item list-group-item-action d-flex align-items-center gap-2
             ${selJoint === j.id ? 'active' : ''}">
      <span class="small" dir="ltr">${j.id}</span>
      <span class="small">${j.desc || j.kind}</span>
      ${st ? (st.ok
        ? '<span class="badge bg-success ms-auto">سالم</span>'
        : `<span class="badge bg-danger ms-auto">خراب ${toFa(st.dist_mm)}میلی</span>`)
        : '<span class="badge bg-light text-dark ms-auto">—</span>'}
      ${pend.has(j.id)
        ? '<span class="badge bg-warning text-dark">پیشنهادی</span>'
        : '<span class="badge bg-success">تأییدشده</span>'}
    </button>`;
  }).join('');
  document.getElementById('geo-joints-note').textContent =
    `${toFa((state.doc.joints || []).length)} اتصال · ${toFa(pend.size)} تأییدنشده`;
  jointsEl.querySelectorAll('[data-geo-joint]').forEach((b) => {
    b.addEventListener('click', () => selectJoint(b.dataset.geoJoint));
  });
  if (pend.size) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'list-group-item list-group-item-warning small';
    btn.innerHTML = '<i class="bi bi-check2-all"></i> تأیید همهٔ اتصال‌های پیشنهادی';
    btn.addEventListener('click', () => approveItems('joint', [...pend]));
    jointsEl.appendChild(btn);
  }
}

/* ── پارامترها ─────────────────────────────────────────────────────── */
function renderParams() {
  paramsEl.innerHTML = (state.doc.params || []).map((p, i) => `
    <tr>
      <td dir="ltr" class="small"><b>${p.key}</b>${p.body ? ` <span class="badge bg-secondary">${p.body}</span>` : ''}</td>
      <td class="small">${p.label || ''}</td>
      <td>${exprInput(`geo-param-${i}`, p.expr)}</td>
      <td class="small text-muted" dir="ltr">${p.min ?? ''} … ${p.max ?? ''}</td>
    </tr>`).join('');
  (state.doc.params || []).forEach((p, i) => {
    document.getElementById(`geo-param-${i}`)
      .addEventListener('input', (e) => {
        p.expr = e.target.value;
        markDirty();
      });
  });
}

/* ── ویرایش قطعه ──────────────────────────────────────────────────── */
function selectPart(id) {
  selPart = id;
  selJoint = null;
  renderParts();
  renderJoints();
  renderPartEditor();
  renderJointEditor();
  highlightSelection();
}

function renderPartEditor() {
  const p = selPart && docPart(selPart);
  if (!p) {
    partEdEl.innerHTML = '<div class="small text-muted">قطعه‌ای از صحنه یا فهرست انتخاب کنید</div>';
    return;
  }
  const pend = unapprovedIds(state.unapproved_parts).has(p.id);
  const a = p.anchor || {};
  const o = p.orient || {};
  partEdEl.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-2">
      <span class="badge bg-secondary" dir="ltr">${p.id}</span>
      ${pend ? '<span class="badge bg-warning text-dark">پیشنهادی (مبهم)</span>'
             : '<span class="badge bg-success">تأییدشده</span>'}
      ${pend ? `<button type="button" id="geo-part-ok" class="btn btn-sm btn-outline-success ms-auto">تأیید این قطعه</button>` : ''}
    </div>
    ${fieldRow('نام نمایشی', `<input id="geo-p-name" class="form-control form-control-sm" value="${p.name || ''}">`)}
    ${fieldRow('تعداد نمونه (qty)', `<input id="geo-p-qty" type="number" min="1" max="300" class="form-control form-control-sm" dir="ltr" value="${p.qty || 1}">`)}
    ${fieldRow('نوع لنگر', selectHtml('geo-p-kind',
      [['side', 'side — چسبیده به وادار'], ['plane', 'plane — صفحهٔ آزاد'],
       ['joint', 'joint — روی اتصال'], ['front', 'front — روی درس'],
       ['absolute', 'absolute — مختصات مطلق'], ['loose', 'loose — کنار بدنه']],
      a.kind))}
    <div id="geo-p-anchor-extra"></div>
    ${fieldRow('جهت: محور u', selectHtml('geo-p-u', AXIS_OPTS, vecKey(o.u)))}
    ${fieldRow('جهت: محور v', selectHtml('geo-p-v', AXIS_OPTS, vecKey(o.v)))}
    ${fieldRow('جهت: نرمال صورت ۶', selectHtml('geo-p-n6', AXIS_OPTS, vecKey(o.n6)))}
    <div id="geo-p-orient-hint" class="small text-danger"></div>`;

  const extra = partEdEl.querySelector('#geo-p-anchor-extra');
  const renderAnchor = () => {
    const kind = document.getElementById('geo-p-kind').value;
    let html = '';
    const pos = a.pos || {};
    if (kind === 'side') {
      html = fieldRow('سمت', selectHtml('geo-p-side',
        [['left', 'وادار چپ'], ['right', 'وادار راست']], a.side));
    } else if (['plane', 'front', 'absolute'].includes(kind)) {
      html = fieldRow('مکان x (عبارت)', exprInput('geo-p-x', pos.x))
        + fieldRow('مکان y (عبارت)', exprInput('geo-p-y', pos.y))
        + fieldRow('مکان z (عبارت)', exprInput('geo-p-z', pos.z));
    } else if (kind === 'joint') {
      html = fieldRow('اتصال مرجع', selectHtml('geo-p-jid',
        (state.doc.joints || []).map((j) => [j.id, j.id]), a.joint?.id))
        + fieldRow('محور از اتصال', selectHtml('geo-p-jaxis',
          [['x', 'x'], ['y', 'y'], ['z', 'z']], a.joint?.axis))
        + fieldRow('مکان x (عبارت)', exprInput('geo-p-x', pos.x))
        + fieldRow('مکان z (عبارت)', exprInput('geo-p-z', pos.z));
    }
    extra.innerHTML = html;
    wireAnchorInputs();
  };
  const wireAnchorInputs = () => {
    const kind = document.getElementById('geo-p-kind').value;
    const bindExpr = (sel, axis) => {
      const el = document.getElementById(sel);
      if (!el) return;
      el.addEventListener('input', () => {
        a.pos = a.pos || {};
        a.pos[axis] = el.value;
        p.anchor = a;
        markDirty();
      });
    };
    bindExpr('geo-p-x', 'x');
    bindExpr('geo-p-y', 'y');
    bindExpr('geo-p-z', 'z');
    const sideEl = document.getElementById('geo-p-side');
    if (sideEl) sideEl.addEventListener('change', () => {
      a.side = sideEl.value; p.anchor = a; markDirty();
    });
    const jidEl = document.getElementById('geo-p-jid');
    if (jidEl) jidEl.addEventListener('change', () => {
      a.joint = a.joint || {}; a.joint.id = jidEl.value; p.anchor = a; markDirty();
    });
    const jaxEl = document.getElementById('geo-p-jaxis');
    if (jaxEl) jaxEl.addEventListener('change', () => {
      a.joint = a.joint || {}; a.joint.axis = jaxEl.value; p.anchor = a; markDirty();
    });
  };
  document.getElementById('geo-p-kind').addEventListener('change', (e) => {
    a.kind = e.target.value;
    p.anchor = a;
    markDirty();
    renderAnchor();
  });
  renderAnchor();

  document.getElementById('geo-p-name').addEventListener('input', (e) => {
    p.name = e.target.value; markDirty();
  });
  document.getElementById('geo-p-qty').addEventListener('input', (e) => {
    p.qty = Math.max(1, parseInt(e.target.value || '1', 10));
    markDirty();
  });
  const bindAxis = (sel, key) => {
    document.getElementById(sel).addEventListener('change', (e) => {
      const v = e.target.value;
      if (v) { p.orient = p.orient || {}; p.orient[key] = AXES[v]; }
      else if (p.orient) { delete p.orient[key]; }
      checkOrtho(p);
      markDirty();
    });
  };
  bindAxis('geo-p-u', 'u');
  bindAxis('geo-p-v', 'v');
  bindAxis('geo-p-n6', 'n6');
  const okBtn = document.getElementById('geo-part-ok');
  if (okBtn) okBtn.addEventListener('click', () => approveItems('part', [p.id]));
  checkOrtho(p);
}

function checkOrtho(p) {
  const hint = document.getElementById('geo-p-orient-hint');
  if (!hint || !p.orient) return;
  const dot = (a, b) => (a || []).reduce((s, v, i) => s + v * (b || [])[i], 0);
  const bad = (p.orient.u && p.orient.v && dot(p.orient.u, p.orient.v) !== 0) ||
    (p.orient.u && p.orient.n6 && dot(p.orient.u, p.orient.n6) !== 0) ||
    (p.orient.v && p.orient.n6 && dot(p.orient.v, p.orient.n6) !== 0);
  hint.textContent = bad
    ? 'محورها عمود بر هم نیستند — پیش‌نمایش خطای اسکیما می‌دهد.'
    : '';
}

/* ── ویرایش اتصال ─────────────────────────────────────────────────── */
function selectJoint(id) {
  selJoint = id;
  selPart = null;
  renderParts();
  renderJoints();
  renderPartEditor();
  renderJointEditor();
  highlightSelection();
}

function holeOptionText(h) {
  return `${h.k} · ${h.kind} صورت ${h.face} · x=${h.x} y=${h.y}`;
}

function renderJointEditor() {
  const j = selJoint && docJoint(selJoint);
  if (!j) {
    jointEdEl.innerHTML = '<div class="small text-muted">اتصالی از فهرست انتخاب کنید</div>';
    return;
  }
  const pend = unapprovedIds(state.unapproved_joints).has(j.id);
  const partOpts = (state.doc.parts || []).map((p) => [p.id, `${p.name} (${p.id})`]);
  jointEdEl.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-2">
      <span class="badge bg-secondary" dir="ltr">${j.id}</span>
      ${pend ? '<span class="badge bg-warning text-dark">پیشنهادی (تشخیص خودکار)</span>'
             : '<span class="badge bg-success">تأییدشده</span>'}
      ${pend ? `<button type="button" id="geo-joint-ok" class="btn btn-sm btn-outline-success ms-auto">تأیید این اتصال</button>` : ''}
    </div>
    ${fieldRow('نوع اتصال', selectHtml('geo-j-kind',
      [['confirmat', 'کنفرمات'], ['edge', 'کمانه/لبه'], ['pin', 'سوزن/پین']],
      j.kind || 'confirmat'))}
    <div class="row g-2">
      <div class="col-6">${fieldRow('قطعهٔ A', selectHtml('geo-j-pa', partOpts, j.a?.part))}</div>
      <div class="col-6">${fieldRow('سوراخ A (شناسهٔ پایدار)', selectHtml('geo-j-ha', [], j.a?.hole))}</div>
      <div class="col-6">${fieldRow('قطعهٔ B', selectHtml('geo-j-pb', partOpts, j.b?.part))}</div>
      <div class="col-6">${fieldRow('سوراخ B (شناسهٔ پایدار)', selectHtml('geo-j-hb', [], j.b?.hole))}</div>
    </div>
    ${fieldRow('عبارت مختصات مشترک (coord)', exprInput('geo-j-coord', j.coord?.expr))}
    ${fieldRow('محور (اختیاری)', selectHtml('geo-j-axis',
      [['', '—'], ['x', 'x'], ['y', 'y'], ['z', 'z']], j.axis || ''))}`;

  const fillHoles = (selId, partSelId, desired) => {
    const sel = document.getElementById(selId);
    const part = docPart(document.getElementById(partSelId).value);
    const holes = (part?.holes || []).map((h) => [h.k, holeOptionText(h)]);
    const cur = desired ?? sel.value;
    sel.innerHTML = holes.map(([v, t]) =>
      `<option value="${v}">${t}</option>`).join('');
    if (holes.some(([v]) => v === cur)) sel.value = cur;
  };
  fillHoles('geo-j-ha', 'geo-j-pa', j.a?.hole);
  fillHoles('geo-j-hb', 'geo-j-pb', j.b?.hole);

  const wireSide = (pSel, hSel, side) => {
    document.getElementById(pSel).addEventListener('change', (e) => {
      j[side].part = e.target.value;
      j[side].hole = null;
      markDirty();
      fillHoles(hSel, pSel, null);
    });
    document.getElementById(hSel).addEventListener('change', (e) => {
      j[side].hole = e.target.value;
      markDirty();
    });
  };
  wireSide('geo-j-pa', 'geo-j-ha', 'a');
  wireSide('geo-j-pb', 'geo-j-hb', 'b');
  document.getElementById('geo-j-kind').addEventListener('change', (e) => {
    j.kind = e.target.value; markDirty();
  });
  document.getElementById('geo-j-coord').addEventListener('input', (e) => {
    j.coord = j.coord || {}; j.coord.expr = e.target.value; markDirty();
  });
  document.getElementById('geo-j-axis').addEventListener('change', (e) => {
    if (e.target.value) j.axis = e.target.value;
    else delete j.axis;
    markDirty();
  });
  const okBtn = document.getElementById('geo-joint-ok');
  if (okBtn) okBtn.addEventListener('click', () => approveItems('joint', [j.id]));
}

/* ── دکمه‌های عمل ──────────────────────────────────────────────────── */
document.getElementById('geo-preview-btn').addEventListener('click', preview);

document.getElementById('geo-save-btn').addEventListener('click', async () => {
  if (!state) return;
  const r = await api(window.__GEO_SAVE_URL__, { doc: state.doc });
  if (r.data?.ok) {
    const errs = r.data.schema_errors || [];
    showErrors([
      { where: '', message: errs.length
        ? `بازنگری #${toFa(r.data.revision)} ذخیره شد اما خطای اسکیما دارد — پیش از تأیید اصلاح کنید. صفحه بازتولید می‌شود…`
        : `بازنگری #${toFa(r.data.revision)} ذخیره شد (پیش‌نویس) — نسخهٔ تأییدشده تغییر نکرد. صفحه بازتولید می‌شود…` },
      ...errs,
    ], errs.length ? undefined : 'ok');
    setTimeout(() => window.location.reload(), 1400);
  } else {
    showErrors(r.data?.errors || [{ where: '', message: 'ذخیره انجام نشد' }]);
  }
});

document.getElementById('geo-approve-btn').addEventListener('click', async () => {
  const res = await fetch(window.__GEO_APPROVE_REV_URL__, {
    method: 'POST',
    headers: { 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' },
  });
  window.location.reload();   // پیام موفقیت/خطا از messages جانگو دیده می‌شود
  void res;
});

document.getElementById('geo-reset-btn').addEventListener('click', async () => {
  dirty = false;
  selPart = null;
  selJoint = null;
  payload = INITIAL_PAYLOAD;
  await refreshEditState();
  renderPartEditor();
  renderJointEditor();
  rebuildScene();
  frameCamera();
  alertEl.innerHTML = '<div class="text-secondary small">تغییرات ذخیره‌نشده واگذار شد — سند سرور ملاک است.</div>';
});

/* ── شروع ──────────────────────────────────────────────────────────── */
window.__geoEditor = { state: () => state, visualCount: () => visualG.children.length };
(async () => {
  rebuildScene();
  frameCamera();
  resize();
  await refreshEditState();
  // r75: روکش مدل ظاهری — دکمهٔ دوحالته در سربرگ صحنه
  const head = host.closest('.card')?.querySelector('.card-header .ms-auto');
  if (head) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'geo-visual-toggle';
    btn.className = 'btn btn-sm btn-outline-light';
    btn.hidden = true;
    btn.textContent = 'مدل ظاهری: خاموش';
    btn.addEventListener('click', () => {
      visualOn = !visualOn;
      btn.textContent = `مدل ظاهری: ${visualOn ? 'روشن' : 'خاموش'}`;
      rebuildScene();
    });
    head.appendChild(btn);
  }
  await loadVisualMap();
})();
