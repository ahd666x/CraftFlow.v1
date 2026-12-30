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
let state = null;          // {doc, shown, revision, unapproved_parts, unapproved_joints, unapproved_holes}
let payload = INITIAL_PAYLOAD;   // پیلود جاری صحنه (آرشیو/بازنگری یا پیش‌نمایش)
let selPart = null;         // شناسهٔ قطعهٔ انتخاب‌شده (doc)
let selJoint = null;        // شناسهٔ اتصال انتخاب‌شده (doc)
let dirty = false;
let previewTimer = null;
let baselineDoc = null;      // سند سرور (مبنای تشخیص پارامتر ویرایش‌شده — §۹)
let lastPreview = null;     // آخرین نتیجهٔ solve (نوار وضعیت)
let lastErrors = [];        // آخرین خطاهای اسکیما/solve — هایلایت فیلد (§۷)
/* فیلتر پنل قطعات (§۹): جست‌وجو + نقش + وضعیت */
const partsFilter = { q: '', role: '', status: '' };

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
    mesh.userData.edgeRef = edges;   // درگ §۸: لبه‌ها مش را دنبال می‌کنند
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
    const bad = (c.drift?.level || 'ok') === 'bad';
    // r88 (ایراد ۵ بازبینی): اگر وایرفریم واقعی ذخیره شده، شکلِ خودِ
    // خروجی SketchUp کشیده می‌شود (رئوس/یال‌ها در mm)؛ وگرنه باکس مرزی
    // (مؤلفهٔ بزرگ‌تر از سقف یا رمزگشایی‌نشده).
    if (c.wire?.v?.length && c.wire?.e?.length) {
      const { v, e } = c.wire;
      const pts = new Float32Array(e.length * 6);
      let k = 0;
      for (const [i, j] of e) {
        pts[k++] = u(v[i][0]); pts[k++] = u(v[i][1]); pts[k++] = u(v[i][2]);
        pts[k++] = u(v[j][0]); pts[k++] = u(v[j][1]); pts[k++] = u(v[j][2]);
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position',
        new THREE.BufferAttribute(pts, 3));
      visualG.add(new THREE.LineSegments(geo, new THREE.LineBasicMaterial({
        color: bad ? 0xc0392b : 0x27ae60 })));
      return;
    }
    const b = c.bbox;
    if (!b) return;
    const size = [b.hi[0] - b.lo[0], b.hi[1] - b.lo[1], b.hi[2] - b.lo[2]];
    const pos = [(b.lo[0] + b.hi[0]) / 2, (b.lo[1] + b.hi[1]) / 2,
                 (b.lo[2] + b.hi[2]) / 2];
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

/* ── جابه‌جایی مستقیم قطعه در صحنه (§۸) ────────────────────────────────
 * درگ روی قطعهٔ «انتخاب‌شده» = جابه‌جایی (نتیجه در سند هندسی ذخیره
 * می‌شود)؛ درگ روی بقیهٔ صحنه = چرخش دوربین (OrbitControls).
 * جابه‌جایی به‌محض رهاشدن روی anchor.pos عددی نوشته می‌شود و پیش‌نمایش
 * solve همان اعتبارسنجی تأیید را می‌پاید — نمایش و تولید یک منبع.
 * قواعد لنگر حفظ می‌شوند: محورِ هم‌راستا با اتصال/وادار فقط با تغییر
 * قاعده جابه‌جا می‌شود (هشدار صادقانه در geo-alert). */
const DRAG_AXES = {
  absolute: ['x', 'y', 'z'],
  plane: ['x', 'y', 'z'],
  front: ['x', 'y', 'z'],
  joint: ['x', 'z'],          // محورِ اتصال از coord می‌آید
  side: [],                   // x از وادار می‌آید
  loose: [],                   // کنار بدنه می‌نشیند
};
let downAt = null;
let dragPart = null;      // {pid, plane, startPt, startCenter, moved, axes, lockedAxes}

