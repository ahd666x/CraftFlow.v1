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
let selInst = null;         // شناسهٔ نمونهٔ انتخاب‌شده (فقط قطعه‌های دارای instances[])
let selJoint = null;        // شناسهٔ اتصال انتخاب‌شده (doc)
let dirty = false;
let previewTimer = null;
let baselineDoc = null;      // سند سرور (مبنای تشخیص پارامتر ویرایش‌شده — §۹)
let lastPreview = null;     // آخرین نتیجهٔ solve (نوار وضعیت)
let lastErrors = [];        // آخرین خطاهای اسکیما/solve — هایلایت فیلد (§۷)
/* A5 (بازبینی مرورگر): مقدار «آزمایشی» پارامترها — فقط به پیش‌نمایش
 * داده می‌شود (given)؛ سند و پیش‌فرض محصول را تغییر نمی‌دهد. سرور
 * __GEO_PREVIEW_URL__ از قبل given را می‌پذیرد؛ قبلاً UI کنترلی نداشت و
 * کاربر به‌جای آزمایش مقدار، ناخواسته «پیش‌فرض (عبارت)» را ویرایش می‌کرد. */
let givenVals = {};
let givenTimer = null;
/* فیلتر پنل قطعات (§۹): جست‌وجو + نقش + وضعیت */
const partsFilter = { q: '', role: '', status: '' };

/* B2 (بازبینی مرورگر): نشانگر #save-state تا حالا فقط در ویرایشگر
 * رسپی قدیمی به‌روز می‌شد — در حالت هندسی هم وضعیت ذخیره را صادقانه
 * نشان می‌دهد. */
function setSaveState(text, tone) {
  const b = document.getElementById('save-state');
  if (!b) return;
  b.textContent = text;
  b.className = 'badge ' + (tone === 'warn' ? 'bg-warning text-dark'
    : tone === 'ok' ? 'bg-success' : 'bg-secondary');
}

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

/* ── نمونه‌ها (v2 — اصلاح حیاتی ۱) ────────────────────────────────────
 * پنل‌های پیلود = نمونه‌ها؛ bid همان شناسهٔ نمونه است (صریح یا مشتق
 * pid#k). انتخاب/درگ/ویرایش در سطح «نمونه» انجام می‌شود؛ مشخصات مشترک
 * (ابعاد/سوراخ) مالِ قطعهٔ پایه است. */
const docInstance = (pid, iid) =>
  (docPart(pid)?.instances || []).find((it) => it.id === iid) || null;

function resolveBid(bid) {
  /* پنل → (قطعه، نمونه): نمونهٔ صریح (instances[]) یا مشتق v1 (pid#k) */
  for (const p of state?.doc?.parts || []) {
    for (const it of p.instances || []) {
      if (it.id === bid) return { pid: p.id, iid: bid };
    }
  }
  const pid = (bid || '').split('#')[0];
  return { pid, iid: null };
}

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
    (p.holes || []).forEach((h) => drawHole(h, p));
  });
  highlightSelection();
  if (visualOn) drawVisualOverlay();
}

/* ── رندر حفرهٔ واقعی (مأموریت §۷: «سوراخ باید از نظر هندسی قابل
 * مشاهده باشد») — نه کرهٔ تزئینی:
 * - سوراخ/کانال = استوانه با قطر و عمق واقعی در جهت محور ماشین‌کاری؛
 *   عبوری = سرتاسر ضخامت پنل (دو سر باز)، کور = ته‌بسته.
 * - شیار = قالب تختِ دو سر (x,y)→(end_x,end_y) با پهنای واقعی.
 * اندازه‌ها میلی‌متر؛ ورود سوراخ h.world و جهت h.dir از solve می‌آید. */
const HOLE_DARK = { pocket: 0x1a4a7a, drill: 0x2e2e2e, groove: 0x6a5c46 };

function _holeLen(h, panel) {
  /* طول حفره: عبوری (صریح یا استنباط‌شده از عمق ≥ ضخامت) = ضخامت پنل؛
     وگرنه عمق سوراخ (پیش‌فرض بصری ۱۲میلی اگر داده نبود). */
  const thick = panel
    ? Math.min(panel.size[0], panel.size[1], panel.size[2]) : 16;
  const depth = Number(h.depth ?? 12) || 12;
  const through = h.through === true
    || (h.through !== false && depth >= thick - 0.5);
  return { len: through ? thick + 0.6 : depth, through };
}

function drawHole(h, panel) {
  if (!h.world || !h.dir) return;
  if (h.kind === 'groove') { drawGroove(h, panel); return; }
  const { len, through } = _holeLen(h, panel);
  const dia = Math.max(Number(h.dia ?? 8) || 8, 2);
  const r = u(dia / 2), l = u(len);
  const geo = new THREE.CylinderGeometry(r, r, l, 14, 1, true);
  const mat = new THREE.MeshLambertMaterial({
    color: HOLE_DARK[h.kind] || 0x2e2e2e, side: THREE.DoubleSide });
  const m = new THREE.Mesh(geo, mat);
  // محور استوانه = جهت ماشین‌کاری (رو به داخل قطعه)؛ ورود = h.world
  const dir = new THREE.Vector3(h.dir[0], h.dir[1], h.dir[2]).normalize();
  const center = new THREE.Vector3(
    u(h.world[0]), u(h.world[1]), u(h.world[2]))
    .add(dir.clone().multiplyScalar(l / 2));
  m.position.copy(center);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  holeG.add(m);
  // حلقهٔ ورود — نشانهٔ محل دقیق و قطر روی سطح
  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(r, Math.max(u(0.6), r * 0.16), 8, 24),
    new THREE.MeshBasicMaterial({
      color: through ? 0xd9822b : (HOLE_COLORS[h.kind] || 0x444444) }));
  ring.position.set(u(h.world[0]), u(h.world[1]), u(h.world[2]));
  ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), dir);
  holeG.add(ring);
  // تهِ سوراخ کور — صفحهٔ تیره در انتهای حفره
  if (!through) {
    const cap = new THREE.Mesh(
      new THREE.CircleGeometry(r, 14),
      new THREE.MeshBasicMaterial({ color: 0x111111 }));
    cap.position.copy(center).add(dir.clone().multiplyScalar(l / 2));
    cap.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), dir);
    holeG.add(cap);
  }
}

/* شیار: قالب تختِ دو سر (x,y) تا (end_x,end_y) در صفحهٔ قطعه — محلی‌ها
   از solve می‌آیند؛ ساده‌سازی صادقانه: باکس مرزی دو سر با پهنا. */
