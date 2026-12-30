/* استودیو سوراخ‌کاری — نمای سه‌بعدی محصول واقعی + اصلاح اتصال‌ها.
 *
 * پیلود از #id-drill-payload می‌آید (drill_studio.studio_payload برای
 * خانوادهٔ مولد، drill_archive.archive_payload برای آرشیو سوراخکاری) —
 * هر دو یک اسکیما: panels (باکس + فریم + سوراخ‌های جهانی) و connections
 * (شناسهٔ عددی، دو سر، وضعیت جفت‌شدن).
 *
 * درخواست‌های کارگاه (r54b):
 *  - شناسهٔ سوراخ/اتصال فقط عددی نمایش داده می‌شود.
 *  - برچسب شناسه‌ها پیش‌فرض خاموش است (دکمهٔ «برچسب شناسه‌ها»).
 *  - برچسب اندازه فقط عدد و cm — بدون کلمهٔ فارسی و بدون پس‌زمینهٔ سفید.
 */
import * as THREE from 'three';

const cm = (mm) => Math.round(mm / 10);
const toFa = (s) => String(s).replace(/\d/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[d]);

const payload = JSON.parse(
  document.getElementById('id-drill-payload').textContent);
const host = document.getElementById('drill-canvas');
const listEl = document.getElementById('drill-list');
const editorEl = document.getElementById('drill-editor');
const alertEl = document.getElementById('drill-alert');
const csrf = document.querySelector('[name=csrfmiddlewaretoken]')?.value ||
  (document.cookie.split('; ').find((r) => r.startsWith('csrftoken=')) || '')
    .split('=')[1];
const SAVE_URL = window.__DRILL_FAMILY__ === 'archive'
  ? window.__DRILL_SAVE_URL__ : window.__DRILL_MANIFEST_URL__;

/* ── وضعیت ─────────────────────────────────────────────────────────── */
let connections = JSON.parse(JSON.stringify(payload.connections || []));
let selected = null;          // شناسهٔ اتصال انتخاب‌شده
let labelsOn = false;         // برچسب شناسه‌ها: پیش‌فرض خاموش
const panelByName = {};
(payload.panels || []).forEach((p) => { panelByName[p.name] = p; });

const ROLE_COLORS = {
  panel_v: 0xd9c9a3, bottom: 0xc9b28c, top: 0xc9b28c, shelf: 0xe3d4b0,
  post: 0xb8a47e, back_rail: 0xb8a47e, door: 0xa8b5c2, drawer_front: 0xa8b5c2,
  drawer_box: 0xcdb891, back: 0x9aa08f, part: 0xd0c8b8, slide: 0x8a94a6,
};
const HOLE_COLORS = {
  pocket: 0x2b6cb0,     // کانال لبه
  drill: 0x444444,      // پایه
  groove: 0x7c6f5a,
};
const A_COLOR = 0xd64545;
const B_COLOR = 0x2b6cb0;

/* ── صحنه ──────────────────────────────────────────────────────────── */
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf4f1ea);
const camera = new THREE.PerspectiveCamera(45, 1, 1, 20000);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
host.appendChild(renderer.domElement);
const controls = new (await import('three/addons/controls/OrbitControls.js'))
  .OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;

const u = (v) => v / 10;                       // میلی‌متر → واحد صحنه
const bounds = payload.bounds || { w: 800, h: 1800, d: 500 };
const C = new THREE.Vector3(u(bounds.w) / 2, u(bounds.h) / 2, u(bounds.d) / 2);

const worldG = new THREE.Group(); scene.add(worldG);   // قطعه‌ها
const holeG = new THREE.Group(); scene.add(holeG);     // سوراخ‌ها
const labelG = new THREE.Group(); scene.add(labelG);   // برچسب‌های شناسه
const selG = new THREE.Group(); scene.add(selG);       // هایلایت انتخاب
const dimG = new THREE.Group(); scene.add(dimG);       // برچسب اندازهٔ قطعه