function _rayFromEvent(e) {
  const rect = renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(
    ((e.clientX - rect.left) / rect.width) * 2 - 1,
    -((e.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, camera);
  return { ray, rect };
}

renderer.domElement.addEventListener('pointerdown', (e) => {
  downAt = [e.clientX, e.clientY];
  if (!state || !selPart) return;
  const { ray } = _rayFromEvent(e);
  const hit = ray.intersectObjects(panelMeshes, false)[0];
  if (!hit) return;
  const pid = (hit.object.userData.panel.bid || '').split('#')[0];
  if (pid !== selPart) return;                       // فقط قطعهٔ انتخابی
  const docP = docPart(pid);
  if (!docP) return;
  const kind = (docP.anchor || {}).kind;
  const axes = DRAG_AXES[kind] || [];
  if (!axes.length) {
    alertEl.innerHTML = `<div class="small text-warning-emphasis">جابه‌جایی دستی این قطعه ممکن نیست — موقعیتش از قاعدهٔ لنگر «${kind}» می‌آید (side از وادار، loose کنار بدنه). برای جابه‌جایی آزاد، نوع لنگر را plane یا absolute کنید.</div>`;
    return;
  }
  const multi = (payload.panels || []).filter(
    (pn) => (pn.bid || '').split('#')[0] === pid).length > 1;
  if (multi) {
    alertEl.innerHTML = '<div class="small text-warning-emphasis">این قطعه چند نمونه دارد؛ نمونه‌ها از عبارتِ لنگر (با i/n) جابه‌جا می‌شوند — ویرایش عبارتی از فرم قطعه.</div>';
    return;
  }
  const center = new THREE.Vector3(
    hit.object.position.x, hit.object.position.y, hit.object.position.z);
  const camDir = new THREE.Vector3();
  camera.getWorldDirection(camDir);
  const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(camDir, center);
  dragPart = {
    pid, plane, startPt: hit.point.clone(), startCenter: center,
    moved: false, axes,
    lockedAxes: ['x', 'y', 'z'].filter((a) => !axes.includes(a)),
  };
  controls.enabled = false;                       // درگ قطعه ≠ چرخش صحنه
  renderer.domElement.style.cursor = 'move';
});

renderer.domElement.addEventListener('pointermove', (e) => {
  if (!dragPart) return;
  const { ray } = _rayFromEvent(e);
  const pt = new THREE.Vector3();
  if (!ray.ray.intersectPlane(dragPart.plane, pt)) return;
  const delta = pt.sub(dragPart.startPt);
  const nc = dragPart.startCenter.clone().add(delta);
  nc.set(Math.round(nc.x), Math.round(nc.y), Math.round(nc.z));   // گام ۱mm
  dragPart.newCenter = nc;
  // بازخورد بصری زنده: مش و لبه‌های همان قطعه (پیش‌نمایش solve پس از رها)
  panelMeshes.forEach((mesh) => {
    const pn = mesh.userData.panel;
    if (!pn || (pn.bid || '').split('#')[0] !== dragPart.pid) return;
    mesh.position.set(u(nc.x), u(nc.y), u(nc.z));
    if (mesh.userData.edgeRef) mesh.userData.edgeRef.position.copy(mesh.position);
  });
  dragPart.moved = true;
});

renderer.domElement.addEventListener('pointerup', (e) => {
  const wasDragging = !!dragPart;
  const dp = dragPart;
  dragPart = null;
  renderer.domElement.style.cursor = '';
  if (wasDragging) {
    controls.enabled = true;
    if (dp?.moved && dp.newCenter && dp.pid) {
      _writeDragToDoc(dp);
    }
    return;                       // درگِ جابه‌جایی = انتخاب جدید نیست
  }
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) {
    return;
  }
  const { ray } = _rayFromEvent(e);
  const hit = ray.intersectObjects(panelMeshes, false)[0];
  if (hit) {
    const bid = hit.object.userData.panel.bid || '';
    selectPart(bid.split('#')[0]);
  }
});

/* نتیجهٔ درگ روی سند هندسی نوشته می‌شود (§۸: «نه صرفاً مدل نمایشی») —
   محورهای قاعده‌مند (اتصال/وادار) دست‌نخورده می‌مانند و هشدار می‌گیرند. */
function _writeDragToDoc(dp) {
  const docP = docPart(dp.pid);
  if (!docP) return;
  docP.anchor = docP.anchor || {};
  docP.anchor.pos = docP.anchor.pos || {};
  const lockedMoved = [];
  for (const ax of ['x', 'y', 'z']) {
    if (dp.axes.includes(ax)) {
      docP.anchor.pos[ax] = dp.newCenter.getComponent('xyz'.indexOf(ax));
    } else {
      const d = Math.abs(dp.newCenter.getComponent('xyz'.indexOf(ax))
        - dp.startCenter.getComponent('xyz'.indexOf(ax)));
      if (d > 1) lockedMoved.push(ax);
    }
  }
  const c = dp.newCenter;
  alertEl.innerHTML = `<div class="text-success small">قطعهٔ «${docP.name || docP.id}» به
    (${toFa(c.x)}، ${toFa(c.y)}، ${toFa(c.z)}) جابه‌جا شد — پیش‌نمایش solve در حال اجراست؛
    ذخیره فقط با «ذخیره به‌عنوان بازنگری».</div>`
    + (lockedMoved.length
      ? `<div class="small text-warning-emphasis">محور ${lockedMoved.join('، ')} از قاعدهٔ لنگر می‌آید و جابه‌جایی‌اش اعمال نشد.</div>`
      : '');
  markDirty();
}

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
    (state?.unapproved_joints?.length || 0) +
    (state?.unapproved_holes?.length || 0);
  const pendB = document.getElementById('geo-tab-pend');
  if (pendB) { pendB.hidden = nPend === 0; pendB.textContent = toFa(nPend); }
  updateStatusBar();
}

/* ── نوار وضعیت (§۹): انتخاب/solve/revision/انتشار/مبهم/dirty ────── */
function updateStatusBar() {
  const set = (id, text, tone) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (text !== null) { el.textContent = text; el.hidden = false; }
    else el.hidden = true;
    if (tone) { el.className = `badge ${tone}`; }
  };
  // انتخاب فعلی: قطعه یا اتصال
  const selName = selPart
    ? (docPart(selPart)?.name || selPart)
    : (selJoint ? `اتصال ${selJoint}` : null);
  set('geo-sb-select', selName ? `انتخاب: ${selName}` : '—',
      selName ? 'bg-light text-dark' : 'bg-light text-muted');
  // بازنگری مبنای ویرایش
  set('geo-sb-rev', state
    ? `${state.shown === 'draft' ? 'پیش‌نویس' : 'تأییدشده'} #${toFa(state.revision)}`
    : '—', 'bg-light text-dark');
  // وضعیت آخرین solve
  const solved = lastPreview;
  if (!solved) {
    set('geo-sb-solve', 'حل نشده', 'bg-secondary');
  } else if (solved.ok) {
    const nWarn = (solved.warnings || []).length;
    set('geo-sb-solve', `solve سالم${nWarn ? ` · ${toFa(nWarn)} هشدار` : ''}`,
        nWarn ? 'bg-warning text-dark' : 'bg-success');
  } else {
    set('geo-sb-solve',
        `solve خطادار · ${toFa((solved.errors || []).length)} خطا`, 'bg-danger');
  }
  // آیتم‌های مبهم (r83: سوراخ‌ها هم آیتم‌اند)
  const nPend = ((state?.doc?.parts || []).filter((p) => p.status !== 'approved')).length +
    ((state?.doc?.joints || []).filter((j) => j.status !== 'approved')).length +
    ((state?.doc?.parts || []).reduce(
      (n, p) => n + (p.holes || []).filter((h) => h.status !== 'approved').length, 0));
  set('geo-sb-pending', nPend ? `${toFa(nPend)} آیتم مبهم` : null,
      'bg-warning text-dark');
  // پارامترهای ویرایش‌شدهٔ ذخیره‌نشده
  const nChanged = changedParams().length;
  set('geo-sb-params', nChanged ? `${toFa(nChanged)} پارامتر ویرایش‌شده` : null,
      'bg-warning text-dark');
  set('geo-sb-dirty', dirty ? 'تغییرات ذخیره‌نشده' : null, 'bg-info text-dark');
  // وضعیت انتشار — نسخهٔ پین‌شده (r83): تأیید نسخهٔ جدید نمایش را عوض نمی‌کند
  const pub = window.__GEO_PUB_STATE__ === true;
  const pubRev = window.__GEO_PUB_REV__ || null;
  set('geo-sb-pub',
      pub && pubRev ? `فروشگاه: بازنگری #${toFa(pubRev)} منتشرشده`
      : (pub ? 'فروشگاه: نمایش فعال (بدون نسخهٔ پین‌شده)'
             : 'فروشگاه: خارج از نمایش'),
      pub && pubRev ? 'bg-success' : 'bg-warning text-dark');
}