function drawGroove(h, panel) {
  const w = u(Math.max(Number(h.width ?? 4) || 4, 1));
  const depth = u(Number(h.depth ?? 10) || 10);
  const x0 = Number(h.x ?? 0), y0 = Number(h.y ?? 0);
  const x1 = Number(h.end_x ?? x0), y1 = Number(h.end_y ?? y0);
  const L = Math.max(u(Math.abs(x1 - x0)), w);
  const W = Math.max(u(Math.abs(y1 - y0)), w);
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(
      (x1 !== x0) ? L : w, (y1 !== y0) ? W : w, depth),
    new THREE.MeshLambertMaterial({
      color: HOLE_DARK.groove, transparent: true, opacity: 0.85 }));
  // مرکز شیار = نقطهٔ ورود + نیم‌امتداد تا انتها (تقریب هندسی قابل‌بینی)
  const midU = (x0 + x1) / 2, midV = (y0 + y1) / 2;
  // محل جهانی: نقطهٔ ورود h.world جابه‌جاشده تا مرکز محلی شیار
  const wx = u(h.world[0] + (midU - x0));
  const wy = u(h.world[1] + (midV - y0));
  box.position.set(wx || u(h.world[0]), wy || u(h.world[1]),
                   u(h.world[2]));
  box.quaternion.setFromUnitVectors(
    new THREE.Vector3(0, 0, 1),
    new THREE.Vector3(h.dir[0], h.dir[1], h.dir[2]).normalize()
      .multiplyScalar(-1));
  holeG.add(box);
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
        const { pid } = resolveBid(p.bid);
        if (j.a?.inst ? p.bid === j.a.inst : pid === j.a?.part)
          mk(p, 0xd64545);
        if (j.b?.inst ? p.bid === j.b.inst : pid === j.b?.part)
          mk(p, 0x2b6cb0);
      });
    }
  } else if (selInst) {
    // انتخاب در سطح «نمونه» — فقط همان نمونه هایلایت می‌شود
    (payload.panels || []).forEach((p) => {
      if (p.bid === selInst) mk(p, SEL_COLOR);
    });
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
  if (!state || !(selPart || selInst)) return;
  const { ray } = _rayFromEvent(e);
  const hit = ray.intersectObjects(panelMeshes, false)[0];
  if (!hit) return;
  const bid = hit.object.userData.panel.bid || '';
  const { pid, iid } = resolveBid(bid);
  if (selInst) {
    // انتخاب در سطح نمونه: فقط همان نمونهٔ انتخابی درگ می‌شود
    if (bid !== selInst) return;
  } else if (pid !== selPart) {
    return;                       // فقط قطعهٔ انتخابی
  }
  const docP = docPart(pid);
  if (!docP) return;
  // لنگر هدف: نمونهٔ صریح (v2) یا خود قطعه (v1)
  const target = iid ? docInstance(pid, iid) : null;
  const anchor = target ? target.anchor : docP.anchor;
  const kind = (anchor || {}).kind;
  const axes = DRAG_AXES[kind] || [];
  if (!axes.length) {
    alertEl.innerHTML = `<div class="small text-warning-emphasis">جابه‌جایی دستی این ${iid ? 'نمونه' : 'قطعه'} ممکن نیست — موقعیتش از قاعدهٔ لنگر «${kind}» می‌آید (side از وادار، loose کنار بدنه). برای جابه‌جایی آزاد، نوع لنگر را plane یا absolute کنید.</div>`;
    return;
  }
  if (!iid) {
    // v1: نمونه‌های مشتق‌شده از qty فقط با عبارت i/n جابه‌جا می‌شوند
    const multi = (payload.panels || []).filter(
      (pn) => (pn.bid || '').split('#')[0] === pid).length > 1;
    if (multi) {
      alertEl.innerHTML = '<div class="small text-warning-emphasis">این قطعه چند نمونهٔ مشتق (qty) دارد؛ نمونه‌ها از عبارتِ لنگر (با i/n) جابه‌جا می‌شوند — برای ویرایش مستقیم تک‌نمونه، از نمونه‌های صریح (instances) استفاده کنید.</div>';
      return;
    }
  }
  const center = new THREE.Vector3(
    hit.object.position.x, hit.object.position.y, hit.object.position.z);
  const camDir = new THREE.Vector3();
  camera.getWorldDirection(camDir);
  const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(camDir, center);
  dragPart = {
    pid, iid, plane, startPt: hit.point.clone(), startCenter: center,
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
  // بازخورد بصری زنده: فقط مش همان نمونه/قطعهٔ درگ‌شده
  panelMeshes.forEach((mesh) => {
    const pn = mesh.userData.panel;
    if (!pn) return;
    if (dragPart.iid ? pn.bid !== dragPart.iid
                     : (pn.bid || '').split('#')[0] !== dragPart.pid) return;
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
    const { pid, iid } = resolveBid(bid);
    // نمونهٔ صریح → انتخاب خودِ نمونه؛ مشتق v1 → انتخاب قطعه
    if (iid) selectInstance(pid, iid);
    else selectPart(pid);
  }
});

/* نتیجهٔ درگ روی سند هندسی نوشته می‌شود (§۸: «نه صرفاً مدل نمایشی») —
   محورهای قاعده‌مند (اتصال/وادار) دست‌نخورده می‌مانند و هشدار می‌گیرند.
   v2: اگر درگ روی «نمونهٔ صریح» بود، لنگر همان نمونه نوشته می‌شود. */
function _writeDragToDoc(dp) {
  const docP = docPart(dp.pid);
  if (!docP) return;
  const target = dp.iid ? docInstance(dp.pid, dp.iid) : null;
  const label = target ? `نمونهٔ ${dp.iid} از «${docP.name || docP.id}»`
    : `قطعهٔ «${docP.name || docP.id}»`;
  let anchor;
  if (target) {
    target.anchor = target.anchor || {};
    anchor = target.anchor;
  } else {
    docP.anchor = docP.anchor || {};
    anchor = docP.anchor;
  }
  anchor.pos = anchor.pos || {};
  const lockedMoved = [];
  for (const ax of ['x', 'y', 'z']) {
    if (dp.axes.includes(ax)) {
      anchor.pos[ax] = dp.newCenter.getComponent('xyz'.indexOf(ax));
    } else {
      const d = Math.abs(dp.newCenter.getComponent('xyz'.indexOf(ax))
        - dp.startCenter.getComponent('xyz'.indexOf(ax)));
      if (d > 1) lockedMoved.push(ax);
    }
  }
  const c = dp.newCenter;
  alertEl.innerHTML = `<div class="text-success small">${label} به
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
  // انتخاب فعلی: نمونه، قطعه یا اتصال
  const selName = selInst
    ? `نمونه ${selInst} از ${docPart(selPart)?.name || selPart}`
    : (selPart
      ? (docPart(selPart)?.name || selPart)
      : (selJoint ? `اتصال ${selJoint}` : null));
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
  const nPend = _pendingDocCount();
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

/* شمارش آیتم‌های تأییدنشدهٔ سند (v2: نمونه‌ها و سوراخ‌های سطح نمونه هم) */
function _pendingDocCount() {
  if (!state?.doc) return 0;
  let n = 0;
  for (const p of state.doc.parts || []) {
    if (p.status !== 'approved') n++;
    for (const h of p.holes || []) if (h.status !== 'approved') n++;
    for (const it of p.instances || []) {
      if ((it.status || p.status) !== 'approved') n++;
      for (const r of Object.values(it.hole_rules || {}))
        if (r.status && r.status !== 'approved') n++;
      for (const h of it.extra_holes || [])
        if (h.status !== 'approved') n++;
    }
  }
  for (const j of state.doc.joints || []) if (j.status !== 'approved') n++;
  return n;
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
  /* A5: مقدارهای آزمایشی فقط این‌جا اِعمال می‌شوند — نه در سند.
   * سند بدون تغییر می‌ماند؛ «ذخیره» همیشه given را نادیده می‌گیرد. */
  const gkeys = Object.keys(givenVals);
  const r = await api(window.__GEO_PREVIEW_URL__, gkeys.length
    ? { doc: state.doc, given: givenVals }
    : { doc: state.doc });
  if (r.data?.ok) {
    payload = r.data;
    lastPreview = { ok: true, warnings: r.data.warnings,
                    errors: r.data.report?.errors || [] };
    rebuildScene();
    updateCounts();
    const revB = document.getElementById('geo-rev');
    revB.textContent = `پیش‌نمایش روی بازنگری #${toFa(state.revision)}`
      + (gkeys.length
        ? ` · با ${gkeys.map((k) => `${k}=${toFa(givenVals[k])}`).join('، ')}`
        : '');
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
  setSaveState('ذخیره‌نشده', 'warn');   // B2: نشانگر وضعیت ذخیره
  updateCounts();
  clearTimeout(previewTimer);
  previewTimer = setTimeout(preview, 1000);
}

/* ── ابزار رندر فرم ─────────────────────────────────────────────────── */
function fieldRow(label, inputHtml) {
  return `<div class="mb-2"><div class="small text-muted mb-1">${label}</div>${inputHtml}</div>`;
}
/* ورودی مختصات لنگر با شناسهٔ خطا (§۷) — whereBase = مسیر کامل لنگر
   (parts[pid].anchor یا parts[pid].instances[iid].anchor) */
function _posInput(axis, val, whereBase, idPrefix = 'geo-p') {
  return `<input id="${idPrefix}-p-${axis}" class="form-control form-control-sm" dir="ltr"
          value="${val ?? ''}" data-err-where="${whereBase}.pos.${axis}">`;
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
  partsEl.innerHTML = shown.map((p) => {
    const insts = p.instances || [];
    const instRows = insts.map((it) => {
      const pendI = pend.has(`${p.id}@${it.id}`);
      return `
    <button type="button" data-geo-inst="${it.id}" data-geo-inst-of="${p.id}"
      class="list-group-item list-group-item-action d-flex align-items-center gap-2 ps-4 small
             ${selInst === it.id ? 'active' : ''}">
      <i class="bi bi-box" title="نمونهٔ مستقل"></i>
      <span dir="ltr">${it.id}</span>
      <span class="badge bg-light text-dark">${_anchorKindFa((it.anchor || {}).kind)}</span>
      ${pendI
        ? '<span class="badge bg-warning text-dark ms-auto">پیشنهادی <i class="bi bi-hourglass-split"></i></span>'
        : '<span class="badge bg-success ms-auto">تأییدشده</span>'}
    </button>`;
    }).join('');
    return `
    <button type="button" data-geo-part="${p.id}"
      class="list-group-item list-group-item-action d-flex align-items-center gap-2
             ${!selInst && selPart === p.id ? 'active' : ''}">
      <span>${p.name || p.id}</span>
      <span class="badge bg-secondary">${p.role}</span>
      ${p.qty > 1 ? `<span class="badge bg-dark">${toFa(p.qty)}×</span>` : ''}
      ${insts.length ? `<span class="badge bg-dark">${toFa(insts.length)} نمونه</span>` : ''}
      ${(p.holes || []).length
        ? `<span class="badge bg-light text-dark">${toFa((p.holes || []).length)} سوراخ</span>` : ''}
      ${pend.has(p.id)
        ? '<span class="badge bg-warning text-dark ms-auto">پیشنهادی <i class="bi bi-hourglass-split"></i></span>'
        : '<span class="badge bg-success ms-auto">تأییدشده</span>'}
    </button>${instRows}`;
  }).join('')
    || '<div class="p-3 small text-muted">قطعه‌ای با این فیلترها نیست</div>';
  document.getElementById('geo-parts-note').textContent =
    `${toFa(shown.length)} از ${toFa((state.doc.parts || []).length)} قطعه · ${toFa(pend.size)} تأییدنشده`;
  partsEl.querySelectorAll('[data-geo-part]').forEach((b) => {
    b.addEventListener('click', () => selectPart(b.dataset.geoPart));
  });
  partsEl.querySelectorAll('[data-geo-inst]').forEach((b) => {
    b.addEventListener('click', () =>
      selectInstance(b.dataset.geoInstOf, b.dataset.geoInst));
  });
  if (pend.size && partsFilter.status !== 'approved') {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'list-group-item list-group-item-warning small';
    btn.innerHTML = '<i class="bi bi-check2-all"></i> تأیید همهٔ قطعه‌ها/نمونه‌های پیشنهادی';
    btn.addEventListener('click', () =>
      approveItems('part', [...pend]));
    partsEl.appendChild(btn);
  }
}

const ANCHOR_KIND_FA = {
  side: 'side — روی وادار', plane: 'plane — صفحهٔ آزاد',
  joint: 'joint — روی اتصال', front: 'front — روی درس',
  absolute: 'absolute — مطلق', loose: 'loose — بی‌جایگاه',
};
const _anchorKindFa = (k) => ANCHOR_KIND_FA[k] || k || '—';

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
    setSaveState('—', '');      // B2: تأیید آیتم خودش بازنگری ساخت — ذخیره‌نشده‌ای نیست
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
    <tr class="geo-param-group"><td colspan="12">${title}</td></tr>`;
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
      <td><input type="number" step="any" class="form-control form-control-sm" dir="ltr" style="min-width:86px"
                 data-given-key="${p.key ?? ''}" value="${givenVals[p.key] ?? ''}"
                 placeholder="${p.expr ?? ''}"
                 title="مقدار آزمایشی — فقط روی پیش‌نمایش اِعمال می‌شود (A5)"></td>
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
      : '') || '<tr><td colspan="12" class="small text-muted p-2">پارامتری نیست</td></tr>';

  params.forEach((p, i) => {
    // A5: مقدار آزمایشی — در سند نوشته نمی‌شود؛ فقط پیش‌نمایش given
    const gEl = paramsEl.querySelector(
      `tr[data-geo-param="${i}"] input[data-given-key]`);
    if (gEl) gEl.addEventListener('input', () => {
      const v = String(gEl.value).trim();
      if (v === '') delete givenVals[p.key];
      else {
        const n = Number(v);
        if (!Number.isNaN(n)) givenVals[p.key] = n;
      }
      clearTimeout(givenTimer);
      givenTimer = setTimeout(preview, 700);
    });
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
  selInst = null;
  selJoint = null;
  renderParts();
  renderJoints();
  renderPartEditor();
  renderJointEditor();
  highlightSelection();
  updateStatusBar();      // §۹: «چه چیزی انتخاب شده است؟»
}

/* ── مدیریت نمونه‌ها (§۶ مأموریت): افزودن / تکثیر / حذف ایمن ───────── */

function _allKnownIds() {
  const ids = new Set((state.doc.parts || []).map((p) => p.id));
  (state.doc.parts || []).forEach((p) =>
    (p.instances || []).forEach((it) => ids.add(it.id)));
  return ids;
}

function _uniqueInstId(base) {
  const ids = _allKnownIds();
  let n = 1;
  while (ids.has(`${base}_c${n}`)) n++;
  return `${base}_c${n}`;
}

/* افزودن نمونهٔ تازه به قطعه — تبدیل صریح v1→v2 وقتی اولین نمونه است:
   لنگر/جهت‌گیری سطح قطعه به نمونهٔ اول منتقل و فیلدهای ممنوع (anchor/qty)
   از قطعه پاک می‌شوند. جهت‌گیری ضمنیِ نقش، از «همین حلِ فعلی» خوانده
   می‌شود (u/v/n6 پنل حل‌شده) — نه حدسِ جدید. نمونهٔ تازه loose و
   «پیشنهادی» است؛ طراح می‌چیند. */
function _orientOfPart(p) {
  if (p.orient) return JSON.parse(JSON.stringify(p.orient));
  const pn = (payload.panels || []).find((q) => {
    const { pid } = resolveBid(q.bid);
    return pid === p.id;
  });
  if (pn && pn.u_hat && pn.v_hat && pn.n6) {
    return { u: [...pn.u_hat], v: [...pn.v_hat], n6: [...pn.n6] };
  }
  return undefined;
}

function addInstance(p) {
  if (!p.instances) {
    p.instances = [{
      id: `${p.id}_i1`,
      anchor: JSON.parse(JSON.stringify(p.anchor || { kind: 'loose' })),
      orient: _orientOfPart(p),
      status: p.status || 'proposed', origin: p.origin || 'manual',
    }];
    delete p.anchor;
    delete p.qty;
    delete p.orient;          // v2: جهت‌گیری روی نمونه‌هاست، نه سطح قطعه
  }
  const insts = p.instances;
  const ids = _allKnownIds();
  let n = 1;
  while (ids.has(`${p.id}_i${n}`)) n++;
  insts.push({
    id: `${p.id}_i${n}`,
    anchor: { kind: 'loose' },
    status: 'proposed', origin: 'manual',
    i: insts.length, n: insts.length + 1,
  });
  selectInstance(p.id, insts[insts.length - 1].id);
  markDirty();
}

/* تکثیر نمونه — هویت مستقل (شناسهٔ تازه)، مشخصات مشترک از قطعه، لنگر و
   جهت‌گیری کپی؛ سوراخ‌های اختصاصیِ محلی کپی می‌شوند اما قواعد وابسته به
   اتصال (hole_rules/سوراخ joint) هرگز — اتصال نمونهٔ جدید به نمونهٔ قبلی
   وصل نمی‌ماند (§۶-۲). جای شروع: ۱۰۰میلی بالاتر تا زیرِ هم نروند. */
function duplicateInstance(p, it) {
  const insts = p.instances = p.instances || [];
  const copy = {
    id: _uniqueInstId(it.id),
    anchor: JSON.parse(JSON.stringify(it.anchor || { kind: 'loose' })),
    orient: it.orient ? JSON.parse(JSON.stringify(it.orient)) : undefined,
    status: 'proposed', origin: 'manual',
    i: insts.length, n: insts.length + 1,
    extra_holes: (it.extra_holes || [])
      .filter((h) => h.rule !== 'joint')
      .map((h) => ({ ...JSON.parse(JSON.stringify(h)), status: 'proposed' })),
  };
  const pos = (copy.anchor || {}).pos || {};
  if ((copy.anchor.kind === 'plane' || copy.anchor.kind === 'absolute')
      && pos.y !== undefined) {
    const yv = Number(pos.y);
    pos.y = Number.isNaN(yv) ? 100 : yv + 100;
  }
  insts.push(copy);
  selectInstance(p.id, copy.id);
  markDirty();
}

/* حذف نمونه — امنیت ارجاع‌ها (§۶-۲): اتصال‌ها، ارجاع‌های part_ref سوراخ
   دیگران و قیدها بررسی می‌شوند؛ هر ارجاع = توقف حذف با فهرست صریح.
   شناسه‌های بقیه هرگز بازنویسی نمی‌شوند. */
function deleteInstance(p, it) {
  const iid = it.id;
  const refs = [];
  (state.doc.joints || []).forEach((j) => {
    for (const side of ('ab')) {
      const s = j[side] || {};
      if (s.inst === iid || s.part === iid) {
        refs.push(`اتصال <code dir="ltr">${j.id}</code> (سر ${side})`);
      }
    }
  });
  (state.doc.parts || []).forEach((q) => {
    (q.holes || []).forEach((h) => {
      const r = h.ref || {};
      if (r.part === iid || r.inst === iid) {
        refs.push(`سوراخ <code dir="ltr">${q.id}.${h.k}</code> (ارجاع part_ref)`);
      }
    });
    (q.instances || []).forEach((x) => {
      if (x.id === iid) return;
      Object.entries(x.hole_rules || {}).forEach(([k, r]) => {
        const ref = (r || {}).ref || {};
        if (ref.part === iid || ref.inst === iid) {
          refs.push(`قاعدهٔ سوراخ <code dir="ltr">${q.id}#${x.id}.${k}</code>`);
        }
      });
      (x.extra_holes || []).forEach((h) => {
        const ref = (h || {}).ref || {};
        if (ref.part === iid || ref.inst === iid) {
          refs.push(`سوراخ اختصاصی <code dir="ltr">${q.id}#${x.id}.${h.k}</code>`);
        }
      });
    });
  });
  (state.doc.constraints || []).forEach((c) => {
    const of = c.of || [];
    if (of.includes(iid)) refs.push(`قید ${c.kind} (فهرست of)`);
    if (c.part === iid) refs.push(`قید ${c.kind} (هدف)`);
  });
  if (refs.length) {
    showErrors([{
      message: `حذف نمونهٔ «${iid}» ممکن نیست — این نمونه در این موارد استفاده شده: `
        + refs.join('، ') + '. ابتدا آن‌ها را ویرایش یا حذف کنید.',
    }]);
    return;
  }
  if (!window.confirm(`نمونهٔ «${iid}» حذف شود؟ (قطعه و بقیهٔ نمونه‌ها می‌مانند)`)) {
    return;
  }
  p.instances = (p.instances || []).filter((x) => x.id !== iid);
  selInst = null;
  selectPart(p.id);
  markDirty();
}