/* نورپردازی — بدون آن استاندارد-متریال سیاه می‌افتد */
scene.add(new THREE.AmbientLight(0xffffff, 0.75));
const sun = new THREE.DirectionalLight(0xffffff, 1.1);
sun.position.set(1.6, 2.2, 1.9).multiplyScalar(Math.max(u(bounds.w), u(bounds.h)));
scene.add(sun);
const sun2 = new THREE.DirectionalLight(0xfff2dd, 0.45);
sun2.position.set(-1.2, 0.8, -1.5).multiplyScalar(Math.max(u(bounds.w), u(bounds.h)));
scene.add(sun2);

const matFor = (role) => {
  const c = ROLE_COLORS[role] || ROLE_COLORS.part;
  return new THREE.MeshStandardMaterial({
    color: c, roughness: 0.9, metalness: 0.05,
    transparent: true, opacity: 0.92,
  });
};
const edgeMat = new THREE.LineBasicMaterial({ color: 0x5d5240 });

/* ── برچسب: فقط عدد و cm، بدون پس‌زمینه ────────────────────────────── */
function makeLabel(text, color = '#1d1503', size = 84) {
  const cv = document.createElement('canvas');
  cv.width = 1024; cv.height = 200;
  const ctx = cv.getContext('2d');
  ctx.font = `800 ${size}px Vazirmatn, sans-serif`;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.lineWidth = 14; ctx.strokeStyle = 'rgba(255,253,248,0.9)';
  ctx.strokeText(text, 512, 100);          // هالهٔ روشن به‌جای پس‌زمینه
  ctx.fillStyle = color;
  ctx.fillText(text, 512, 100);
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({
    map: t, depthTest: false, sizeAttenuation: false, transparent: true,
  }));
  sp.scale.set(0.22, 0.043, 1);
  return sp;
}

/* ── ساخت قطعه‌ها و سوراخ‌ها ───────────────────────────────────────── */
const holeMeshes = [];   // {mesh, panel, hole}
const panelMeshes = [];
let holeConn = {};       // «name|x|y|face» → شناسهٔ اتصال

function boxEdges(mesh) {
  const eg = new THREE.EdgesGeometry(mesh.geometry);
  const lines = new THREE.LineSegments(eg, edgeMat);
  lines.position.copy(mesh.position);
  return lines;
}

function buildPanels() {
  const selectedSet = selectedHoles();
  (payload.panels || []).forEach((p) => {
    const geo = new THREE.BoxGeometry(u(p.size[0]), u(p.size[1]), u(p.size[2]));
    const mesh = new THREE.Mesh(geo, matFor(p.role));
    mesh.position.set(u(p.pos[0]), u(p.pos[1]), u(p.pos[2]));
    mesh.userData.panel = p;
    worldG.add(mesh);
    worldG.add(boxEdges(mesh));
    panelMeshes.push(mesh);
    (p.holes || []).forEach((h) => {
      const k = `${p.name}|${h.x}|${h.y}|${h.face}`;
      const isSel = selectedSet.get(k);
      const col = isSel ? (isSel === 'a' ? A_COLOR : B_COLOR)
        : (HOLE_COLORS[h.kind] || 0x444444);
      // حفرهٔ واقعی (§۷ مأموریت): استوانه با قطر/عمق در جهت محور —
      // عبوری سرتاسر ضخامت؛ نمایشگر کوچک ورود هم برای کلیک/انتخاب
      if (h.dir && h.kind !== 'groove') {
        const thick = Math.min(p.size[0], p.size[1], p.size[2]);
        const depth = Number(h.depth ?? 12) || 12;
        const through = h.through === true
          || (h.through !== false && depth >= thick - 0.5);
        const len = u(through ? thick + 0.6 : depth);
        const r = u(Math.max(Number(h.dia ?? 8) || 8, 2) / 2);
        const bore = new THREE.Mesh(
          new THREE.CylinderGeometry(r, r, len, 12, 1, true),
          new THREE.MeshLambertMaterial({
            color: 0x2e2e2e, side: THREE.DoubleSide }));
        const dir = new THREE.Vector3(h.dir[0], h.dir[1], h.dir[2])
          .normalize();
        bore.position.set(u(h.world[0]), u(h.world[1]), u(h.world[2]))
          .add(dir.clone().multiplyScalar(len / 2));
        bore.quaternion.setFromUnitVectors(
          new THREE.Vector3(0, 1, 0), dir);
        holeG.add(bore);
      }
      const marker = new THREE.Mesh(
        new THREE.SphereGeometry(u(4.5), 12, 10),
        new THREE.MeshBasicMaterial({ color: col }),
      );
      marker.position.set(u(h.world[0]), u(h.world[1]), u(h.world[2]));
      marker.userData = { panel: p, hole: h };
      holeG.add(marker);
      holeMeshes.push(marker);
      if (labelsOn && holeConn[k]) {
        const sp = makeLabel(toFa(holeConn[k]), '#3a2f1d', 70);
        sp.position.copy(marker.position).add(new THREE.Vector3(0, 0.5, 0));
        labelG.add(sp);
      }
    });
  });
}