/* پارامترهای ویرایش‌شدهٔ ذخیره‌نشده (§۹: «کدام پارامتر تغییر کرده؟») */
function changedParams() {
  if (!state || !baselineDoc) return [];
  const base = new Map((baselineDoc.params || []).map((p) => [p.key, p]));
  const out = [];
  for (const p of state.doc.params || []) {
    const b = base.get(p.key);
    if (!b) { out.push(p.key); continue; }   // پارامتر تازه = تغییر
    for (const f of ['label', 'expr', 'min', 'max', 'step', 'unit',
                     'visible', 'body', 'count']) {
      if (JSON.stringify(b[f]) !== JSON.stringify(p[f])) { out.push(p.key); break; }
    }
  }
  return out;
}

async function refreshEditState() {
  const r = await api(window.__GEO_EDIT_URL__);
  if (r.status !== 200 || !r.data?.ok) {
    showErrors(r.data?.errors || [
      { where: '', message: 'سند ویرایش خوانده نشد' }]);
    return;
  }
  state = r.data;
  baselineDoc = JSON.parse(JSON.stringify(state.doc));   // مبنای مقایسه
  lastErrors = state.schema_errors || [];
  const revB = document.getElementById('geo-rev');
  revB.textContent = `${state.shown === 'draft' ? 'پیش‌نویس' : 'تأییدشده'} #${toFa(state.revision)}`;
  _syncRoleFilterOptions();
  renderParts();
  renderJoints();
  renderParams();
  updateCounts();
}

/* هایلایت خطای فیلد (§۷): «نمایش خطا در همان پارامتر یا قطعه» —
   خطاهای اسکیما/solve با where روی همان فیلد (data-err-where) می‌نشینند؛
   بدون رندر مجدد (تمرکز تایپ نمی‌پرد). */
function applyErrorHighlights() {
  const byWhere = new Map();
  for (const e of lastErrors) {
    const w = (e?.where || '').trim();
    if (!w) continue;
    byWhere.set(w, [...(byWhere.get(w) || []), e.message || '']);
  }
  document.querySelectorAll('[data-err-where]').forEach((el) => {
    const w = el.dataset.errWhere;
    const msgs = byWhere.get(w) || byWhere.get(w.replace(/\.\w+$/, '')) || [];
    el.classList.toggle('is-invalid', msgs.length > 0);
    if (msgs.length) el.title = msgs.join('؛ ');
    else if (el.dataset.hf === '__k') {
      el.title = 'شناسهٔ پایدار سوراخ — تغییر کنترل‌شده با به‌روزرسانی ارجاع‌های اتصال';
    } else el.removeAttribute('title');
  });
  // ردیف پارامتر دارای خطا هم کهربایی می‌شود
  document.querySelectorAll('tr[data-geo-param]').forEach((tr) => {
    const hasErr = !!tr.querySelector('.is-invalid');
    tr.classList.toggle('geo-param-changed', hasErr
      || tr.classList.contains('geo-param-changed'));
  });
}