/* انتخاب نمونهٔ مشخص (v2 — قطعه‌های دارای instances[]): موقعیت/جهت‌گیری/
   وضعیت نمونه مستقل از مشخصات مشترک قطعه ویرایش می‌شود. */
function selectInstance(pid, iid) {
  const p = docPart(pid);
  if (!p || !docInstance(pid, iid)) return selectPart(pid);
  selPart = pid;
  selInst = iid;
  selJoint = null;
  renderParts();
  renderJoints();
  renderPartEditor();
  renderJointEditor();
  highlightSelection();
  updateStatusBar();
}

function _holeRowHtml(h, idx, pid) {
  const isGroove = h.kind === 'groove';
  /* r83 (ایراد ۲ بازبینی): سوراخ proposed هم گرهٔ تأیید صریح دارد —
     شناسهٔ سرور «part_id/k» است. */
  const pend = unapprovedIds(state.unapproved_holes).has(`${pid}/${h.k}`);
  /* §۵ مأموریت: نوع وابستگی سوراخ قابل انتخاب و مقدارش قابل ویرایش
     است — fixed/edge/param/joint/part_ref با فیلدهای ref خودشان. */
  const rule = h.rule || 'fixed';
  const ref = h.ref || {};
  const ruleRef = (f) => {
    if (rule === 'edge' && f === 'edge') {
      return `<select class="form-select form-select-sm" data-hf="ref.edge" title="لبهٔ مرجع">
        ${[['4', '۴ — تهِ u'], ['3', '۳ — سرِ u'], ['2', '۲ — سرِ v'], ['1', '۱ — تهِ v']]
          .map(([v, t]) => `<option value="${v}"${String(ref.edge) === v ? ' selected' : ''}>${t}</option>`).join('')}
      </select>`;
    }
    if (rule === 'edge' && f === 'dist') {
      return `<input class="form-control form-control-sm" dir="ltr" data-hf="ref.dist" value="${ref.dist ?? ''}" placeholder="فاصله از لبه">`;
    }
    if (rule === 'joint' && f === 'joint') {
      return `<select class="form-select form-select-sm" data-hf="ref.joint" title="اتصال مرجع">
        ${(state.doc.joints || []).map((j) => `<option value="${j.id}"${ref.joint === j.id ? ' selected' : ''}>${j.id}</option>`).join('')}
      </select>`;
    }
    if (rule === 'part_ref' && f === 'part') {
      return `<select class="form-select form-select-sm" data-hf="ref.part" title="قطعهٔ مرجع">
        ${(state.doc.parts || []).filter((q) => q.id !== pid)
          .map((q) => `<option value="${q.id}"${ref.part === q.id ? ' selected' : ''}>${q.name || q.id}</option>`).join('')}
      </select>`;
    }
    if (rule === 'part_ref' && f === 'inst') {
      return `<select class="form-select form-select-sm" data-hf="ref.inst" title="نمونهٔ مرجع (خالی = تک‌نمونه)">
        <option value="">—</option>
        ${((docPart(ref.part)?.instances) || []).map((it) =>
          `<option value="${it.id}"${ref.inst === it.id ? ' selected' : ''}>${it.id}</option>`).join('')}
      </select>`;
    }
    if (rule === 'part_ref' && f === 'prop') {
      return `<select class="form-select form-select-sm" data-hf="ref.prop">
        ${[['center', 'مرکز'], ['lo', 'لبهٔ پایین'], ['hi', 'لبهٔ بالا']]
          .map(([v, t]) => `<option value="${v}"${ref.prop === v ? ' selected' : ''}>${t}</option>`).join('')}
      </select>`;
    }
    if (f === 'axis') {
      return `<select class="form-select form-select-sm" data-hf="ref.axis">
        ${['x', 'y', 'z'].map((a) => `<option value="${a}"${ref.axis === a ? ' selected' : ''}>${a}</option>`).join('')}
      </select>`;
    }
    if (f === 'off') {
      return `<input class="form-control form-control-sm" dir="ltr" data-hf="ref.off" value="${ref.off ?? ''}" placeholder="آفست">`;
    }
    return '';
  };
  const refRows = rule === 'fixed' ? '' : `
    <div class="row g-2 mt-1 border-top pt-2">
      ${rule === 'edge' ? `
      <div class="col-6 col-lg-3"><label class="small text-muted">لبهٔ مرجع</label>${ruleRef('edge')}</div>
      <div class="col-6 col-lg-3"><label class="small text-muted">فاصله از لبه</label>${ruleRef('dist')}</div>` : ''}
      ${rule === 'param' ? `
      <div class="col-12"><div class="small text-muted">پارامتری: x/y خودشان عبارت‌اند (از پارامترهای محصول)</div></div>` : ''}
      ${rule === 'joint' ? `
      <div class="col-6 col-lg-3"><label class="small text-muted">اتصال مرجع</label>${ruleRef('joint')}</div>
      <div class="col-6 col-lg-3"><label class="small text-muted">محور از اتصال</label>${ruleRef('axis')}</div>` : ''}
      ${rule === 'part_ref' ? `
      <div class="col-6 col-lg-3"><label class="small text-muted">قطعهٔ مرجع</label>${ruleRef('part')}</div>
      <div class="col-6 col-lg-3"><label class="small text-muted">نمونهٔ مرجع</label>${ruleRef('inst')}</div>
      <div class="col-4 col-lg-2"><label class="small text-muted">ویژگی</label>${ruleRef('prop')}</div>
      <div class="col-4 col-lg-2"><label class="small text-muted">محور</label>${ruleRef('axis')}</div>
      <div class="col-4 col-lg-2"><label class="small text-muted">آفست</label>${ruleRef('off')}</div>` : ''}
    </div>`;
  return `
  <div class="border rounded p-2 mb-2" data-geo-hole="${idx}">
    <div class="d-flex align-items-center gap-2 mb-1 flex-wrap">
      <input class="form-control form-control-sm" dir="ltr" style="max-width: 130px"
             data-hf="__k" value="${h.k}" title="شناسهٔ پایدار سوراخ — تغییر کنترل‌شده با به‌روزرسانی ارجاع‌های اتصال"
             data-err-where="parts[${pid}].holes[${h.k}].k">
      <select class="form-select form-select-sm w-auto" data-hf="rule"
              title="نوع وابستگی سوراخ در تغییر اندازه (§۵)">
        ${Object.entries(RULE_FA).map(([v, t]) =>
          `<option value="${v}"${rule === v ? ' selected' : ''}>${t}</option>`).join('')}
      </select>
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
      ${h.through === true ? '<span class="badge" style="background:#d9822b">عبوری</span>'
        : (h.through === false ? '<span class="badge bg-dark">کور</span>' : '')}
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
    ${refRows}
  </div>`;
}