function selectedHoles() {
  const set = new Map();
  if (!selected) return set;
  const c = connections.find((x) => x.id === selected);
  if (!c) return set;
  const key = (p, h, side) => set.set(`${p}|${h.x}|${h.y}|${h.face}`, side);
  (c.part_a?.holes || []).forEach((h) => key(c.part_a.name, h, 'a'));
  (c.part_b?.holes || []).forEach((h) => key(c.part_b.name, h, 'b'));
  return set;
}

function indexHoleConns() {
  holeConn = {};
  connections.forEach((c) => {
    (c.part_a?.holes || []).forEach((h) => {
      holeConn[`${c.part_a.name}|${h.x}|${h.y}|${h.face}`] = c.id;
    });
    (c.part_b?.holes || []).forEach((h) => {
      holeConn[`${c.part_b.name}|${h.x}|${h.y}|${h.face}`] = c.id;
    });
  });
}

function refreshScene() {
  [worldG, holeG, labelG, selG, dimG].forEach((g) => {
    while (g.children.length) {
      const o = g.children.pop();
      if (o.geometry) o.geometry.dispose();
      if (o.material) {
        if (o.material.map) o.material.map.dispose();
        o.material.dispose();
      }
    }
  });
  holeMeshes.length = 0;
  indexHoleConns();
  buildPanels();
  if (selected) highlightSelected();
  renderList();
  renderEditor();
}

function highlightSelected() {
  const c = connections.find((x) => x.id === selected);
  if (!c) return;
  const pa = panelByName[c.part_a?.name];
  const pb = panelByName[c.part_b?.name];
  const mk = (p, color) => {
    if (!p) return;
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(u(p.size[0]) + 0.4, u(p.size[1]) + 0.4, u(p.size[2]) + 0.4),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.18 }),
    );
    box.position.set(u(p.pos[0]), u(p.pos[1]), u(p.pos[2]));
    selG.add(box);
  };
  mk(pa, A_COLOR); mk(pb, B_COLOR);
  // برچسب اندازهٔ دو قطعه: فقط عدد و cm، بدون پس‌زمینه
  [pa, pb].forEach((p, i) => {
    if (!p) return;
    const txt = `${toFa(cm(p.size[0]))}×${toFa(cm(p.size[1]))}×${toFa(cm(p.size[2]))} cm`;
    const sp = makeLabel(txt, i === 0 ? '#8a2b2b' : '#1f4f8a', 64);
    sp.position.set(u(p.pos[0]), u(p.pos[1] + p.size[1] / 2) + 1.2, u(p.pos[2]));
    dimG.add(sp);
  });
}