async function preview() {
  if (!state) return;
  const r = await api(window.__GEO_PREVIEW_URL__, { doc: state.doc });
  if (r.data?.ok) {
    payload = r.data;
    lastPreview = { ok: true, warnings: r.data.warnings,
                    errors: r.data.report?.errors || [] };
    rebuildScene();
    updateCounts();
    const revB = document.getElementById('geo-rev');
    revB.textContent = `پیش‌نمایش روی بازنگری #${toFa(state.revision)}`;
    // §۷: هشدارهای solve (از جمله بررسی کمینه/بیشینهٔ ابعاد بدنه) — از
    // خروجی واقعی موتور، نه محاسبهٔ مستقل مرورگر
    const warns = (r.data.warnings || []).slice(0, 5);
    alertEl.innerHTML = '<div class="text-success small">پیش‌نمایش سالم است' +
      ' — برای اعمال، ذخیره و سپس تأیید بازنگری.</div>' +
      (warns.length ? '<div class="small text-warning-emphasis">هشدارها:' +
        warns.map((w) => `<div>• ${w}</div>`).join('') + '</div>' : '');
    renderJoints();   // نشانگر سالم/خراب اتصال‌ها از پیش‌نمایش تازه
    lastErrors = [];              // حل سالم — هایلایت خطاها پاک می‌شود
    applyErrorHighlights();
  } else {
    lastPreview = { ok: false, errors: r.data?.errors || [] };
    lastErrors = r.data?.errors || [];
    showErrors(lastErrors);
    applyErrorHighlights();     // §۷: خطا روی همان فیلد
    updateCounts();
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
/* ورودی مختصات لنگر با شناسهٔ خطا (§۷) */
function _posInput(axis, val, pid) {
  return `<input id="geo-p-${axis}" class="form-control form-control-sm" dir="ltr"
          value="${val ?? ''}" data-err-where="parts[${pid}].anchor.pos.${axis}">`;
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

/* ── فهرست قطعه‌ها (§۹: جست‌وجو + فیلتر نقش/وضعیت) ────────────────── */
function _filteredParts() {
  const q = partsFilter.q.trim();
  return (state.doc.parts || []).filter((p) => {
    if (q && !(`${p.name || ''} ${p.id} ${p.role}`.toLowerCase()
        .includes(q.toLowerCase()))) return false;
    if (partsFilter.role && p.role !== partsFilter.role) return false;
    const approved = p.status === 'approved';
    if (partsFilter.status === 'pending' && approved) return false;
    if (partsFilter.status === 'approved' && !approved) return false;
    return true;
  });
}

function _syncRoleFilterOptions() {
  const sel = document.getElementById('geo-parts-role');
  if (!sel || !state) return;
  const roles = [...new Set((state.doc.parts || []).map((p) => p.role))].sort();
  const cur = partsFilter.role;
  sel.innerHTML = '<option value="">همهٔ نقش‌ها</option>' +
    roles.map((r) => `<option value="${r}">${r}</option>`).join('');
  if (cur && roles.includes(cur)) sel.value = cur;
  else partsFilter.role = sel.value = '';
}

function renderParts() {
  const pend = unapprovedIds(state.unapproved_parts);
  const shown = _filteredParts();
  partsEl.innerHTML = shown.map((p) => `
    <button type="button" data-geo-part="${p.id}"
      class="list-group-item list-group-item-action d-flex align-items-center gap-2
             ${selPart === p.id ? 'active' : ''}">
      <span>${p.name || p.id}</span>
      <span class="badge bg-secondary">${p.role}</span>
      ${p.qty > 1 ? `<span class="badge bg-dark">${toFa(p.qty)}×</span>` : ''}
      ${(p.holes || []).length
        ? `<span class="badge bg-light text-dark">${toFa((p.holes || []).length)} سوراخ</span>` : ''}
      ${pend.has(p.id)
        ? '<span class="badge bg-warning text-dark ms-auto">پیشنهادی <i class="bi bi-hourglass-split"></i></span>'
        : '<span class="badge bg-success ms-auto">تأییدشده</span>'}
    </button>`).join('')
    || '<div class="p-3 small text-muted">قطعه‌ای با این فیلترها نیست</div>';
  document.getElementById('geo-parts-note').textContent =
    `${toFa(shown.length)} از ${toFa((state.doc.parts || []).length)} قطعه · ${toFa(pend.size)} تأییدنشده`;
  partsEl.querySelectorAll('[data-geo-part]').forEach((b) => {
    b.addEventListener('click', () => selectPart(b.dataset.geoPart));
  });
  if (pend.size && partsFilter.status !== 'approved') {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'list-group-item list-group-item-warning small';
    btn.innerHTML = '<i class="bi bi-check2-all"></i> تأیید همهٔ قطعه‌های پیشنهادی';
    btn.addEventListener('click', () =>
      approveItems('part', [...pend]));
    partsEl.appendChild(btn);
  }
}

function wirePartsFilter() {
  const q = document.getElementById('geo-parts-search');
  const role = document.getElementById('geo-parts-role');
  const status = document.getElementById('geo-parts-status');
  if (!q || !role || !status) return;
  q.addEventListener('input', () => {
    partsFilter.q = q.value;
    renderParts();
  });
  role.addEventListener('change', () => {
    partsFilter.role = role.value;
    renderParts();
  });
  status.addEventListener('change', () => {
    partsFilter.status = status.value;
    renderParts();
  });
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
        ? `${toFa(r.data.approved)} آیتم تأیید شد و بازنگری #${toFa(r.data.revision)} ساخته شد — تغییرات ذخیره‌نشدهٔ سند واگذار شد.`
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
  const addBtn = document.createElement('button');
  addBtn.type = 'button';
  addBtn.className = 'list-group-item list-group-item-action small text-primary';
  addBtn.innerHTML = '<i class="bi bi-plus-lg"></i> اتصال جدید';
  addBtn.addEventListener('click', createJoint);
  jointsEl.appendChild(addBtn);
}

function createJoint() {
  const joints = state.doc.joints = state.doc.joints || [];
  let n = 1;
  while (joints.some((j) => j.id === `j_new_${n}`)) n++;
  const firstTwo = (state.doc.parts || []).slice(0, 2);
  const j = {
    id: `j_new_${n}`, kind: 'confirmat',
    desc: 'اتصال تازه', status: 'proposed', origin: 'manual',
    a: { part: firstTwo[0]?.id || '', hole: null },
    b: { part: firstTwo[1]?.id || '', hole: null },
    coord: { expr: 0 },
  };
  joints.push(j);
  renderJoints();
  selectJoint(j.id);
  markDirty();
}

/* ── پارامترها (§۷ مأموریت) — ویرایش کامل، نه فقط عبارت ────────────── */
const PARAM_ROLES_FA = {
  '': '—',
  W: 'بدنه: پهنا (W)',
  H: 'بدنه: ارتفاع (H)',
  D: 'بدنه: عمق (D)',
};
const UNITS = [['', 'بدون واحد'], ['mm', 'میلی‌متر'], ['cm', 'سانتی‌متر']];

function _numOrStr(v) {
  const s = String(v ?? '').trim();
  if (s === '') return '';
  const n = Number(s);
  return isNaN(n) ? s : n;
}

function renderParams() {
  const params = state.doc.params || [];
  const changed = new Set(changedParams());
  // §۹: گروه‌بندی — پارامترهای بدنه (W/H/D) جدا از وابسته‌ها
  const groupRow = (title) => `
    <tr class="geo-param-group"><td colspan="11">${title}</td></tr>`;
  const rowOf = (p, i) => `
    <tr data-geo-param="${i}" ${changed.has(p.key) ? 'class="geo-param-changed"' : ''}>
      <td>${changed.has(p.key)
        ? '<span class="geo-param-changed-mark" title="ویرایش‌شدهٔ ذخیره‌نشده">● </span>' : ''
        }<input class="form-control form-control-sm" dir="ltr" style="min-width:86px"
                 data-pf="key" value="${p.key ?? ''}"
                 data-err-where="params[${p.key}].key"></td>
      <td><input class="form-control form-control-sm" style="min-width:96px"
                 data-pf="label" value="${p.label ?? ''}"></td>
      <td><input class="form-control form-control-sm" dir="ltr" style="min-width:92px"
                 data-pf="expr" value="${p.expr ?? ''}"
                 data-err-where="params[${p.key}].expr"></td>
      <td><input class="form-control form-control-sm" dir="ltr" style="min-width:80px"
                 data-pf="min" value="${p.min ?? ''}"
                 data-err-where="params[${p.key}].min"></td>
      <td><input class="form-control form-control-sm" dir="ltr" style="min-width:80px"
                 data-pf="max" value="${p.max ?? ''}"
                 data-err-where="params[${p.key}].max"></td>
      <td><input class="form-control form-control-sm" dir="ltr" style="min-width:58px"
                 data-pf="step" value="${p.step ?? 1}"></td>
      <td>${selectHtml(`geo-param-unit-${i}`, UNITS, p.unit || '')}</td>
      <td class="text-center"><input type="checkbox" class="form-check-input"
                 title="نمایش این پارامتر به مشتری در فروشگاه"
                 data-pf="visible" ${p.visible !== false ? 'checked' : ''}></td>
      <td>${selectHtml(`geo-param-body-${i}`, Object.entries(PARAM_ROLES_FA), p.body || '')}</td>
      <td class="text-center"><input type="checkbox" class="form-check-input"
                 title="پارامتر شمارشی (مثل تعداد طبقه)"
                 data-pf="count" ${p.count ? 'checked' : ''}></td>
      <td><button type="button" class="btn btn-sm btn-outline-danger" data-geo-param-del="${i}">✕</button></td>
    </tr>`;
  const bodyRows = params.map((p, i) => [p, i]).filter(([p]) => p.body)
    .map(([p, i]) => rowOf(p, i));
  const depRows = params.map((p, i) => [p, i]).filter(([p]) => !p.body)
    .map(([p, i]) => rowOf(p, i));
  paramsEl.innerHTML = (bodyRows.length
    ? groupRow('پارامترهای بدنه (W/H/D) — ابعاد محصول') + bodyRows.join('') : '')
    + (depRows.length
      ? groupRow('پارامترهای وابسته — از عبارت‌ها محاسبه می‌شوند') + depRows.join('')
      : '') || '<tr><td colspan="11" class="small text-muted p-2">پارامتری نیست</td></tr>';

  params.forEach((p, i) => {
    paramsEl.querySelectorAll(`tr[data-geo-param="${i}"] [data-pf]`)
      .forEach((inp) => {
        const f = inp.dataset.pf;
        const handler = () => {
          if (f === 'visible' || f === 'count') p[f] = inp.checked;
          else if (f === 'key' || f === 'label' || f === 'unit') p[f] = inp.value.trim();
          else if (f === 'expr' || f === 'min' || f === 'max') p[f] = _numOrStr(inp.value);
          else if (f === 'step') p.step = _numOrStr(inp.value);
          inp.closest('tr')?.classList.add('geo-param-changed');  // §۹
          markDirty();
        };
        inp.addEventListener(inp.type === 'checkbox' ? 'change' : 'input', handler);
      });
    document.getElementById(`geo-param-unit-${i}`)
      .addEventListener('change', (e) => { p.unit = e.target.value; markDirty(); });
    document.getElementById(`geo-param-body-${i}`)
      .addEventListener('change', (e) => {
        p.body = e.target.value || null;
        markDirty();
        renderParams();   // گروه‌بندی تازه (بدنه/وابسته)
      });
  });
  paramsEl.querySelectorAll('[data-geo-param-del]').forEach((b) => {
    b.addEventListener('click', () => {
      state.doc.params.splice(Number(b.dataset.geoParamDel), 1);
      renderParams();
      markDirty();
    });
  });
  const addBtn = document.getElementById('geo-param-add');
  if (addBtn && !addBtn.dataset.wired) {
    addBtn.dataset.wired = '1';
    addBtn.addEventListener('click', () => {
      let n = 1;
      while ((state.doc.params || []).some((p) => p.key === `p${n}`)) n++;
      state.doc.params = state.doc.params || [];
      state.doc.params.push({
        key: `p${n}`, label: `پارامتر ${n}`, expr: 100, min: 0, max: 1000,
        step: 1, unit: '', visible: true,
      });
      renderParams();
      markDirty();
    });
  }
  applyErrorHighlights();      // §۷: خطای پارامتر روی همان فیلد
}

/* ── ویرایش قطعه (§۸) + سوراخ‌ها (§۹) ──────────────────────────────── */
const ROLE_OPTS = [
  ['panel_v', 'وادار (panel_v)'], ['bottom', 'کف (bottom)'],
  ['top', 'سطح بالا (top)'], ['shelf', 'طبقه (shelf)'],
  ['post', 'پایه (post)'], ['back_rail', 'ریل پشت (back_rail)'],
  ['door', 'درب (door)'], ['drawer_front', 'درب کشو (drawer_front)'],
  ['drawer_box', 'کلاف کشو (drawer_box)'], ['back', 'پشت (back)'],
  ['part', 'قطعهٔ عام (part)'],
];
const HOLE_KIND_OPTS = [['drill', 'سوراخ (drill)'], ['pocket', 'کانال (pocket)'],
  ['groove', 'شیار (groove)']];
const FACE_OPTS = [['1', '۱ — تهِ v'], ['2', '۲ — سرِ v'], ['3', '۳ — سرِ u'],
  ['4', '۴ — تهِ u'], ['5', '۵ — رو (نقطهٔ پشت ۶)'], ['6', '۶ — صورت اصلی']];
const RULE_FA = {
  fixed: 'ثابت', edge: 'لبه‌فاصله', param: 'پارامتری',
  joint: 'از اتصال', part_ref: 'از قطعهٔ دیگر',
};

function selectPart(id) {
  selPart = id;
  selJoint = null;
  renderParts();
  renderJoints();
  renderPartEditor();
  renderJointEditor();
  highlightSelection();
  updateStatusBar();      // §۹: «چه چیزی انتخاب شده است؟»
}

function _holeRowHtml(h, idx, pid) {
  const isGroove = h.kind === 'groove';
  /* r83 (ایراد ۲ بازبینی): سوراخ proposed هم گرهٔ تأیید صریح دارد —
     شناسهٔ سرور «part_id/k» است. */
  const pend = unapprovedIds(state.unapproved_holes).has(`${pid}/${h.k}`);
  return `
  <div class="border rounded p-2 mb-2" data-geo-hole="${idx}">
    <div class="d-flex align-items-center gap-2 mb-1 flex-wrap">
      <input class="form-control form-control-sm" dir="ltr" style="max-width: 130px"
             data-hf="__k" value="${h.k}" title="شناسهٔ پایدار سوراخ — تغییر کنترل‌شده با به‌روزرسانی ارجاع‌های اتصال"
             data-err-where="parts[${pid}].holes[${h.k}].k">
      <span class="badge bg-light text-dark">${RULE_FA[h.rule || 'fixed'] || h.rule}</span>
      ${pend
        ? '<span class="badge bg-warning text-dark">سوراخ پیشنهادی</span>' +
          '<button type="button" class="btn btn-sm btn-outline-success" data-geo-hole-ok="1" ' +
          'title="تأیید این سوراخ"><i class="bi bi-check2"></i> تأیید</button>'
        : '<span class="badge bg-success">تأییدشده</span>'}
      <select class="form-select form-select-sm w-auto" data-hf="kind">
        ${HOLE_KIND_OPTS.map(([v, t]) =>
          `<option value="${v}"${h.kind === v ? ' selected' : ''}>${t}</option>`).join('')}
      </select>
      <select class="form-select form-select-sm w-auto" data-hf="face" title="صورت سوراخ">
        ${FACE_OPTS.map(([v, t]) =>
          `<option value="${v}"${String(h.face) === v ? ' selected' : ''}>${t}</option>`).join('')}
      </select>
      ${h.tag ? `<span class="badge bg-info text-dark" dir="ltr">${h.tag}</span>` : ''}
      <button type="button" class="btn btn-sm btn-outline-danger ms-auto"
              data-geo-hole-del="${idx}" title="حذف سوراخ">✕</button>
    </div>
    <div class="row g-2">
      <div class="col-6 col-lg-3"><label class="small text-muted">x (محلی/عبارت)</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="x" value="${h.x ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].x"></div>
      <div class="col-6 col-lg-3"><label class="small text-muted">y (محلی/عبارت)</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="y" value="${h.y ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].y"></div>
      <div class="col-6 col-lg-3"><label class="small text-muted">قطر (dia)</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="dia" value="${h.dia ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].dia"></div>
      <div class="col-6 col-lg-3"><label class="small text-muted">عمق (depth)</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="depth" value="${h.depth ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].depth"></div>
      ${isGroove ? `
      <div class="col-6 col-lg-3"><label class="small text-muted">پهنای شیار</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="width" value="${h.width ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].width"></div>
      <div class="col-6 col-lg-3"><label class="small text-muted">پایان x</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="end_x" value="${h.end_x ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].end_x"></div>
      <div class="col-6 col-lg-3"><label class="small text-muted">پایان y</label>
        <input class="form-control form-control-sm" dir="ltr" data-hf="end_y" value="${h.end_y ?? ''}"
               data-err-where="parts[${pid}].holes[${h.k}].end_y"></div>` : ''}
    </div>
  </div>`;
}

/* تغییر کنترل‌شدهٔ شناسهٔ سوراخ (§۹): اعتبارسنجی قالب و یکتایی + به‌روزرسانی
   ارجاع‌های اتصال (j.a.hole / j.b.hole روی همان قطعه و فهرست سوراخ‌های
   سر اتصال j.a.holes — r84) — هیچ اتصالی به‌اشتباه به سوراخ دیگری
   نمی‌افتد. */
function _renameHole(p, oldK, newK) {
  newK = (newK || '').trim();
  const kRe = /^[a-z][a-z0-9_]{0,31}$/;
  if (newK === oldK) return true;
  if (!kRe.test(newK)) {
    alert('شناسهٔ سوراخ باید با حرف لاتین کوچک شروع شود و فقط حرف/رقم/_ باشد.');
    return false;
  }
  if ((p.holes || []).some((h) => h.k === newK)) {
    alert(`شناسهٔ «${newK}» در این قطعه تکراری است.`);
    return false;
  }
  let nRefs = 0;
  for (const j of state.doc.joints || []) {
    for (const side of ['a', 'b']) {
      if (j[side]?.part !== p.id) continue;
      if (j[side].hole === oldK) {
        j[side].hole = newK;
        nRefs++;
      }
      if (Array.isArray(j[side].holes)) {
        const i = j[side].holes.indexOf(oldK);
        if (i !== -1) {
          j[side].holes[i] = newK;
          nRefs++;
        }
      }
    }
  }
  const h = (p.holes || []).find((x) => x.k === oldK);
  if (h) h.k = newK;
  if (nRefs) {
    alert(`شناسهٔ سوراخ به «${newK}» تغییر کرد و ${nRefs} ارجاع اتصال به‌روز شد.`);
  }
  renderJoints();
  return true;
}

function _wireHoleInputs(host, p) {
  const holes = p.holes || [];
  host.querySelectorAll('[data-geo-hole]').forEach((row) => {
    const idx = Number(row.dataset.geoHole);
    const h = holes[idx];
    if (!h) return;
    row.querySelectorAll('[data-hf]').forEach((inp) => {
      const f = inp.dataset.hf;
      if (f === '__k') {
        inp.addEventListener('change', () => {
          if (!_renameHole(p, h.k, inp.value)) { inp.value = h.k; return; }
          renderPartEditor();      // data-err-where های تازه با شناسهٔ جدید
          markDirty();
        });
        return;
      }
      inp.addEventListener(inp.tagName === 'SELECT' ? 'change' : 'input', () => {
        if (f === 'kind' || f === 'face') { h[f] = inp.value; renderPartEditor(); }
        else if (['x', 'y', 'dia', 'depth', 'width', 'end_x', 'end_y'].includes(f)) {
          h[f] = _numOrStr(inp.value);
        }
        markDirty();
      });
    });
  });
  host.querySelectorAll('[data-geo-hole-del]').forEach((b) => {
    b.addEventListener('click', () => {
      p.holes.splice(Number(b.dataset.geoHoleDel), 1);
      renderPartEditor();
      markDirty();
    });
  });
  /* r83: تأیید تک‌سوراخ — همان مسیر approveItems با kind=hole و شناسهٔ
     «part_id/k» (بازنگری item_ok؛ سند تغییرات ذخیره‌نشده واگذار می‌شود). */
  host.querySelectorAll('[data-geo-hole-ok]').forEach((b) => {
    b.addEventListener('click', () => {
      const idx = Number(b.closest('[data-geo-hole]')?.dataset.geoHole);
      const h = holes[idx];
      if (h) approveItems('hole', [`${p.id}/${h.k}`]);
    });
  });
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
  const sz = p.size || {};
  const src = p.source || {};
  const bomInfo = src.kind === 'scx'
    ? `فایل آرشیو <code dir="ltr">${src.file || '—'}</code>`
    : (p.bom_part_id
        ? `ردیف BOM #${toFa(p.bom_part_id)}${src.part ? ` — «${src.part}»` : ''}`
        : 'بدون اتصال به BOM');
  partEdEl.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-2 flex-wrap">
      <span class="badge bg-secondary" dir="ltr">${p.id}</span>
      ${pend ? '<span class="badge bg-warning text-dark">پیشنهادی (مبهم)</span>'
             : '<span class="badge bg-success">تأییدشده</span>'}
      ${pend ? `<button type="button" id="geo-part-ok" class="btn btn-sm btn-outline-success ms-auto">تأیید این قطعه</button>` : ''}
    </div>
    <div class="small text-muted mb-2">
      منبع: ${bomInfo}
      ${p.barcode ? ` · بارکد <code dir="ltr">${p.barcode}</code>` : ''}
    </div>
    ${fieldRow('نام نمایشی', `<input id="geo-p-name" class="form-control form-control-sm" value="${p.name || ''}">`)}
    ${fieldRow('نقش قطعه', selectHtml('geo-p-role', ROLE_OPTS, p.role))}
    ${fieldRow('تعداد نمونه (qty)', `<input id="geo-p-qty" type="number" min="1" max="300" class="form-control form-control-sm" dir="ltr" value="${p.qty || 1}" data-err-where="parts[${p.id}].qty">`)}
    <div class="row g-2 mb-2">
      <div class="col-4"><label class="small text-muted">طول L (عبارت)</label>
        <input id="geo-p-L" class="form-control form-control-sm" dir="ltr" value="${sz.L ?? ''}" data-err-where="parts[${p.id}].size.L"></div>
      <div class="col-4"><label class="small text-muted">عرض Wd (عبارت)</label>
        <input id="geo-p-Wd" class="form-control form-control-sm" dir="ltr" value="${sz.Wd ?? ''}" data-err-where="parts[${p.id}].size.Wd"></div>
      <div class="col-4"><label class="small text-muted">ضخامت T (عبارت)</label>
        <input id="geo-p-T" class="form-control form-control-sm" dir="ltr" value="${sz.T ?? ''}" data-err-where="parts[${p.id}].size.T"></div>
    </div>
    ${fieldRow('نوع لنگر', selectHtml('geo-p-kind',
      [['side', 'side — چسبیده به وادار'], ['plane', 'plane — صفحهٔ آزاد'],
       ['joint', 'joint — روی اتصال'], ['front', 'front — روی درس'],
       ['absolute', 'absolute — مختصات مطلق'], ['loose', 'loose — کنار بدنه']],
      a.kind))}
    <div id="geo-p-anchor-extra"></div>
    ${fieldRow('جهت: محور u', selectHtml('geo-p-u', AXIS_OPTS, vecKey(o.u)))}
    ${fieldRow('جهت: محور v', selectHtml('geo-p-v', AXIS_OPTS, vecKey(o.v)))}
    ${fieldRow('جهت: نرمال صورت ۶', selectHtml('geo-p-n6', AXIS_OPTS, vecKey(o.n6)))}
    <div id="geo-p-orient-hint" class="small text-danger"></div>
    <hr class="my-3">
    <div class="d-flex align-items-center gap-2 mb-2">
      <b class="small">سوراخ‌ها (${toFa((p.holes || []).length)})</b>
      <span class="small text-muted">مختصات محلی روی همان قطعه — میلی‌متر</span>
      <button type="button" id="geo-hole-add" class="btn btn-sm btn-outline-primary ms-auto">+ سوراخ ثابت</button>
    </div>
    <div id="geo-holes">${(p.holes || []).map((h, i) => _holeRowHtml(h, i, p.id)).join('')
      || '<div class="small text-muted">سوراخی ندارد</div>'}</div>`;

  const extra = partEdEl.querySelector('#geo-p-anchor-extra');
  const renderAnchor = () => {
    const kind = document.getElementById('geo-p-kind').value;
    let html = '';
    const pos = a.pos || {};
    if (kind === 'side') {
      html = fieldRow('سمت', selectHtml('geo-p-side',
        [['left', 'وادار چپ'], ['right', 'وادار راست']], a.side));
    } else if (['plane', 'front', 'absolute'].includes(kind)) {
      html = fieldRow('مکان x (عبارت)', _posInput('x', pos.x, p.id))
        + fieldRow('مکان y (عبارت)', _posInput('y', pos.y, p.id))
        + fieldRow('مکان z (عبارت)', _posInput('z', pos.z, p.id));
    } else if (kind === 'joint') {
      html = fieldRow('اتصال مرجع', selectHtml('geo-p-jid',
        (state.doc.joints || []).map((j) => [j.id, j.id]), a.joint?.id))
        + fieldRow('محور از اتصال', selectHtml('geo-p-jaxis',
          [['x', 'x'], ['y', 'y'], ['z', 'z']], a.joint?.axis))
        + fieldRow('مکان x (عبارت)', _posInput('x', pos.x, p.id))
        + fieldRow('مکان z (عبارت)', _posInput('z', pos.z, p.id));
    }
    extra.innerHTML = html;
    wireAnchorInputs();
  };
  const wireAnchorInputs = () => {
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
  document.getElementById('geo-p-role').addEventListener('change', (e) => {
    p.role = e.target.value; markDirty();
  });
  document.getElementById('geo-p-qty').addEventListener('input', (e) => {
    p.qty = Math.max(1, parseInt(e.target.value || '1', 10));
    markDirty();
  });
  ['L', 'Wd', 'T'].forEach((f) => {
    document.getElementById(`geo-p-${f}`).addEventListener('input', (e) => {
      p.size = p.size || {};
      p.size[f] = _numOrStr(e.target.value);
      markDirty();
    });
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
  _wireHoleInputs(partEdEl.querySelector('#geo-holes'), p);
  document.getElementById('geo-hole-add').addEventListener('click', () => {
    p.holes = p.holes || [];
    let n = 1;
    while (p.holes.some((h) => h.k === `h_new_${n}`)) n++;
    p.holes.push({
      k: `h_new_${n}`, kind: 'drill', face: '6', rule: 'fixed',
      x: 50, y: 50, dia: 8, depth: 12, origin: 'manual',
      status: 'proposed',   // r83: سوراخ تازه تا تأیید صریح طراح مبهم است
    });
    renderPartEditor();
    markDirty();
  });
  const okBtn = document.getElementById('geo-part-ok');
  if (okBtn) okBtn.addEventListener('click', () => approveItems('part', [p.id]));
  checkOrtho(p);
  applyErrorHighlights();      // §۷: خطای سند روی فیلد همین قطعه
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
  updateStatusBar();      // §۹
}

/* فهرست سوراخ‌های هر سر اتصال (r84 — ایراد ۳ بازبینی): پیچ الیت =
   کانال + سر روی یک قطعه؛ طراح باید ببیند کدام سوراخ‌ها به این اتصال
   چسبیده‌اند و بتواند سوراخ سر را از اتصال جدا/به آن افزود. */
function _jointSideHolesHtml(j, side, label) {
  const s = j[side] || {};
  const holes = s.holes && s.holes.length ? s.holes : (s.hole ? [s.hole] : []);
  const part = docPart(s.part);
  const chips = (part?.holes || [])
    .filter((h) => holes.includes(h.k))
    .map((h) => `<span class="badge bg-light text-dark" dir="ltr">${h.k}</span>`)
    .join(' ');
  return `
  <div class="border rounded p-2 mb-2 d-flex align-items-center gap-2 flex-wrap">
    <span class="small text-muted">${label} — همهٔ سوراخ‌های این اتصال:</span>
    ${chips || '<span class="small text-muted">فقط سوراخ اصلی</span>'}
    ${holes.length > 1
      ? '<span class="badge bg-info text-dark">چندسوراخی — همه باید روی محور کانال باشند</span>'
      : ''}
  </div>`;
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
    <div class="d-flex align-items-center gap-2 mb-2 flex-wrap">
      <span class="badge bg-secondary" dir="ltr">${j.id}</span>
      ${pend ? '<span class="badge bg-warning text-dark">پیشنهادی (تشخیص خودکار)</span>'
             : '<span class="badge bg-success">تأییدشده</span>'}
      ${pend ? `<button type="button" id="geo-joint-ok" class="btn btn-sm btn-outline-success ms-auto">تأیید این اتصال</button>` : ''}
      <button type="button" id="geo-joint-del" class="btn btn-sm btn-outline-danger"
              title="حذف اتصال از نقشه">حذف اتصال</button>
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
    ${_jointSideHolesHtml(j, 'a', 'سر A')}
    ${_jointSideHolesHtml(j, 'b', 'سر B')}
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
      // r84: فهرست سوراخ‌های سر هم با قطعه ریست می‌شود — سوراخِ قطعهٔ
      // قبلی نباید در اتصالِ قطعهٔ جدید بماند
      j[side].holes = [];
      markDirty();
      fillHoles(hSel, pSel, null);
      renderJointEditor();
    });
    document.getElementById(hSel).addEventListener('change', (e) => {
      j[side].hole = e.target.value;
      // سوراخ اصلی عوض شد → فهرست سر همان تک‌سوراخ می‌شود (هیچ سوراخ
      // سرِ از قطعهٔ قبلی به‌اشتباه نمی‌ماند)
      j[side].holes = [j[side].hole];
      markDirty();
      renderJointEditor();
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
  document.getElementById('geo-joint-del').addEventListener('click', () => {
    state.doc.joints = (state.doc.joints || []).filter((x) => x.id !== j.id);
    selJoint = null;
    renderJoints();
    renderJointEditor();
    highlightSelection();
    markDirty();
  });
}

/* ── دکمه‌های عمل ──────────────────────────────────────────────────── */
document.getElementById('geo-preview-btn').addEventListener('click', preview);

document.getElementById('geo-save-btn').addEventListener('click', async () => {
  if (!state) return;
  // r86 (ایراد ۶ بازبینی): مبنای ویرایش ارسال می‌شود؛ اگر هم‌زمان کس دیگری
  // (یا تب دیگری) پیش‌نویس را جلو برده باشد، سرور 409 می‌دهد و کار
  // بی‌صدا بازنویسی نمی‌شود.
  const r = await api(window.__GEO_SAVE_URL__, {
    doc: state.doc, base_revision: state.revision,
  });
  if (r.data?.ok) {
    const errs = r.data.schema_errors || [];
    showErrors([
      { where: '', message: errs.length
        ? `بازنگری #${toFa(r.data.revision)} ذخیره شد اما خطای اسکیما دارد — پیش از تأیید اصلاح کنید. صفحه بازتولید می‌شود…`
        : `بازنگری #${toFa(r.data.revision)} ذخیره شد (پیش‌نویس) — نسخهٔ تأییدشده تغییر نکرد. صفحه بازتولید می‌شود…` },
      ...errs,
    ], errs.length ? undefined : 'ok');
    setTimeout(() => window.location.reload(), 1400);
  } else if (r.status === 409 || r.data?.conflict) {
    showErrors([
      { where: '', message: 'تغییر هم‌زمان! ' +
        (r.data?.errors?.[0]?.message || 'مبنای ویرایش عوض شده است.') +
        ' برای ادامه، سند تازه را بارگذاری و تغییرتان را دوباره اعمال ' +
        'کنید — ذخیرهٔ خودکار/بی‌صدا انجام نمی‌شود.' },
    ]);
    if (confirm('سند پایه توسط ویرایش دیگری تغییر کرده است. سند تازه ' +
                'بارگذاری شود؟ (تغییرات ذخیره‌نشدهٔ همین تب از دست می‌رود)')) {
      window.location.reload();
    }
  } else {
    showErrors(r.data?.errors || [{ where: '', message: 'ذخیره انجام نشد' }]);
  }
});