/* تغییر کنترل‌شدهٔ شناسهٔ سوراخ (§۹): اعتبارسنجی قالب و یکتایی + به‌روزرسانی
   ارجاع‌های اتصال (j.a.hole / j.b.hole روی همان قطعه و فهرست سوراخ‌های
   سر اتصال j.a.holes — r84) — هیچ اتصالی به‌اشتباه به سوراخ دیگری
   نمی‌افتد. v2: نام k در کل قطعه (مشترک + همهٔ extraهای نمونه‌ها) یکتاست
   و ارجاع‌های نمونه‌دار فقط روی همان نمونه به‌روز می‌شوند. */
function _renameHole(p, oldK, newK) {
  newK = (newK || '').trim();
  const kRe = /^[a-z][a-z0-9_]{0,31}$/;
  if (newK === oldK) return true;
  if (!kRe.test(newK)) {
    alert('شناسهٔ سوراخ باید با حرف لاتین کوچک شروع شود و فقط حرف/رقم/_ باشد.');
    return false;
  }
  const part = docPart(p.id);
  const allKs = new Set([
    ...(part?.holes || []).map((h) => h.k),
    ...(part?.instances || []).flatMap((it) =>
      (it.extra_holes || []).map((h) => h.k)),
  ]);
  if (allKs.has(newK)) {
    alert(`شناسهٔ «${newK}» در این قطعه تکراری است.`);
    return false;
  }
  let nRefs = 0;
  for (const j of state.doc.joints || []) {
    for (const side of ['a', 'b']) {
      if (j[side]?.part !== p.id) continue;
      // سوراخ اختصاصی نمونه: فقط ارجاع‌های همان نمونه
      if (p.instId && j[side].inst !== p.instId) continue;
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
  /* p = {holes, id, instId?} — instId برای سوراخ‌های اختصاصی نمونه:
     شناسهٔ تأیید «part/k@inst» و محل خطای نمونه است. */
  const holes = p.holes || [];
  const holeApproveId = (k) => p.instId ? `${p.id}/${k}@${p.instId}` : `${p.id}/${k}`;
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
        if (f === 'kind' || f === 'face' || f === 'rule') {
          h[f] = inp.value;
          if (f === 'rule') {
            /* تغییر نوع وابستگی: ref تازه با مقادیر معقول پیش‌فرض (§۵) —
               fixed = بدون ref؛ بقیه ref خودشان را می‌خواهند */
            if (inp.value === 'fixed' || inp.value === 'param') h.ref = {};
            else if (inp.value === 'edge') h.ref = { edge: '4', dist: 20 };
            else if (inp.value === 'joint') h.ref = { joint: (state.doc.joints || [])[0]?.id || '', axis: 'y' };
            else if (inp.value === 'part_ref') h.ref = { part: '', prop: 'center', axis: 'y' };
          }
          renderPartEditor();    // فیلدهای ref تازه رندر شوند
        } else if (f.startsWith('ref.')) {
          const rf = f.slice(4);
          h.ref = h.ref || {};
          h.ref[rf] = (rf === 'dist' || rf === 'off')
            ? _numOrStr(inp.value) : inp.value;
          if (rf === 'part') { delete h.ref.inst; renderPartEditor(); }
          markDirty();
        } else if (['x', 'y', 'dia', 'depth', 'width', 'end_x', 'end_y'].includes(f)) {
          h[f] = _numOrStr(inp.value);
        }
        markDirty();
      });
    });
  });
  host.querySelectorAll('[data-geo-hole-del]').forEach((b) => {
    b.addEventListener('click', () => {
      holes.splice(Number(b.dataset.geoHoleDel), 1);
      renderPartEditor();
      markDirty();
    });
  });
  /* r83: تأیید تک‌سوراخ — همان مسیر approveItems با kind=hole و شناسهٔ
     «part_id/k» یا «part_id/k@inst» (بازنگری item_ok). */
  host.querySelectorAll('[data-geo-hole-ok]').forEach((b) => {
    b.addEventListener('click', () => {
      const idx = Number(b.closest('[data-geo-hole]')?.dataset.geoHole);
      const h = holes[idx];
      if (h) approveItems('hole', [holeApproveId(h.k)]);
    });
  });
}