/* ── دوربین و حلقهٔ رندر ───────────────────────────────────────────── */
function frameCamera() {
  const dist = Math.max(u(bounds.w), u(bounds.h), u(bounds.d)) * 2.1;
  camera.position.set(C.x + dist * 0.75, C.y + dist * 0.55, C.z + dist * 0.85);
  controls.target.copy(C);
  controls.update();
}

function resize() {
  const w = host.clientWidth || 600, h = host.clientHeight || 420;
  camera.aspect = w / h; camera.updateProjectionMatrix();
  renderer.setSize(w, h);
}

/* حلقهٔ رندر — چرخش/دَمپ کنترل‌ها و رندر پیوسته */
(function loop() {
  requestAnimationFrame(loop);
  controls.update();
  renderer.render(scene, camera);
})();
window.addEventListener('resize', resize);

/* ── فهرست اتصال‌ها ────────────────────────────────────────────────── */
function renderList() {
  const okCount = connections.filter((c) => c.status?.ok !== false).length;
  const badCount = connections.length - okCount;
  const okB = document.getElementById('drill-count-ok');
  const badB = document.getElementById('drill-count-bad');
  const tabB = document.getElementById('drill-tab-bad');
  if (okB) okB.textContent = `${toFa(okCount)} سالم`;
  if (badB) {
    badB.hidden = badCount === 0;
    badB.textContent = `${toFa(badCount)} خراب`;
  }
  if (tabB) {
    tabB.hidden = badCount === 0;
    tabB.textContent = toFa(badCount);
  }
  const fid = document.getElementById('drill-fid');
  if (fid) fid.textContent = payload.fid || '';

  listEl.innerHTML = connections.map((c) => {
    const bad = c.status?.ok === false;
    const dist = c.status?.dist_mm;
    return `<button type="button" class="list-group-item list-group-item-action ${c.id === selected ? 'active' : ''}" data-cid="${c.id}">
      <span class="dc-id">${toFa(c.id)}</span>
      <span class="dc-desc"><b>${c.desc || ''}</b>
        ${bad ? `<span class="badge bg-danger dc-bad">فاصله ${toFa(dist)} میلی‌متر</span>` : ''}
      </span>
      ${bad ? '<span class="dc-bad badge bg-danger">✕</span>' : '<span class="dc-bad badge bg-success">✓</span>'}
    </button>`;
  }).join('') || '<div class="p-3 small text-muted">اتصالی یافت نشد</div>';
}

listEl.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-cid]');
  if (!btn) return;
  selected = btn.dataset.cid;
  refreshScene();
});

/* ── ویرایش اتصال ──────────────────────────────────────────────────── */
const NUDGES = [['-5', '−۵'], ['-1', '−۱'], ['+1', '+۱'], ['+5', '+۵']];

function holeRow(sideName, sideLabel, hole, hidx) {
  if (!hole) return '';
  const nudge = (f) => NUDGES.map(([d, l]) =>
    `<button type="button" class="btn btn-outline-secondary btn-move" data-nudge="${sideName}|${hidx}|${f}|${d}">${l}</button>`
  ).join('');
  return `<div class="border rounded p-2 mb-2">
    <div class="part-name">${sideLabel}
      <span class="badge bg-light text-dark">صورت ${toFa(hole.face)}</span>
      ${hole.dia ? `<span class="badge bg-light text-dark">Ø${toFa(hole.dia)}</span>` : ''}
      ${hole.kind === 'pocket' ? '<span class="badge bg-primary">کانال</span>' : ''}
    </div>
    <table class="table table-sm mb-1"><tbody><tr>
      <td><label class="small">x (طول)</label><input class="form-control form-control-sm" data-hole="${sideName}|${hidx}|x" value="${hole.x}"></td>
      <td><label class="small">y (عرض)</label><input class="form-control form-control-sm" data-hole="${sideName}|${hidx}|y" value="${hole.y}"></td>
      <td class="align-bottom">${nudge('x')}</td>
      <td class="align-bottom">${nudge('y')}</td>
    </tr></tbody></table>
  </div>`;
}