document.getElementById('geo-approve-btn').addEventListener('click', async () => {
  // §۱۲: تأیید با آیتم مبهم فقط با دلیل اورراید — ثبت‌شده در ApprovalEvent.
  // r83: سوراخ‌ها هم آیتم‌اند؛ r87: هشدار حالت‌های مرزی هم گرهٔ تأیید است —
  // سرور علت را صادقانه برمی‌گرداند و این‌جا شمارش زنده فقط برای هشدار
  // زودهنگام است (ویرایش‌های ذخیره‌نشده هم دیده می‌شوند)
  const nPend =
    ((state?.doc?.parts || []).filter((p) => p.status !== 'approved')).length +
    ((state?.doc?.joints || []).filter((j) => j.status !== 'approved')).length +
    ((state?.doc?.parts || []).reduce(
      (n, p) => n + (p.holes || []).filter((h) => h.status !== 'approved').length, 0));
  const body = new URLSearchParams();
  if (nPend) {
    const reason = prompt(
      'این بازنگری ' + nPend + ' آیتم تأییدنشده (proposed) دارد.\n' +
      'تأیید فقط با دلیل اورراید ممکن است و کاربر/دلیل/زمان ثبت می‌شود.\n' +
      'دلیل را بنویسید (خالی = لغو):');
    if (reason === null || !reason.trim()) {
      alert('بدون دلیل تأیید نمی‌شود — ابتدا آیتم‌ها را با دکمهٔ «تأیید» هر آیتم تأیید کنید.');
      return;
    }
    body.set('override_reason', reason.trim());
  }
  const res = await fetch(window.__GEO_APPROVE_REV_URL__, {
    method: 'POST',
    headers: {
      'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest',
      ...(nPend ? { 'Content-Type': 'application/x-www-form-urlencoded' } : {}),
    },
    body: nPend ? body.toString() : undefined,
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
window.__geoEditor = {
  state: () => state,
  visualCount: () => visualG.children.length,
  // برای راستی‌آزمایی E2E و اشکال‌زدایی: پروژهٔ مرکز قطعه به مختصات صفحه
  camera: () => camera,
  scene: () => scene,
  meshOf: (pid) => panelMeshes.find((m) =>
    m.userData.panel && (m.userData.panel.bid || '').split('#')[0] === pid) || null,
};
(async () => {
  rebuildScene();
  frameCamera();
  resize();
  wirePartsFilter();          // §۹: جست‌وجو/فیلتر قطعه‌ها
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