/* ── رندر مشترک لنگر (قطعهٔ v1 یا نمونهٔ v2) ──────────────────────── */
function anchorFieldsHtml(anchor, whereBase, idPrefix) {
  const a = anchor || {};
  const pos = a.pos || {};
  let html = fieldRow('نوع لنگر', selectHtml(`${idPrefix}-kind`,
    Object.entries(ANCHOR_KIND_FA), a.kind));
  if (a.kind === 'side') {
    html += fieldRow('سمت', selectHtml(`${idPrefix}-side`,
      [['left', 'وادار چپ'], ['right', 'وادار راست']], a.side));
  } else if (['plane', 'front', 'absolute'].includes(a.kind)) {
    html += fieldRow('مکان x (عبارت)', _posInput('x', pos.x, whereBase, idPrefix))
      + fieldRow('مکان y (عبارت)', _posInput('y', pos.y, whereBase, idPrefix))
      + fieldRow('مکان z (عبارت)', _posInput('z', pos.z, whereBase, idPrefix));
  } else if (a.kind === 'joint') {
    html += fieldRow('اتصال مرجع', selectHtml(`${idPrefix}-jid`,
        (state.doc.joints || []).map((j) => [j.id, j.id]), a.joint?.id))
      + fieldRow('محور از اتصال', selectHtml(`${idPrefix}-jaxis`,
        [['x', 'x'], ['y', 'y'], ['z', 'z']], a.joint?.axis))
      + fieldRow('مکان x (عبارت)', _posInput('x', pos.x, whereBase, idPrefix))
      + fieldRow('مکان z (عبارت)', _posInput('z', pos.z, whereBase, idPrefix));
  }
  return html;
}

function wireAnchorInputs(holder, anchor, idPrefix, onChange) {
  const kindSel = holder.querySelector(`#${idPrefix}-kind`);
  if (!kindSel) return;
  const bindExpr = (axis) => {
    const el = holder.querySelector(`#${idPrefix}-p-${axis}`);
    if (!el) return;
    el.addEventListener('input', () => {
      anchor.pos = anchor.pos || {};
      anchor.pos[axis] = _numOrStr(el.value);
      onChange();
    });
  };
  ['x', 'y', 'z'].forEach(bindExpr);
  const sideEl = holder.querySelector(`#${idPrefix}-side`);
  if (sideEl) sideEl.addEventListener('change', () => {
    anchor.side = sideEl.value;
    onChange();
  });
  const jidEl = holder.querySelector(`#${idPrefix}-jid`);
  if (jidEl) jidEl.addEventListener('change', () => {
    anchor.joint = anchor.joint || {};
    anchor.joint.id = jidEl.value;
    onChange();
  });
  const jaxEl = holder.querySelector(`#${idPrefix}-jaxis`);
  if (jaxEl) jaxEl.addEventListener('change', () => {
    anchor.joint = anchor.joint || {};
    anchor.joint.axis = jaxEl.value;
    onChange();
  });
}

/* ── ویرایشگر نمونهٔ صریح (v2 — §۷ مأموریت) ──────────────────────────
 * هر نمونه مستقل: لنگر، جهت‌گیری، وضعیت تأیید و سوراخ‌های اختصاصی خودش
 * را دارد و در همان لحظه روی صحنه/پیش‌نمایش اثر می‌کند. */