function renderEditor() {
  const c = connections.find((x) => x.id === selected);
  if (!c) {
    editorEl.innerHTML = '<div class="small text-muted">اتصالی از فهرست انتخاب کنید</div>';
    return;
  }
  const bad = c.status?.ok === false;
  editorEl.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-2">
      <span class="badge bg-dark">اتصال ${toFa(c.id)}</span>
      <span class="small flex-grow-1">${c.desc || ''}</span>
      ${bad ? `<span class="badge bg-danger">فاصلهٔ جفت‌شدن ${toFa(c.status.dist_mm)} میلی‌متر</span>`
            : '<span class="badge bg-success">جفت‌شدن سالم</span>'}
      <button type="button" id="drill-del" class="btn btn-sm btn-outline-danger">حذف اتصال</button>
    </div>
    <div class="dh">قطعهٔ اول (کانال/سر پیچ): ${c.part_a?.name || '—'}</div>
    ${(c.part_a?.holes || []).map((h, i) => holeRow('part_a', c.part_a.name, h, i)).join('')}
    <div class="dh">قطعهٔ دوم (پایه): ${c.part_b?.name || '—'}</div>
    ${(c.part_b?.holes || []).map((h, i) => holeRow('part_b', c.part_b.name, h, i)).join('')}
    <div class="small text-muted mt-2">مختصات روی فایل scx همان قطعه است (میلی‌متر)؛ با دکمه‌ها یا تایپ جابه‌جا کنید و «ذخیره» بزنید.</div>`;
}

function editHole(side, hidx, field, value) {
  const c = connections.find((x) => x.id === selected);
  if (!c) return;
  const h = (c[side]?.holes || [])[hidx];
  if (!h) return;
  const v = parseFloat(value);
  if (field === 'x' || field === 'y') {
    if (!isNaN(v)) h[field] = v;
  }
}

editorEl.addEventListener('input', (e) => {
  const t = e.target.closest('[data-hole]');
  if (!t) return;
  const [side, hidx, field] = t.dataset.hole.split('|');
  editHole(side, Number(hidx), field, t.value);
});

editorEl.addEventListener('click', (e) => {
  const nb = e.target.closest('[data-nudge]');
  if (nb) {
    const [side, hidx, field, d] = nb.dataset.nudge.split('|');
    const c = connections.find((x) => x.id === selected);
    const h = c?.[side]?.holes?.[Number(hidx)];
    if (h) {
      h[field] = Math.round(((h[field] || 0) + Number(d)) * 10) / 10;
      refreshScene();
    }
    return;
  }
  if (e.target.closest('#drill-del')) {
    connections = connections.filter((x) => x.id !== selected);
    selected = null;
    refreshScene();
  }
});

/* ── کلیک روی صحنه → انتخاب اتصال همان سوراخ ───────────────────────── */
const ray = new THREE.Raycaster();
renderer.domElement.addEventListener('pointerdown', (e) => {
  const r = renderer.domElement.getBoundingClientRect();
  const p = new THREE.Vector2(
    ((e.clientX - r.left) / r.width) * 2 - 1,
    -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(p, camera);
  const hits = ray.intersectObjects(holeMeshes, false);
  if (!hits.length) return;
  const { panel, hole } = hits[0].object.userData;
  const cid = holeConn[`${panel.name}|${hole.x}|${hole.y}|${hole.face}`];
  if (cid) { selected = cid; refreshScene(); }
});

/* ── ذخیره و بازنشانی ──────────────────────────────────────────────── */
function serializeConnections() {
  return connections.map((c) => ({
    id: c.id, kind: c.kind || 'confirmat', desc: c.desc || '',
    part_a: {
      name: c.part_a?.name || '',
      holes: (c.part_a?.holes || []).map((h) => ({
        x: h.x, y: h.y, face: h.face, kind: h.kind,
        dia: h.dia ?? null, depth: h.depth ?? null, z: h.z ?? null,
        width: h.width ?? null, end_x: h.end_x ?? null, end_y: h.end_y ?? null,
      })),
    },
    part_b: {
      name: c.part_b?.name || '',
      holes: (c.part_b?.holes || []).map((h) => ({
        x: h.x, y: h.y, face: h.face, kind: h.kind,
        dia: h.dia ?? null, depth: h.depth ?? null, z: h.z ?? null,
        width: h.width ?? null, end_x: h.end_x ?? null, end_y: h.end_y ?? null,
      })),
    },
  }));
}

async function saveConnections(connectionsBody) {
  alertEl.textContent = '';
  const res = await fetch(SAVE_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json', 'X-CSRFToken': csrf,
      'X-Requested-With': 'XMLHttpRequest',
    },
    body: JSON.stringify({ connections: connectionsBody }),
  });
  const data = await res.json().catch(() => null);
  if (res.ok && data?.ok) return { ok: true, data };
  return {
    ok: false,
    errors: data?.errors || ['ذخیره انجام نشد — دوباره تلاش کنید'],
  };
}

/* r67: در حالت نقشهٔ موتور هندسی، دکمه‌های ویرایشگر قدیمی از قالب حذف
   می‌شوند — بایندها باید گارد داشته باشند وگرنه TypeError کل ماژول را
   می‌کشد و صحنه هرگز رندر نمی‌شود (خطای شمارهٔ ۱ ممیزی). */
const GEOMETRY_MODE = !!window.__GEOMETRY_MODE__;

const saveBtnEl = document.getElementById('drill-save');
if (saveBtnEl) saveBtnEl.addEventListener('click', async () => {
  const body = serializeConnections();
  const r = await saveConnections(body);
  if (r.ok) {
    alertEl.innerHTML = '<div class="text-success small">ذخیره شد — صفحه برای اعمال بازتولید می‌شود…</div>';
    setTimeout(() => window.location.reload(), 700);
  } else {
    alertEl.innerHTML = (r.errors || []).map((x) => `<div>• ${x}</div>`).join('');
  }
});

const resetBtnEl = document.getElementById('drill-reset');
if (resetBtnEl) resetBtnEl.addEventListener('click', async () => {
  const r = await saveConnections([]);
  if (r.ok) {
    alertEl.innerHTML = '<div class="text-success small">ویرایش‌ها حذف شد — بازگشت به اسمبل خودکار…</div>';
    setTimeout(() => window.location.reload(), 700);
  } else {
    alertEl.innerHTML = (r.errors || []).map((x) => `<div>• ${x}</div>`).join('');
  }
});

/* ── دکمهٔ برچسب شناسه‌ها (پیش‌فرض خاموش) ──────────────────────────── */
const headBtns = host.closest('.card')?.querySelector('.card-header .ms-auto');
if (headBtns) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'btn btn-sm btn-outline-light';
  b.textContent = 'برچسب شناسه‌ها: خاموش';
  b.addEventListener('click', () => {
    labelsOn = !labelsOn;
    b.textContent = `برچسب شناسه‌ها: ${labelsOn ? 'روشن' : 'خاموش'}`;
    refreshScene();
  });
  headBtns.appendChild(b);
}

/* ── شروع ──────────────────────────────────────────────────────────── */
window.__drillScene = scene;   // برای اشکال‌زدایی در کنسول
if (payload.ok === false) {
  host.innerHTML = `<div class="p-4 small text-danger">${(payload.errors || []).map((x) => `<div>• ${x}</div>`).join('')}</div>`;
} else {
  refreshScene();
  frameCamera();
  resize();
  if (payload.override_errors?.length) {
    alertEl.innerHTML = payload.override_errors.map((x) => `<div>• ${x}</div>`).join('');
  }
}