function renderInstanceEditor(p, it) {
  const pend = unapprovedIds(state.unapproved_parts)
    .has(`${p.id}@${it.id}`);
  const a = it.anchor || {};
  const o = it.orient || {};
  const extraHoles = it.extra_holes || [];
  const rules = it.hole_rules || {};
  const rulesList = Object.entries(rules).map(([k, r]) => `
    <span class="badge bg-light text-dark" dir="ltr" title="قاعدهٔ بازنویسی‌شده روی نمونه">
      ${k} → ${RULE_FA[r.rule || 'fixed'] || r.rule}${r.tag ? ` · ${r.tag}` : ''}</span>`)
    .join(' ');
  if (!it.anchor) it.anchor = a;
  partEdEl.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-2 flex-wrap">
      <span class="badge bg-dark" dir="ltr">${p.name || p.id} / ${it.id}</span>
      ${pend ? '<span class="badge bg-warning text-dark">نمونهٔ پیشنهادی</span>'
             : '<span class="badge bg-success">تأییدشده</span>'}
      ${pend ? `<button type="button" id="geo-inst-ok" class="btn btn-sm btn-outline-success ms-auto">تأیید این نمونه</button>` : ''}
      <button type="button" id="geo-inst-dup" class="btn btn-sm btn-outline-secondary">تکثیر نمونه</button>
      <button type="button" id="geo-inst-del" class="btn btn-sm btn-outline-danger">حذف این نمونه</button>
    </div>
    <div class="small text-muted mb-2">
      نمونهٔ مستقل از قطعهٔ «${p.name || p.id}» — مشخصات مشترک (ابعاد/سوراخ/بارکد) روی قطعهٔ پایه
      ویرایش می‌شود؛ جای‌گذاری و جهت‌گیری این‌جاست.
      <button type="button" id="geo-inst-to-part" class="btn btn-sm btn-link p-0">ویرایش قطعهٔ پایه ←</button>
    </div>
    <div id="geo-inst-anchor">${anchorFieldsHtml(a, `parts[${p.id}].instances[${it.id}].anchor`, 'geo-inst')}</div>
    <hr class="my-2">
    ${fieldRow('جهت نمونه: محور u', selectHtml('geo-inst-u', AXIS_OPTS, vecKey(o.u)))}
    ${fieldRow('جهت نمونه: محور v', selectHtml('geo-inst-v', AXIS_OPTS, vecKey(o.v)))}
    ${fieldRow('جهت نمونه: نرمال صورت ۶', selectHtml('geo-inst-n6', AXIS_OPTS, vecKey(o.n6)))}
    <div id="geo-p-orient-hint" class="small text-danger"></div>
    <hr class="my-3">
    <div class="d-flex align-items-center gap-2 mb-2">
      <b class="small">سوراخ‌های اختصاصی این نمونه (${toFa(extraHoles.length)})</b>
      <span class="small text-muted">سوراخ مشترک قطعه در «قطعهٔ پایه» ویرایش می‌شود</span>
      <button type="button" id="geo-inst-hole-add" class="btn btn-sm btn-outline-primary ms-auto">+ سوراخ نمونه</button>
    </div>
    <div id="geo-inst-holes">${extraHoles.map((h, i) => _holeRowHtml(h, i, p.id)).join('')
      || '<div class="small text-muted">سوراخ اختصاصی ندارد — سوراخ‌های مشترک از قطعهٔ پایه می‌آیند</div>'}</div>
    ${rulesList ? `<hr class="my-2"><div class="small text-muted mb-1">
      قواعد بازنویسی‌شده روی این نمونه (وابستگی‌های اختصاصی):</div>
      <div class="d-flex flex-wrap gap-1">${rulesList}</div>` : ''}`;

  wireAnchorInputs(partEdEl, a, 'geo-inst', markDirty);
  const kindSel = partEdEl.querySelector('#geo-inst-kind');
  if (kindSel) kindSel.addEventListener('change', () => {
    a.kind = kindSel.value;
    it.anchor = a;
    markDirty();
    renderPartEditor();
  });
  const bindAxis = (sel, key) => {
    const el = partEdEl.querySelector(sel);
    if (!el) return;
    el.addEventListener('change', (e) => {
      const v = e.target.value;
      if (v) { it.orient = it.orient || {}; it.orient[key] = AXES[v]; }
      else if (it.orient) { delete it.orient[key]; }
      _checkOrthoOrient(it.orient, partEdEl);
      markDirty();
    });
  };
  bindAxis('#geo-inst-u', 'u');
  bindAxis('#geo-inst-v', 'v');
  bindAxis('#geo-inst-n6', 'n6');
  _wireHoleInputs(partEdEl.querySelector('#geo-inst-holes'),
    { holes: extraHoles, id: p.id, instId: it.id });
  document.getElementById('geo-inst-hole-add').addEventListener('click', () => {
    it.extra_holes = it.extra_holes || [];
    let n = 1;
    const all = new Set([...(p.holes || []).map((h) => h.k),
      ...it.extra_holes.map((h) => h.k)]);
    while (all.has(`h_new_${n}`)) n++;
    it.extra_holes.push({
      k: `h_new_${n}`, kind: 'drill', face: '6', rule: 'fixed',
      x: 50, y: 50, dia: 8, depth: 12, origin: 'manual', status: 'proposed',
    });
    renderPartEditor();
    markDirty();
  });
  const okBtn = document.getElementById('geo-inst-ok');
  if (okBtn) okBtn.addEventListener('click', () =>
    approveItems('part', [`${p.id}@${it.id}`]));
  document.getElementById('geo-inst-dup').addEventListener('click', () =>
    duplicateInstance(p, it));
  document.getElementById('geo-inst-del').addEventListener('click', () =>
    deleteInstance(p, it));
  document.getElementById('geo-inst-to-part').addEventListener('click', () =>
    selectPart(p.id));
  _checkOrthoOrient(it.orient, partEdEl);
  applyErrorHighlights();
}

function _checkOrthoOrient(o, root) {
  const hint = root.querySelector('#geo-p-orient-hint');
  if (!hint || !o) return;
  const dot = (a, b) => (a || []).reduce((s, v, i) => s + v * (b || [])[i], 0);
  const bad = (o.u && o.v && dot(o.u, o.v) !== 0) ||
    (o.u && o.n6 && dot(o.u, o.n6) !== 0) ||
    (o.v && o.n6 && dot(o.v, o.n6) !== 0);
  hint.textContent = bad
    ? 'محورها عمود بر هم نیستند — پیش‌نمایش خطای اسکیما می‌دهد.'
    : '';
}

/* ── درب فرم‌رفتگی + برنامهٔ CNC پارامتریک (مأموریت درب) ───────────── */
function doorProfileHtml(p) {
  const pr = p.profile || {};
  const cnc = p.cnc || {};
  const hasCnc = !!(cnc.text || '').trim();
  const kb = hasCnc ? Math.max(1, Math.round((cnc.text || '').length / 1024)) : 0;
  return `
  <div class="border rounded-3 p-2 mb-2 bg-light">
    <div class="d-flex align-items-center gap-2 mb-2">
      <b class="small">پروفایل درب (فرورفتگی)</b>
      <span class="small text-muted">نمای فروشگاه: قاب + پنل فرورفته</span>
      ${pr.kind === 'recess' ? '<span class="badge bg-success ms-auto">فعال</span>'
        : '<span class="badge bg-secondary ms-auto">خاموش</span>'}
    </div>
    <div class="row g-2">
      <div class="col-4"><label class="small text-muted">پهنای قاب (mm)</label>
        <input id="geo-d-frame" class="form-control form-control-sm" dir="ltr"
               value="${pr.frame ?? ''}" placeholder="مثلاً 70"
               data-err-where="parts[${p.id}].profile.frame"></div>
      <div class="col-4"><label class="small text-muted">عمق فرورفتگی (mm)</label>
        <input id="geo-d-depth" class="form-control form-control-sm" dir="ltr"
               value="${pr.depth ?? ''}" placeholder="مثلاً 8"
               data-err-where="parts[${p.id}].profile.depth"></div>
      <div class="col-4"><label class="small text-muted">ریل وسط (mm، اختیاری)</label>
        <input id="geo-d-mid" class="form-control form-control-sm" dir="ltr"
               value="${pr.mid ?? ''}" placeholder="مثلاً 90"
               data-err-where="parts[${p.id}].profile.mid"></div>
    </div>
    <hr class="my-2">
    <div class="d-flex align-items-center gap-2 mb-1 flex-wrap">
      <b class="small">برنامهٔ CNC پارامتریک</b>
      ${hasCnc ? `<span class="badge bg-success">پیوست (${toFa(kb)}KB)</span>` : ''}
      <span class="small text-muted">در سفارش، خودکار به اندازهٔ مشتری کشیده می‌شود</span>
    </div>
    <div class="row g-2 align-items-end">
      <div class="col-7">
        <label class="small text-muted">فایل G-code (.cnc/.nc/.tap)</label>
        <input id="geo-c-file" type="file" class="form-control form-control-sm"
               accept=".cnc,.nc,.tap,.txt">
      </div>
      <div class="col-5">
        <label class="small text-muted">محور طول فایل</label>
        <select id="geo-c-axis" class="form-select form-select-sm">
          <option value="Wd" ${cnc.axis !== 'L' ? 'selected' : ''}>Wd (بُعد دوم قطعه)</option>
          <option value="L" ${cnc.axis === 'L' ? 'selected' : ''}>L (طول قطعه)</option>
        </select>
      </div>
      <div class="col-5">
        <label class="small text-muted">طول مبنای فایل (mm)</label>
        <input id="geo-c-base" class="form-control form-control-sm" dir="ltr"
               value="${cnc.base ?? ''}" placeholder="مثلاً 2000"
               data-err-where="parts[${p.id}].cnc.base">
      </div>
      <div class="col-7 d-flex gap-2">
        ${hasCnc ? `<button type="button" id="geo-c-del" class="btn btn-sm btn-outline-danger">حذف برنامه</button>` : ''}
      </div>
    </div>
  </div>`;
}

function wireDoorProfile(p) {
  const fr = document.getElementById('geo-d-frame');
  const dep = document.getElementById('geo-d-depth');
  const mid = document.getElementById('geo-d-mid');
  const axis = document.getElementById('geo-c-axis');
  const base = document.getElementById('geo-c-base');
  const file = document.getElementById('geo-c-file');
  if (!fr || !dep) return;
  const ensure = () => { p.profile = p.profile || {}; return p.profile; };
  const onExpr = (el, key) => el.addEventListener('input', () => {
    const v = el.value.trim();
    if (!v) {
      const pr = ensure();
      delete pr[key];
      if (!pr.frame && !pr.depth && !pr.mid && !pr.kind) delete p.profile;
      markDirty();
      return;
    }
    ensure()[key] = _numOrStr(v);
    ensure().kind = 'recess';
    markDirty();
  });
  onExpr(fr, 'frame');
  onExpr(dep, 'depth');
  onExpr(mid, 'mid');
  if (axis) axis.addEventListener('change', () => {
    if (p.cnc) { p.cnc.axis = axis.value; markDirty(); }
  });
  if (base) base.addEventListener('input', () => {
    if (p.cnc || base.value.trim()) {
      p.cnc = p.cnc || {};
      p.cnc.base = _numOrStr(base.value);
      markDirty();
    }
  });
  if (file) file.addEventListener('change', async () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (f.size > 2 * 1024 * 1024) {
      alertEl.innerHTML = '<div class="text-danger small">فایل CNC بیش از ۲ مگابایت است.</div>';
      return;
    }
    const text = await f.text();
    p.cnc = p.cnc || {};
    p.cnc.text = text;
    if (!p.cnc.axis) p.cnc.axis = 'Wd';
    if (p.cnc.base == null) {
      p.cnc.base = _numOrStr(String(
        (p.cnc.axis === 'L' ? (p.size || {}).L : (p.size || {}).Wd) ?? ''));
    }
    markDirty();
    renderPartEditor();
  });
  const del = document.getElementById('geo-c-del');
  if (del) del.addEventListener('click', () => {
    delete p.cnc;
    markDirty();
    renderPartEditor();
  });
}

function renderPartEditor() {
  const p = selPart && docPart(selPart);
  if (!p) {
    partEdEl.innerHTML = '<div class="small text-muted">قطعه‌ای از صحنه یا فهرست انتخاب کنید</div>';
    return;
  }
  // v2: نمونهٔ انتخاب‌شده → ویرایشگر نمونه
  if (selInst) {
    const it = docInstance(p.id, selInst);
    if (it) return renderInstanceEditor(p, it);
  }
  const hasInsts = !!(p.instances || []).length;
  const pend = unapprovedIds(state.unapproved_parts).has(p.id);
  /* A1 (بازبینی مرورگر): سوراخ‌های پیشنهادی همین قطعه — تأیید گروهی با
   * همان الگوی «تأیید همهٔ اتصال‌ها». بدون این، بازسازی dayan32 یعنی
   * ۱۱۸ کلیک تک‌تک؛ شناسهٔ سرور «part_id/k» (یا «part_id/k@inst») است. */
  const pendHoleIds = [...unapprovedIds(state.unapproved_holes)]
    .filter((x) => x.startsWith(p.id + '/'));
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
      <button type="button" id="geo-part-add-inst" class="btn btn-sm btn-outline-primary">+ نمونهٔ مستقل</button>
    </div>
    <div class="small text-muted mb-2">
      منبع: ${bomInfo}
      ${p.barcode ? ` · بارکد <code dir="ltr">${p.barcode}</code>` : ''}
    </div>
    ${fieldRow('نام نمایشی', `<input id="geo-p-name" class="form-control form-control-sm" value="${p.name || ''}">`)}
    ${fieldRow('نقش قطعه', selectHtml('geo-p-role', ROLE_OPTS, p.role))}
    ${hasInsts ? `
      <div class="alert alert-light border small py-2">
        این قطعه <b>${toFa(p.instances.length)} نمونهٔ مستقل</b> دارد
        (instances) — مشخصات مشترک این‌جاست؛ جای‌گذاری/جهت‌گیری/وضعیت هر
        نمونه از فهرست قطعه‌ها (ردیف‌های <i class="bi bi-box"></i>) یا کلیک
        روی همان نمونه در صحنه ویرایش می‌شود.
        ${p.instances.some((it) => (it.status || p.status) !== 'approved')
          ? '<div class="text-warning-emphasis mt-1">نمونهٔ پیشنهادی وجود دارد — تا تأیید طراح تولید نمی‌گیرد.</div>' : ''}
      </div>` : fieldRow('تعداد نمونه (qty)', `<input id="geo-p-qty" type="number" min="1" max="300" class="form-control form-control-sm" dir="ltr" value="${p.qty || 1}" data-err-where="parts[${p.id}].qty">`)}
    <div class="row g-2 mb-2">
      <div class="col-4"><label class="small text-muted">طول L (عبارت)</label>
        <input id="geo-p-L" class="form-control form-control-sm" dir="ltr" value="${sz.L ?? ''}" data-err-where="parts[${p.id}].size.L"></div>
      <div class="col-4"><label class="small text-muted">عرض Wd (عبارت)</label>
        <input id="geo-p-Wd" class="form-control form-control-sm" dir="ltr" value="${sz.Wd ?? ''}" data-err-where="parts[${p.id}].size.Wd"></div>
      <div class="col-4"><label class="small text-muted">ضخامت T (عبارت)</label>
        <input id="geo-p-T" class="form-control form-control-sm" dir="ltr" value="${sz.T ?? ''}" data-err-where="parts[${p.id}].size.T"></div>
    </div>
    ${(p.role === 'door' || p.role === 'drawer_front') ? doorProfileHtml(p) : ''}
    ${hasInsts ? '' : `<div id="geo-part-anchor">${anchorFieldsHtml(a, `parts[${p.id}].anchor`, 'geo-p')}</div>`}
    ${hasInsts ? '' : `
      ${fieldRow('جهت: محور u', selectHtml('geo-p-u', AXIS_OPTS, vecKey(o.u)))}
      ${fieldRow('جهت: محور v', selectHtml('geo-p-v', AXIS_OPTS, vecKey(o.v)))}
      ${fieldRow('جهت: نرمال صورت ۶', selectHtml('geo-p-n6', AXIS_OPTS, vecKey(o.n6)))}`}
    <div id="geo-p-orient-hint" class="small text-danger"></div>
    <hr class="my-3">
    <div class="d-flex align-items-center gap-2 mb-2">
      <b class="small">سوراخ‌های مشترک قطعه (${toFa((p.holes || []).length)})</b>
      <span class="small text-muted">مختصات محلی — برای همهٔ نمونه‌ها یکی است</span>
      ${pendHoleIds.length ? `<button type="button" id="geo-holes-ok"
          class="btn btn-sm btn-outline-success ms-auto"
          title="تأیید همهٔ سوراخ‌های پیشنهادی این قطعه در یک مرحله (A1)">
          تأیید همهٔ سوراخ‌ها (${toFa(pendHoleIds.length)})</button>` : ''}
      <button type="button" id="geo-hole-add"
              class="btn btn-sm btn-outline-primary ${pendHoleIds.length ? '' : 'ms-auto'}">+ سوراخ ثابت</button>
    </div>
    <div id="geo-holes">${(p.holes || []).map((h, i) => _holeRowHtml(h, i, p.id)).join('')
      || '<div class="small text-muted">سوراخی ندارد</div>'}</div>`;

  if (!hasInsts) {
    if (!p.anchor) p.anchor = a;
    const anchorHolder = partEdEl.querySelector('#geo-part-anchor');
    wireAnchorInputs(anchorHolder, a, 'geo-p', markDirty);
    const kindSel = anchorHolder.querySelector('#geo-p-kind');
    if (kindSel) kindSel.addEventListener('change', () => {
      a.kind = kindSel.value;
      p.anchor = a;
      markDirty();
      renderPartEditor();
    });
    const bindAxis = (sel, key) => {
      const el = partEdEl.querySelector(sel);
      if (!el) return;
      el.addEventListener('change', (e) => {
        const v = e.target.value;
        if (v) { p.orient = p.orient || {}; p.orient[key] = AXES[v]; }
        else if (p.orient) { delete p.orient[key]; }
        checkOrtho(p);
        markDirty();
      });
    };
    bindAxis('#geo-p-u', 'u');
    bindAxis('#geo-p-v', 'v');
    bindAxis('#geo-p-n6', 'n6');
  }

  document.getElementById('geo-p-name').addEventListener('input', (e) => {
    p.name = e.target.value; markDirty();
  });
  const holesOkBtn = partEdEl.querySelector('#geo-holes-ok');   // A1
  if (holesOkBtn) holesOkBtn.addEventListener('click', () => {
    approveItems('hole', pendHoleIds);
  });
  document.getElementById('geo-p-role').addEventListener('change', (e) => {
    p.role = e.target.value; markDirty();
    // نقش درب/درب کشو → بخش پروفایل/CNC ظاهر می‌شود (مأموریت درب)
    if (p.role === 'door' || p.role === 'drawer_front') renderPartEditor();
  });
  if (!hasInsts) {
    document.getElementById('geo-p-qty').addEventListener('input', (e) => {
      p.qty = Math.max(1, parseInt(e.target.value || '1', 10));
      markDirty();
    });
  }
  ['L', 'Wd', 'T'].forEach((f) => {
    document.getElementById(`geo-p-${f}`).addEventListener('input', (e) => {
      p.size = p.size || {};
      p.size[f] = _numOrStr(e.target.value);
      markDirty();
    });
  });
  if (p.role === 'door' || p.role === 'drawer_front') wireDoorProfile(p);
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
  document.getElementById('geo-part-add-inst')
    .addEventListener('click', () => addInstance(p));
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
   چسبیده‌اند و بتواند سوراخ سر را از اتصال جدا/به آن افزود.
   v2: سوراخ‌های اختصاصی نمونهٔ انتخاب‌شده هم دیده می‌شوند. */
function _jointSideHolesHtml(j, side, label) {
  const s = j[side] || {};
  const holes = s.holes && s.holes.length ? s.holes : (s.hole ? [s.hole] : []);
  const part = docPart(s.part);
  const it = s.inst ? docInstance(s.part, s.inst) : null;
  const pool = [...(part?.holes || []),
                ...(it?.extra_holes || [])];
  const chips = pool
    .filter((h) => holes.includes(h.k))
    .map((h) => `<span class="badge bg-light text-dark" dir="ltr">${h.k}</span>`)
    .join(' ');
  return `
  <div class="border rounded p-2 mb-2 d-flex align-items-center gap-2 flex-wrap">
    <span class="small text-muted">${label}${s.inst ? ` — نمونه <code dir="ltr">${s.inst}</code>` : ''} — همهٔ سوراخ‌های این اتصال:</span>
    ${chips || '<span class="small text-muted">فقط سوراخ اصلی</span>'}
    ${holes.length > 1
      ? '<span class="badge bg-info text-dark">چندسوراخی — همه باید روی محور کانال باشند</span>'
      : ''}
  </div>`;
}

function holeOptionText(h) {
  return `${h.k} · ${h.kind} صورت ${h.face} · x=${h.x} y=${h.y}`;
}

/* سوراخ‌های قابل ارجاع یک سر اتصال: مشترکِ قطعه + اختصاصیِ نمونه */
function _sideHolePool(pid, iid) {
  const p = docPart(pid);
  if (!p) return [];
  const it = iid ? docInstance(pid, iid) : null;
  return [...(p.holes || []), ...(it?.extra_holes || [])];
}

function renderJointEditor() {
  const j = selJoint && docJoint(selJoint);
  if (!j) {
    jointEdEl.innerHTML = '<div class="small text-muted">اتصالی از فهرست انتخاب کنید</div>';
    return;
  }
  const pend = unapprovedIds(state.unapproved_joints).has(j.id);
  const partOpts = (state.doc.parts || []).map((p) => [p.id, `${p.name} (${p.id})`]);
  /* v2: اگر قطعهٔ طرف، نمونه‌های صریح دارد، انتخاب نمونه الزامی است —
     «چند نمونهٔ مشابه» دیگر اتصال‌شان مسدود نیست (اصلاح حیاتی ۱). */
  const instOpts = (pid) => (docPart(pid)?.instances || [])
    .map((it) => [it.id, `${it.id} (${(it.anchor || {}).kind})`]);
  const sideRow = (side) => {
    const s = j[side] || {};
    const p = docPart(s.part);
    const insts = instOpts(s.part);
    return `
    <div class="col-6">${fieldRow(`قطعهٔ ${side.toUpperCase()}`, selectHtml(`geo-j-p${side}`, partOpts, s.part))}</div>
    ${insts.length ? `
    <div class="col-6">${fieldRow(`نمونهٔ ${side.toUpperCase()}`, selectHtml(`geo-j-i${side}`,
      [[s.inst || '', s.inst ? s.inst : '— نمونه انتخاب کنید —'], ...insts], s.inst))}</div>`
      : ''}
    <div class="col-6">${fieldRow(`سوراخ ${side.toUpperCase()} (شناسهٔ پایدار)`, selectHtml(`geo-j-h${side}`, [], s.hole))}</div>`;
  };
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
      ${sideRow('a')}
      ${sideRow('b')}
    </div>
    ${_jointSideHolesHtml(j, 'a', 'سر A')}
    ${_jointSideHolesHtml(j, 'b', 'سر B')}
    ${fieldRow('عبارت مختصات مشترک (coord)', exprInput('geo-j-coord', j.coord?.expr))}
    ${fieldRow('محور (اختیاری)', selectHtml('geo-j-axis',
      [['', '—'], ['x', 'x'], ['y', 'y'], ['z', 'z']], j.axis || ''))}`;

  const fillHoles = (side, desired) => {
    const sel = document.getElementById(`geo-j-h${side}`);
    if (!sel) return;
    const s = j[side] || {};
    const holes = _sideHolePool(s.part, s.inst)
      .map((h) => [h.k, holeOptionText(h)]);
    const cur = desired ?? sel.value;
    sel.innerHTML = holes.map(([v, t]) =>
      `<option value="${v}">${t}</option>`).join('');
    if (holes.some(([v]) => v === cur)) sel.value = cur;
  };
  fillHoles('a', j.a?.hole);
  fillHoles('b', j.b?.hole);

  const wireSide = (side) => {
    const pSel = document.getElementById(`geo-j-p${side}`);
    if (pSel) pSel.addEventListener('change', (e) => {
      j[side] = { part: e.target.value, hole: null };
      // r84: فهرست سوراخ‌های سر هم با قطعه ریست می‌شود — سوراخِ قطعهٔ
      // قبلی نباید در اتصالِ قطعهٔ جدید بماند
      delete j[side].inst;
      markDirty();
      renderJointEditor();
    });
    const iSel = document.getElementById(`geo-j-i${side}`);
    if (iSel) iSel.addEventListener('change', () => {
      if (iSel.value) j[side].inst = iSel.value;
      else delete j[side].inst;
      j[side].hole = null;
      j[side].holes = [];
      markDirty();
      renderJointEditor();
    });
    const hSel = document.getElementById(`geo-j-h${side}`);
    if (hSel) hSel.addEventListener('change', (e) => {
      j[side].hole = e.target.value;
      // سوراخ اصلی عوض شد → فهرست سر همان تک‌سوراخ می‌شود (هیچ سوراخ
      // سرِ از قطعهٔ قبلی به‌اشتباه نمی‌ماند)
      j[side].holes = [j[side].hole];
      markDirty();
      renderJointEditor();
    });
  };
  wireSide('a');
  wireSide('b');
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
    setSaveState(errs.length ? 'ذخیره شد (خطای اسکیما)' : 'ذخیره شد ✓',
                 errs.length ? 'warn' : 'ok');       // B2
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
  const nPend = _pendingDocCount();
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
  givenVals = {};              // A5: مقدارهای آزمایشی هم واگذار شوند
  setSaveState('—', '');       // B2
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
