/* model3d.js — نمای سه‌بعدی پارامتریک سلوی (الگوی unfnshed: ۲بعدی همیشه + ۳بعدی تنبل‌وار)
   سه مسیر: «فرمول ساخت» (r31 — چینش عمومی از روی نقش‌ها)، «رسپی» (r32 — مکان هر
   قطعه از سرور می‌آید و اسلایدرها با fetch زنده صحنه را بازمی‌سازند) و حالت
   استودیو اسمبل (r33 — همان مسیر رسپی ولی با POST و رسپیِ در حال ویرایش). */

const FA = '۰۱۲۳۴۵۶۷۸۹';
const toFa = (n) => String(n).replace(/\d/g, (d) => FA[+d]);
const cm = (mm) => Math.round(mm / 10);
const fmt = (n) => toFa(Math.round(n).toLocaleString('en-US')).replace(/,/g, '٬');

const getCookie = (name) => {
  const row = document.cookie ? document.cookie.split('; ').find((r) => r.startsWith(name + '=')) : null;
  return row ? decodeURIComponent(row.split('=').slice(1).join('=')) : '';
};

const ROLE_FA = {
  shelf: 'طبقه', panel_v: 'کنار', back: 'پشت', post: 'پایه',
  door: 'درب', top: 'سطح بالا', bottom: 'سطح پایین', stretcher: 'ریل پایین',
  drawer_front: 'درب کشو', drawer_box: 'کلاف کشو', drawer_bottom: 'کفهٔ کشو',
};
const KIND_FA = {
  side: 'کنار', stretcher: 'پاخور', backboard: 'تختهٔ پشتی', shelf: 'طبقه',
  box_top: 'سطح باکس', box_bottom: 'کف باکس', box_side: 'دیوارهٔ باکس', part: 'قطعه',
  drawer_front: 'درب کشو', drawer_box: 'کلاف کشو', drawer_bottom: 'کفهٔ کشو',
};

/* ── چینش قطعات حالت فرمول ساخت — نسخهٔ قدیمی حدسِ مرورگر؛ فقط برای payload
   بدون boxes (سرور قدیمی) نگه داشته شده. مختصات: X پهنای جلو، Y ارتفاع، Z عمق ── */
function assemble(data) {
  const B = data.bounds;
  const W = B.w, H = B.h, D = B.d;
  const rows = (data.parts || []).filter((p) => p.role !== 'hide' && p.qty > 0);
  const boxes = [];
  const sideRow = rows.find((p) => p.role === 'panel_v');
  const hasSides = !!sideRow;
  const sideT = hasSides ? sideRow.t : 16;
  const span = Math.max(W - (hasSides ? 2 * sideT : 0), 50);

  // طبقه‌ها: پخش یکنواخت از کف تا زیر لبهٔ بالا
  const shelfRows = rows.filter((p) => p.role === 'shelf');
  const nSh = shelfRows.reduce((s, p) => s + p.qty, 0);
  let idx = 0;
  for (const p of shelfRows) {
    for (let q = 0; q < p.qty; q++, idx++) {
      const y = nSh === 1 ? H / 2 : p.t / 2 + idx * (H - p.t) / (nSh - 1);
      boxes.push({
        x: (hasSides ? sideT : 0) + span / 2, y, z: D / 2,
        dx: span, dy: p.t, dz: D, role: 'shelf', name: p.name,
      });
    }
  }

  // پنل‌های عمودی: دو تا در چپ/راست، اضافه‌ها لبهٔ پشت
  for (const p of rows.filter((r) => r.role === 'panel_v')) {
    const hDim = Math.max(p.l, p.w), dDim = Math.min(p.l, p.w);
    const qty = Math.min(p.qty, 4);
    for (let q = 0; q < qty; q++) {
      if (q < 2) {
        boxes.push({
          x: q ? W - p.t / 2 : p.t / 2, y: H / 2, z: D / 2,
          dx: p.t, dy: hDim, dz: dDim, role: 'panel_v', name: p.name,
        });
      } else {
        boxes.push({
          x: W / 2 + (q === 2 ? -W * 0.18 : W * 0.18), y: H / 2, z: D - p.t / 2,
          dx: p.t, dy: hDim, dz: dDim, role: 'panel_v', name: p.name,
        });
      }
    }
  }

  // پشت: صفحهٔ عقب تمام‌قد
  for (const p of rows.filter((r) => r.role === 'back')) {
    const hDim = Math.max(p.l, p.w), wDim = Math.min(p.l, p.w);
    boxes.push({
      x: W / 2, y: H / 2, z: D - p.t / 2,
      dx: Math.min(wDim, W), dy: Math.min(hDim, H), dz: p.t,
      role: 'back', name: p.name,
    });
  }

  // پایه‌ها: تا چهار گوشه
  for (const p of rows.filter((r) => r.role === 'post')) {
    const xs = [p.l / 2, W - p.l / 2];
    const zs = [p.w / 2, D - p.w / 2];
    const n = Math.min(p.qty * 2, 4);
    for (let q = 0; q < n; q++) {
      boxes.push({
        x: xs[q % 2], y: H / 2, z: zs[Math.floor(q / 2)],
        dx: p.l, dy: H, dz: p.w, role: 'post', name: p.name,
      });
    }
  }

  return { W, H, D, boxes };
}

/* ── حالت رسپی: قطعات با مکان صریح از سرور می‌آیند ─────────────────── */
function modelFromRecipe(data) {
  const boxes = (data.parts || []).map((p) => ({
    x: p.pos[0], y: p.pos[1], z: p.pos[2],
    dx: p.size[0], dy: p.size[1], dz: p.size[2],
    rot: p.rot || [0, 0, 0],
    role: p.kind, name: p.name, mat: p.mat,
    // §۷ مأموریت — هندسهٔ سوراخ‌ها (محلی) + قاب تبدیل
    holes: p.holes, axes: p.axes, lwd: p.lwd,
    // مأموریت درب: پروفایل فرورفتگی + هویت پایدار نمونه (لولا/بازشدن)
    profile: p.profile, iid: p.iid, i: p.i,
  }));
  return { W: data.bounds.w, H: data.bounds.h, D: data.bounds.d, boxes };
}

/* ── حالت فرمول ساخت r50: مکان و اندازهٔ هر نمونه از سرور می‌آید؛ اسمبلِ
   مرورگر دیگر حدس نمی‌زند (رفع وادارِ روی‌هم، دربِ پشت و طبقه‌های اشتباه) ── */
function modelFromBoxes(data) {
  const boxes = (data.boxes || []).map((b) => ({
    x: b.pos[0], y: b.pos[1], z: b.pos[2],
    dx: b.size[0], dy: b.size[1], dz: b.size[2],
    rot: b.rot || [0, 0, 0], role: b.role, name: b.name, mat: b.mat,
    x2d: b.x2d,
  }));
  return { W: data.bounds.w, H: data.bounds.h, D: data.bounds.d, boxes };
}

/* مختصات رسپی y-به-بالا است؛ SVG به پایین — برای ترسیم ۲بعدی وارونه می‌شود */
function flipFor2D(model) {
  const boxes = model.boxes.map((b) => ({ ...b, y: model.H - b.y }));
  return { W: model.W, H: model.H, D: model.D, boxes };
}

/* ── ترسیم ۲بعدی SVG (نمای روبه‌رو + اندازه‌گذاری) ───────────────── */
function draw2D(root, data, model) {
  const host = root.querySelector('.m3d-2d');
  const { W, H, D, boxes } = model;
  const M = Math.max(W, H) * 0.16;
  const NS = 'http://www.w3.org/2000/svg';
  const el = (t, at) => {
    const e = document.createElementNS(NS, t);
    for (const k in at) e.setAttribute(k, at[k]);
    return e;
  };

  const svg = el('svg', {
    viewBox: `${-M} ${-M * 0.9} ${W + 2 * M} ${H + 1.8 * M}`,
    'aria-label': 'نمای روبه‌رو',
  });

  // پشت‌صفحه
  svg.appendChild(el('rect', { x: 0, y: 0, width: W, height: H, fill: '#efe8da', stroke: '#d8cfbc', 'stroke-dasharray': '14 10', rx: 6 }));

  const FILL = {
    shelf: '#d9b98c', panel_v: '#c9a36e', back: '#e4d4b8', post: '#b98d55',
    door: '#efe3cf', top: '#d9b98c', bottom: '#d9b98c', stretcher: '#b98d55',
    side: '#c9a36e', stretcher2: '#b98d55', backboard: '#e4d4b8',
    box_top: '#d9b98c', box_bottom: '#d9b98c', box_side: '#c9a36e',
    drawer_front: '#efe3cf', drawer_box: '#c9a36e', drawer_bottom: '#e4d4b8',
  };
  // دربِ بسته روی همهٔ قطعه‌ها رسم می‌شود (نیمه‌شفاف تا داخل پیدا باشد)
  const ordered = [
    ...boxes.filter((b) => b.role !== 'door'),
    ...boxes.filter((b) => b.role === 'door'),
  ];
  for (const b of ordered) {
    // نمای روبه‌رو؛ «پشت» پنهان می‌شود و کلاف فلزی (تزئینی ۳بعدی) رسم نمی‌شود
    if (b.role === 'back' || b.role === 'slide') continue;
    const x = (b.x2d != null ? b.x2d : b.x) - b.dx / 2, y = b.y - b.dy / 2;
    svg.appendChild(el('rect', {
      x, y, width: b.dx, height: b.dy,
      fill: FILL[b.role] || '#d9b98c',
      'fill-opacity': b.role === 'door' ? 0.55 : 1,
      stroke: '#a98a5e', 'stroke-width': 1.5, rx: 4,
    }));
    // درب فرم‌رفتگی (مأموریت درب): کادر فرورفتگی + ریل وسط در نمای ۲بعدی
    if (b.role === 'door' && b.profile && b.profile.frame) {
      const f = Math.min(b.profile.frame,
                         Math.min(b.dx, b.dy) / 2 - 1);
      if (f > 0) {
        svg.appendChild(el('rect', {
          x: x + f, y: y + f, width: b.dx - 2 * f, height: b.dy - 2 * f,
          fill: 'none', stroke: '#8a6f47', 'stroke-width': 1.2, rx: 2,
        }));
        if (b.profile.mid) svg.appendChild(el('line', {
          x1: x + b.dx / 2, y1: y + f, x2: x + b.dx / 2, y2: y + b.dy - f,
          stroke: '#8a6f47', 'stroke-width': 1.2,
        }));
      }
    }
  }

  // خطوط اندازه
  const g = el('g', { class: 'm3d-dims', stroke: '#6b5d45', 'stroke-width': 2 });
  const line = (x1, y1, x2, y2) => g.appendChild(el('line', { x1, y1, x2, y2 }));
  const tick = (x, y, up) => line(x, up ? y - 12 : y, x, up ? y + 12 : y + 12);

  const yW = H + M * 0.45;
  line(0, yW, W, yW); tick(0, yW); tick(W, yW);
  const xH = W + M * 0.45;
  line(xH, 0, xH, H); tick(xH, 0, false); tick(xH, H, true);

  const txt = (x, y, s, anchor) => {
    const t = el('text', {
      x, y, fill: '#2e2513', 'font-size': Math.max(W, H) * 0.058,
      'font-weight': 700,
      'text-anchor': anchor || 'middle', 'font-family': 'Vazirmatn, sans-serif',
      stroke: 'none',
    });
    t.textContent = s;
    g.appendChild(t);
  };
  txt(W / 2, yW - 14, `${toFa(cm(W))} cm`);
  txt(xH + 14, H / 2, `${toFa(cm(H))} cm`, 'start');
  txt(M * 0.2, -M * 0.35, `${toFa(cm(D))} cm`, 'start');
  svg.appendChild(g);

  host.innerHTML = '';
  host.appendChild(svg);
}

function drawLegend(root, data) {
  /* بازخورد کاربر: فهرست قطعات زیر نمای سه‌بعدی حذف شد — همیشه پنهان */
  const leg = root.querySelector('.m3d-legend');
  if (leg) leg.hidden = true;
}

function drawLegendRecipe(root, data) {
  /* بازخورد کاربر: فهرست قطعات زیر نمای سه‌بعدی حذف شد — همیشه پنهان */
  const leg = root.querySelector('.m3d-legend');
  if (leg) leg.hidden = true;
}

function updatePrice(root, data) {
  const elp = root.querySelector('.m3d-price');
  if (!elp) return;
  const bits = [];
  if (data.price != null) bits.push(`قیمت: ${fmt(data.price)} تومان`);
  if (data.area_m2 != null) bits.push(`متراژ: ${toFa(data.area_m2)} مترمربع`);
  elp.textContent = bits.join(' · ');
  elp.hidden = !bits.length;
}

/* ── هم‌گام‌سازی وضعیت chip اندازه‌ها بین ۲بعدی و ۳بعدی ─────────────── */
function syncDimsChip(root) {
  const chip = root.querySelector('[data-m3d="dims"]');
  const on = !chip || chip.getAttribute('aria-pressed') !== 'false';
  const g2 = root.querySelector('.m3d-2d .m3d-dims');
  if (g2) g2.style.display = on ? '' : 'none';
  if (root._m3d3d) root._m3d3d.setDims(on);
}

/* ── نمایش خطا (مأموریت §۱۴): هیچ خطای مهمی فقط در Console نمی‌ماند ── */
function errBox(root) {
  let el = root.querySelector('.m3d-error');
  if (!el) {
    el = document.createElement('div');
    el.className = 'm3d-error';
    root.appendChild(el);
  }
  return el;
}
function showM3dError(root, items) {
  const box = errBox(root);
  const list = (items || []).map((e) => {
    const msg = (e && (e.message || e.error?.message)) || String(e || '');
    const where = e && e.where ? `<b dir="ltr">${e.where}</b>: ` : '';
    const code = e && e.code ? ` <small dir="ltr">(${e.code})</small>` : '';
    return `<div>• ${where}${msg}${code}</div>`;
  }).join('');
  box.innerHTML = list || '<div>• خطای ناشناخته</div>';
  box.hidden = false;
}
function clearM3dError(root) {
  const box = root.querySelector('.m3d-error');
  if (box) { box.hidden = true; box.innerHTML = ''; }
}
/* خطای ساختاریافتهٔ API را به فهرست قابل‌نمایش تبدیل می‌کند؛
   body: {ok:false, error:{code,message}, errors:[…], warnings:[…]} */
async function apiErrorItems(res) {
  let body = null;
  try { body = await res.json(); } catch { /* بدنهٔ JSON نیست */ }
  if (body && body.error) {
    return [{ code: body.error.code, message: body.error.message }]
      .concat(body.errors || []).concat(body.warnings || []);
  }
  if (body && Array.isArray(body.errors) && body.errors.length) return body.errors;
  return [{ message: `پاسخ سرور نامعتبر است (HTTP ${res.status})` }];
}

/* رنگ نقش‌ها برای حالت بدون بافت (خطای بارگذاری Texture) */
const WOOD_FALLBACK = {
  shelf: 0xd9b98c, panel_v: 0xc9a36e, back: 0xe4d4b8, post: 0xb98d55,
  door: 0xefe3cf, top: 0xd9b98c, bottom: 0xd9b98c, stretcher: 0xb98d55,
  side: 0xc9a36e, stretcher2: 0xb98d55, backboard: 0xe4d4b8,
  box_top: 0xd9b98c, box_bottom: 0xd9b98c, box_side: 0xc9a36e,
  drawer_front: 0xefe3cf, drawer_box: 0xc9a36e, drawer_bottom: 0xe4d4b8,
  part: 0xd9b98c,
};

/* ── صحنهٔ سه‌بعدی (تنبل‌وار، فقط با WebGL) ─────────────────────── */
async function start3D(root, data, model) {
  const THREE = await import('three');
  const { OrbitControls } = await import('three/addons/controls/OrbitControls.js');
  const host = root.querySelector('.m3d-3d');
  const { W, H, D, boxes } = model;
  const u = (v) => v / 10; // mm ← واحد صحنه (cm)

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 1, 8000);
  const cam0 = (w, h, d) => {
    const dist = u(Math.max(w, h, d)) * 1.55;
    return {
      pos: new THREE.Vector3(dist * 0.9, u(h) * 0.72 + dist * 0.42, dist * 0.95),
      tgt: new THREE.Vector3(0, u(h) / 2, 0),
      dist,
    };
  };
  let CAM0 = cam0(W, H, D);
  camera.position.copy(CAM0.pos);

  scene.add(new THREE.HemisphereLight(0xfff6e8, 0xb09a7a, 0.9));
  const sun = new THREE.DirectionalLight(0xffffff, 1.7);
  sun.position.set(u(D) * 2.2, u(H) * 2.6, u(D) * 2.4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  scene.add(sun);

  // بافت چوب؛ اگر لود نشد رنگ ساده. بافت آپلودی هر متریال (data.tex) جایگزین می‌شود
  const texLoader = new THREE.TextureLoader();
  let needsRender = true;
  let woodFailed = false;          // بافت لود نشد → متریال سادهٔ رنگی
  let lastModel = null;            // برای بازسازی مش‌ها پس از آماده‌شدن/خطای بافت
  /* اصلاح §۱۵ (اثبات‌شده در E2E): clone یک بافتِ هنوز-بارگذاری‌نشده هیچ
     تصویری ندارد و برای همیشه بی‌بافت می‌ماند (هشدار مکرر «Texture marked
     for update but no image data» + باکس‌های سفید). الگوی درست: متریال‌ها
     تا آماده‌شدن بافت با رنگ نقش ساخته می‌شوند؛ به‌محض بارگذاری تصویر،
     کش متریال‌ها آزاد و صحنه با بافت واقعی بازسازی می‌شود. */
  let woodReady = false;
  const mats = {};
  const texCache = {};
  const texReady = new Set();      // کلیدهای بافتِ داده‌ای با تصویر آماده
  const onTexReady = () => {
    needsRender = true;
    for (const [k, m] of Object.entries(mats)) {
      if (m.map) m.map.dispose();  // آزادسازی بافت clone‌شدهٔ بی‌استفاده (§۱۵)
      m.dispose();
      delete mats[k];              // متریال موقت کنار می‌رود
    }
    if (lastModel) fillParts(lastModel);
  };
  const woodTex = texLoader.load('/static/model3d/wood.jpg',
    () => { woodReady = true; onTexReady(); },
    undefined,
    () => {                          // خطای بارگذاری Texture — بی‌صدا نمی‌ماند
      woodFailed = true;
      needsRender = true;
      if (lastModel) fillParts(lastModel);
    });
  woodTex.colorSpace = THREE.SRGBColorSpace;
  woodTex.wrapS = woodTex.wrapT = THREE.RepeatWrapping;
  const texOf = (mat) => {
    if (!mat || !data.tex) return null;
    const url = data.tex[mat];
    if (!url) return null;
    if (!texCache[mat]) {
      const t = texLoader.load(url, () => {
        texReady.add(mat);
        onTexReady();
      });
      t.colorSpace = THREE.SRGBColorSpace;
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      texCache[mat] = t;
    }
    return texReady.has(mat) ? texCache[mat] : null;
  };
  const materialFor = (role, mat) => {
    // بافتِ آمادهٔ متریال (data.tex) مقدم است؛ وگرنه بافت چوب اگر آماده است
    const tex = texOf(mat);
    const useTex = tex !== null || (woodReady && !woodFailed);
    const key = role + '|' + (mat || '') + (useTex ? '' : '|plain');
    if (!mats[key]) {
      if (!useTex) {
        // بافت هنوز آماده نیست — رنگ نقش (FILL ۲بعدی)؛ با آماده‌شدن بافت
        // صحنه با بافت واقعی بازسازی می‌شود
        mats[key] = new THREE.MeshStandardMaterial({
          color: WOOD_FALLBACK[role] || 0xd9b98c, roughness: 0.85, metalness: 0.0,
        });
        return mats[key];
      }
      const t = (tex || woodTex).clone();
      t.needsUpdate = true;
      t.repeat.set(1.4, 1.4);
      t.offset.set(Math.random() * 0.6, Math.random() * 0.6);
      mats[key] = new THREE.MeshStandardMaterial({
        map: t, color: 0xffffff, roughness: 0.82, metalness: 0.0,
      });
    }
    return mats[key];
  };

  // کلاف فلزی کشو: ریل نقره‌ای براق (بدون بافت چوب)
  const metalMat = new THREE.MeshStandardMaterial({
    color: 0xb9c0c7, roughness: 0.32, metalness: 0.85,
  });

  const group = new THREE.Group();      // مبنا گوشهٔ پایین در مختصات مرکزی
  const partsG = new THREE.Group();     // مش قطعه‌ها — با هر به‌روزرسانی عوض می‌شود
  const dimsG = new THREE.Group();      // خطوط اندازهٔ داخل صحنه
  group.add(partsG);
  group.add(dimsG);
  scene.add(group);

  let controls = null; // بعداً OrbitControls؛ applyModel ممکن است قبل از آن صدا شود

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.ShadowMaterial({ opacity: 0.16 })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  /* پنل با سوراخ عبوری روی صورت‌های بزرگ (۵/۶): ExtrudeGeometry با
     حفرهٔ واقعی — روزنهٔ باز است، نور رد می‌شود، نه پوشش استوانه‌ای.
     سوراخ کور و کانال لبه‌ای (ورود از لبه، امتداد در راستای قالب) با
     Extrude قابل بیان نیستند — در نمای مشتری پنل جعبه می‌ماند؛ ویرایشگر
     مهندسی همان‌ها را با نشانگر دقیق عمق/قطر نشان می‌دهد. */
  const panelWithHoles = (b) => {
    if (!Array.isArray(b.holes) || !b.axes || !b.lwd) return null;
    const [L, Wd, T] = b.lwd;
    if (!L || !Wd || !T) return null;
    const cut = b.holes.filter((h) => h && h.kind === 'drill' && h.through
      && (h.face === '5' || h.face === '6') && h.dia > 0
      && h.x >= 0 && h.x <= L && h.y >= 0 && h.y <= Wd);
    if (!cut.length) return null;
    const shape = new THREE.Shape();
    shape.moveTo(u(-L / 2), u(-Wd / 2));
    shape.lineTo(u(L / 2), u(-Wd / 2));
    shape.lineTo(u(L / 2), u(Wd / 2));
    shape.lineTo(u(-L / 2), u(Wd / 2));
    shape.closePath();
    for (const h of cut) {
      const p = new THREE.Path();
      p.absarc(u(h.x - L / 2), u(h.y - Wd / 2), u(Math.max(h.dia / 2, 1.5)),
               0, Math.PI * 2, true);
      shape.holes.push(p);
    }
    const geo = new THREE.ExtrudeGeometry(shape, {
      depth: u(T), bevelEnabled: false, curveSegments: 18,
    });
    geo.translate(0, 0, u(-T / 2));
    // UV بر مبنای مختصات شکل (cm صحنه) است — ~۲۵سانتی‌متر در هر تایل بافت
    const uv = geo.attributes.uv;
    for (let i = 0; i < uv.count; i++) {
      uv.setXY(i, uv.getX(i) / 25, uv.getY(i) / 25);
    }
    // تبدیل قالب محلی (x→u, y→v, z→n6) به جهان — ماتریس پایه، حتی اگر
    // چپ‌دست باشد (آینه‌شدنی) با اعمال مستقیم روی هندسه درست کار می‌کند
    const A = b.axes;
    const M = new THREE.Matrix4().makeBasis(
      new THREE.Vector3(...A.u), new THREE.Vector3(...A.v),
      new THREE.Vector3(...A.n6));
    geo.applyMatrix4(M);
    return geo;
  };

  /* ── درب (مأموریت درب فرم‌رفتگی): هندسهٔ قاب + پنل فرورفته و لولای
     تعاملی. درب بدون پروفایل هم لولا می‌گیرد (تختهٔ ساده) — کلیک روی
     هر درب آن را باز/بسته می‌کند؛ وضعیت به هویت نمونه (iid) سپرده
     می‌شود تا با حرکت اسلایدرها باز نِبندد. ── */
  const AXV = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const doorFrameOf = (b) => {
    const s = [b.dx, b.dy, b.dz];
    const thin = s.indexOf(Math.min(...s));
    if (s[thin] * 2 >= Math.max(...s)) return null;      // تخته نیست — درب نیست
    const others = [0, 1, 2].filter((k) => k !== thin);
    if (thin === 1) {              // درب خوابیده (کلاهک): لولا روی محور بلند
      const a1 = s[others[0]] >= s[others[1]] ? others[0] : others[1];
      const a2 = a1 === others[0] ? others[1] : others[0];
      return { thin, a1, a2, A: s[a1], B: s[a2], T: s[thin] };
    }
    return { thin, a1: thin === 0 ? 2 : 0, a2: 1,       // درب عمودی
             A: s[thin === 0 ? 2 : 0], B: s[1], T: s[thin] };
  };
  const doorHingeOf = (b, fr) => {
    const pos = [b.x, b.y, b.z];
    pos[fr.thin] += fr.T / 2;                       // روی صفحهٔ جلو (سمت بیننده)
    if (fr.a2 === 1) {                              // عمودی: لولا چپ/راست
      const left = (Number(b.i || 0) % 2) === 0;     // جفت‌درب‌ها قرینه باز می‌شوند
      pos[fr.a1] += ((left ? -1 : 1) * fr.A) / 2;
      return { pos, axis: 'y', dir: left ? -1 : 1 };
    }
    pos[fr.a2] -= fr.B / 2;                         // خوابیده: لولا لبهٔ پشتی
    return { pos, axis: fr.a1 === 0 ? 'x' : 'z', dir: fr.a1 === 0 ? -1 : 1 };
  };
  const doorShapeRect = (A, B, inset) => {
    const sh = new THREE.Shape();
    const w = u(A / 2 - inset), h = u(B / 2 - inset);
    sh.moveTo(-w, -h); sh.lineTo(w, -h); sh.lineTo(w, h); sh.lineTo(-w, h);
    sh.closePath();
    return sh;
  };
  const scaleUv = (geo) => {
    const uv = geo.attributes.uv;
    if (uv) for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) / 25, uv.getY(i) / 25);
  };
  /* سوراخ‌های صورت ۵/۶ درب → مختصات صفحهٔ درب (p1,p2) با قاب u/v قطعه */
  const doorHolePlane = (b, h) => {
    if (!b.axes || !b.lwd) return null;
    if (h.kind !== 'drill' || !h.through) return null;
    if (h.face !== '5' && h.face !== '6') return null;
    if (!(h.dia > 0)) return null;
    const fr = b._doorFr;
    const au = b.axes.u, av = b.axes.v;
    const ox = (h.x - b.lwd[0] / 2), oy = (h.y - b.lwd[1] / 2);
    const p1 = au[fr.a1] * ox + av[fr.a1] * oy;
    const p2 = au[fr.a2] * ox + av[fr.a2] * oy;
    return { p1, p2, r: Math.max(h.dia / 2, 1.5) };
  };
  const doorGeometry = (b) => {
    /* قاب بیرونی (با سوراخ‌های ناحیهٔ قاب) + پنل فرورفته (با سوراخ‌های
       داخل فرورفتگی) + ریل وسط اختیاری. بدون پروفایل = همان جعبه/پنل
       سوراخ‌دار ساده — فقط داخل لولا می‌رود. مختصات شکل در «سانتی‌متر
       صحنه» ساخته می‌شوند (u) و بعد با ماتریس قاب به جهان می‌روند. */
    const fr = b._doorFr;
    const A = fr.A, B = fr.B, T = fr.T;
    if (!b.profile || !b.profile.frame) return null;   // بدون فرورفتگی
    const f = Math.min(b.profile.frame, Math.min(A, B) / 2 - 2);
    const depth = Math.min(b.profile.depth || 0, T - 1);
    if (!(f > 0) || depth < 0) return null;
    const inFrameBand = (p1, p2) =>
      Math.abs(p1) > A / 2 - f - 0.6 || Math.abs(p2) > B / 2 - f - 0.6;
    const holes = (b.holes || [])
      .map((h) => doorHolePlane(b, h))
      .filter((x) => x && Math.abs(x.p1) <= A / 2 && Math.abs(x.p2) <= B / 2);
    const circlePath = (hp) => {
      const p = new THREE.Path();
      p.absarc(u(hp.p1), u(hp.p2), u(hp.r), 0, Math.PI * 2, true);
      return p;
    };
    const geos = [];
    const frameShape = doorShapeRect(A, B, 0);
    const inner = new THREE.Path();
    const iw = u(A / 2 - f), ih = u(B / 2 - f);
    inner.moveTo(-iw, -ih); inner.lineTo(iw, -ih); inner.lineTo(iw, ih);
    inner.lineTo(-iw, ih); inner.closePath();
    frameShape.holes.push(inner);
    for (const hp of holes.filter((hp2) => inFrameBand(hp2.p1, hp2.p2))) {
      frameShape.holes.push(circlePath(hp));
    }
    const frameGeo = new THREE.ExtrudeGeometry(frameShape, {
      depth: u(T), bevelEnabled: false, curveSegments: 18 });
    frameGeo.translate(0, 0, u(-T / 2));
    scaleUv(frameGeo);
    geos.push(frameGeo);
    if (T - depth > 0.5) {                           // پنل فرورفته
      const panelShape = doorShapeRect(A, B, f);
      for (const hp of holes.filter((hp2) => !inFrameBand(hp2.p1, hp2.p2))) {
        panelShape.holes.push(circlePath(hp));
      }
      const panelGeo = new THREE.ExtrudeGeometry(panelShape, {
        depth: u(T - depth), bevelEnabled: false, curveSegments: 18 });
      panelGeo.translate(0, 0, u(-T / 2));
      scaleUv(panelGeo);
      geos.push(panelGeo);
    }
    if (b.profile.mid > 0 && B - 2 * f > b.profile.mid) {   // ریل وسط
      const midGeo = new THREE.BoxGeometry(u(A - 2 * f), u(b.profile.mid), u(depth));
      const mc = new THREE.Vector3(0, 0, u(T / 2 - depth / 2));
      midGeo.translate(mc.x, mc.y, mc.z);
      geos.push(midGeo);
    }
    // چرخش از فضای شکل (x→a1، y→a2، z→thin) به جهان
    const M = new THREE.Matrix4().makeBasis(
      new THREE.Vector3(...AXV[fr.a1]), new THREE.Vector3(...AXV[fr.a2]),
      new THREE.Vector3(...AXV[fr.thin]));
    for (const g of geos) g.applyMatrix4(M);
    return geos;
  };
  const doors = [];
  const doorState = root._m3dDoorState || (root._m3dDoorState = {});

  const fillParts = (m) => {
    for (const obj of [...partsG.children]) {
      if (obj.traverse) obj.traverse((o) => {
        if (o.isMesh && o.geometry) o.geometry.dispose();
      });
      partsG.remove(obj);
    }
    doors.length = 0;
    let nRealHolePanels = 0;
    let nDoors = 0;
    for (const b of m.boxes) {
      // درب: لولای تعاملی — قاب فرورفته/جعبهٔ ساده، هر دو داخل پیوت
      const fr = b.role === 'door' ? doorFrameOf(b) : null;
      let host = partsG, pivot = null, hinge = null, idx = null;
      if (fr) {
        nDoors++;
        hinge = doorHingeOf(b, fr);
        b._doorFr = fr;
        pivot = new THREE.Group();
        pivot.position.set(u(hinge.pos[0]), u(hinge.pos[1]), u(hinge.pos[2]));
        idx = doors.length;
        const iid = b.iid || (b.part || b.name);
        const swing = 1.12;                     // ≈ ۶۴ درجه — بازِ طبیعی
        doors.push({ pivot, axis: hinge.axis, dir: hinge.dir, swing,
                     angle: 0, target: doorState[iid] ? swing : 0, iid });
        pivot.userData.doorIdx = idx;
        partsG.add(pivot);
        host = pivot;
      }
      const profGeos = fr ? doorGeometry(b) : null;
      if (profGeos) {
        for (const g of profGeos) {
          const mesh = new THREE.Mesh(g, materialFor(b.role, b.mat));
          mesh.userData.doorIdx = idx;
          mesh.position.set(u(b.x) - u(hinge.pos[0]), u(b.y) - u(hinge.pos[1]),
                            u(b.z) - u(hinge.pos[2]));
          mesh.castShadow = true;
          mesh.receiveShadow = true;
          host.add(mesh);
        }
      } else {
        const holeGeo = panelWithHoles(b);
        if (holeGeo) nRealHolePanels++;
        const geo = holeGeo || new THREE.BoxGeometry(u(b.dx), u(b.dy), u(b.dz));
        const mesh = new THREE.Mesh(geo, b.role === 'slide' ? metalMat : materialFor(b.role, b.mat));
        mesh.position.set(u(b.x) - (pivot ? u(hinge.pos[0]) : 0),
                         u(b.y) - (pivot ? u(hinge.pos[1]) : 0),
                         u(b.z) - (pivot ? u(hinge.pos[2]) : 0));
        if (pivot) mesh.userData.doorIdx = idx;
        if (!holeGeo && b.rot && (b.rot[0] || b.rot[1] || b.rot[2])) mesh.rotation.set(...b.rot);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        host.add(mesh);
      }
    }
    // قابلیت‌دیدگی QA (بدون منطق نمایشی): چند پنل حفرهٔ عبوریِ واقعی دارند
    root.dataset.m3dRealHoles = String(nRealHolePanels);
    root.dataset.m3dDoors = String(nDoors);
    const hintEl = root.querySelector('.m3d-hint');
    if (hintEl && nDoors) {
      hintEl.textContent = 'برای چرخش بکشید · روی درب کلیک کنید تا باز شود';
    }
  };

  const fillDims = (w, h, d) => {
    for (const o of [...dimsG.children]) {
      dimsG.remove(o);
      if (o.geometry) o.geometry.dispose();
      if (o.material) {
        if (o.material.map) o.material.map.dispose();
        o.material.dispose();
      }
    }
    const dimMat = new THREE.LineBasicMaterial({ color: 0x3a2f1d });
    const seg = (pts) => {
      const g = new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(...p)));
      dimsG.add(new THREE.Line(g, dimMat));
    };
    const off = u(Math.max(w, h, d)) * 0.11;
    seg([[0, -off, u(d)], [u(w), -off, u(d)]]);
    seg([[0, -off * 0.7, u(d)], [0, -off * 1.3, u(d)]]);
    seg([[u(w), -off * 0.7, u(d)], [u(w), -off * 1.3, u(d)]]);
    seg([[u(w) + off, 0, u(d)], [u(w) + off, u(h), u(d)]]);
    seg([[u(w) + off * 0.7, 0, u(d)], [u(w) + off * 1.3, 0, u(d)]]);
    seg([[u(w) + off * 0.7, u(h), u(d)], [u(w) + off * 1.3, u(h), u(d)]]);

    /* برچسب‌های اندازه: همیشه‌خوانا در هر بزرگ‌نمایی — اندازهٔ ثابت صفحه
       (sizeAttenuation=false) تا در کمد بلند هم کوچک و کم‌رنگ نشود.
       به درخواست کارگاه: فقط عدد و cm — بدون کلمهٔ فارسی و بدون
       پس‌زمینهٔ سفید (هالهٔ روشن دور عدد برای خوانایی). */
    const label = (text, x, y, z, wWorld) => {
      const cv = document.createElement('canvas');
      cv.width = 1024; cv.height = 224;
      const ctx = cv.getContext('2d');
      ctx.font = '800 96px Vazirmatn, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 16;
      ctx.strokeStyle = 'rgba(255,253,248,0.85)';
      ctx.strokeText(text, 512, 116);        // هالهٔ روشن، نه پس‌زمینه
      ctx.fillStyle = '#1d1503';
      ctx.fillText(text, 512, 116);
      const t = new THREE.CanvasTexture(cv);
      t.colorSpace = THREE.SRGBColorSpace;
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({
        map: t, depthTest: false, sizeAttenuation: false, transparent: true,
      }));
      sp.scale.set(0.26, 0.057, 1);   // ≈۱۰٪ ارتفاع صفحه در هر زوم
      sp.position.set(x, y, z);
      dimsG.add(sp);
    };
    label(`${toFa(cm(w))} cm`, u(w) / 2, -off * 2.1, u(d), u(w));
    label(`${toFa(cm(h))} cm`, u(w) + off * 3.0, u(h) / 2, u(d), u(w));
    label(`${toFa(cm(d))} cm`, 0, -off * 2.1, 0, u(w));

    const chip = root.querySelector('[data-m3d="dims"]');
    dimsG.visible = !chip || chip.getAttribute('aria-pressed') !== 'false';
  };

  const applyModel = (m) => {
    const w = m.W, h = m.H, d = m.D;
    group.position.set(-u(w) / 2, 0, -u(d) / 2);
    fillParts(m);
    fillDims(w, h, d);
    ground.scale.set(u(w) * 6, u(d) * 6, 1);
    const sc = sun.shadow.camera;
    sc.left = -u(Math.max(w, d)) * 1.6; sc.right = u(Math.max(w, d)) * 1.6;
    sc.top = u(h) * 1.8; sc.bottom = -u(h) * 0.4;
    sc.updateProjectionMatrix();
    sun.position.set(u(d) * 2.2, u(h) * 2.6, u(d) * 2.4);
    CAM0 = cam0(w, h, d);
    if (controls) {
      controls.target.y = u(h) / 2;
      controls.minDistance = CAM0.dist * 0.35;
      controls.maxDistance = CAM0.dist * 3.2;
    }
    lastModel = m;               // برای بازسازی پس از خطای بافت
    needsRender = true;
  };
  applyModel(model);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(CAM0.tgt);
  controls.enableZoom = true;
  controls.minDistance = CAM0.dist * 0.35;
  controls.maxDistance = CAM0.dist * 3.2;
  controls.enablePan = false;
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.minPolarAngle = 0.3;
  controls.maxPolarAngle = 1.45;
  /* باگ r31/r32: رندر روی‌موردی بود ولی حرکت دوربین «needsRender» را روشن نمی‌کرد؛
     نتیجه: اولین فریم می‌ماند و درگِ orbit هیچ اثری روی تصویر نداشت.
     رویداد change هر جابه‌جایی دوربین را به حلقهٔ رندر وصل می‌کند. */
  controls.addEventListener('change', () => { needsRender = true; });
  let interacted = false;
  controls.addEventListener('start', () => {
    if (interacted) return;
    interacted = true;
    const hint = root.querySelector('.m3d-hint');
    const reset = root.querySelector('[data-m3d="reset"]');
    if (hint) hint.style.opacity = '0';
    if (reset) reset.hidden = false;
  });

  // ریست با انیمیشن نرم
  let tween = null;
  const resetCam = () => {
    tween = { t0: performance.now(), fromP: camera.position.clone(), fromT: controls.target.clone() };
  };

  /* ── تعامل درب (مأموریت درب): کلیک = باز/بسته؛ هاور = اشاره‌گر ──
     کلیک از درگ orbit جدا می‌شود (جابه‌جایی > ۶px = درگ). */
  const raycaster = new THREE.Raycaster();
  const ndcOf = (e) => {
    const r = renderer.domElement.getBoundingClientRect();
    return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
                             -((e.clientY - r.top) / r.height) * 2 + 1);
  };
  const doorIdxAt = (e) => {
    raycaster.setFromCamera(ndcOf(e), camera);
    const hits = raycaster.intersectObjects(partsG.children, true);
    for (const h of hits) {
      let o = h.object;
      while (o) {
        if (o.userData && o.userData.doorIdx !== undefined) return o.userData.doorIdx;
        o = o.parent;
      }
    }
    return null;
  };
  const toggleDoor = (idx) => {
    const d = doors[idx];
    if (!d) return;
    doorState[d.iid] = !doorState[d.iid];
    d.target = doorState[d.iid] ? d.swing : 0;
    needsRender = true;
  };
  let downAt = null;
  renderer.domElement.addEventListener('pointerdown', (e) => {
    downAt = [e.clientX, e.clientY];
  });
  renderer.domElement.addEventListener('pointerup', (e) => {
    if (!downAt) return;
    const moved = Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]);
    downAt = null;
    if (moved > 6) return;              // درگِ دوربین بود، نه کلیک
    const idx = doorIdxAt(e);
    if (idx !== null) toggleDoor(idx);
  });
  renderer.domElement.addEventListener('pointermove', (e) => {
    if (!doors.length) return;
    const idx = doorIdxAt(e);
    renderer.domElement.style.cursor = idx !== null ? 'pointer' : '';
  });
  /* قلاب راستی‌آزمایی E2E/اشکال‌زدایی (همان الگوی __geoEditor): پرتاب
     پرتو از مختصات صفحه و وضعیت درب‌ها — بدون هیچ منطق نمایشی */
  root._m3dDoorRayAt = (x, y) => doorIdxAt({ clientX: x, clientY: y });
  root._m3dDoorsInfo = () => doors.map((d) => ({
    iid: d.iid, angle: d.angle, target: d.target, axis: d.axis, dir: d.dir,
    meshes: d.pivot.children.length, visible: d.pivot.visible,
    pos: d.pivot.position.toArray().map((v) => Math.round(v * 10)),
    box: (() => {
      const b = new THREE.Box3().setFromObject(d.pivot);
      return [b.min.x, b.min.y, b.min.z, b.max.x, b.max.y, b.max.z]
        .map((v) => Math.round(v * 10));
    })(),
  }));

  const sizeIt = () => {
    const r = host.getBoundingClientRect();
    if (!r.width || !r.height) return;
    renderer.setSize(r.width, r.height, false);
    camera.aspect = r.width / r.height;
    camera.updateProjectionMatrix();
    needsRender = true;
  };
  sizeIt();
  new ResizeObserver(sizeIt).observe(host);
  /* اگر صحنه در تب/محیط مخفی ساخته شده باشد، پس از آشکار شدن دوباره
     اندازه‌گیری و رندر انجام می‌شود (مأموریت §۱۵) */
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { sizeIt(); needsRender = true; }
  });

  const chipDims = root.querySelector('[data-m3d="dims"]');
  if (chipDims) chipDims.addEventListener('click', () => {
    const on = chipDims.getAttribute('aria-pressed') !== 'true';
    chipDims.setAttribute('aria-pressed', String(on));
    dimsG.visible = on;
    const g2 = root.querySelector('.m3d-2d .m3d-dims');
    if (g2) g2.style.display = on ? '' : 'none';
    needsRender = true;
  });
  const chipReset = root.querySelector('[data-m3d="reset"]');
  if (chipReset) chipReset.addEventListener('click', resetCam);

  renderer.setAnimationLoop(() => {
    if (tween) {
      const k = Math.min((performance.now() - tween.t0) / 500, 1);
      const e = 1 - Math.pow(1 - k, 3);
      camera.position.lerpVectors(tween.fromP, CAM0.pos, e);
      controls.target.lerpVectors(tween.fromT, CAM0.tgt, e);
      if (k >= 1) tween = null;
      needsRender = true;
    }
    // انیمیشن درب‌ها — باز/بسته با میرایی نرم تا نقطهٔ هدف
    for (const d of doors) {
      const gap = d.target - d.angle;
      if (Math.abs(gap) > 0.0015) {
        d.angle += gap * 0.11;
        d.pivot.rotation[d.axis] = d.angle * d.dir;
        needsRender = true;
      }
    }
    controls.update();
    if (needsRender) { renderer.render(scene, camera); needsRender = false; }
  });

  const hint = root.querySelector('.m3d-hint');
  if (hint) hint.hidden = false;
  return { update: applyModel, setDims: (on) => { dimsG.visible = on; needsRender = true; } };
}

/* ── حالت رسپی: کنترل‌ها + به‌روزرسانی زنده ─────────────────────────── */
function fmtVal(d, v) {
  if (d.unit === 'cm') return `${toFa(Math.round(v / 10))} cm`;
  if (d.unit === 'mm') return `${toFa(Math.round(v))} mm`;
  return toFa(v);
}

function buildControls(root, data) {
  const host = root.querySelector('.m3d-controls');
  if (!host) return;
  host.hidden = false;
  host.innerHTML = '';
  root._m3dVals = Object.assign({}, data.params);
  emitParams(root, data);
  for (const d of data.param_defs || []) {
    const row = document.createElement('div');
    row.className = 'm3d-ctl';
    const name = document.createElement('span');
    name.className = 'm3d-ctl-name';
    name.textContent = d.label;
    row.appendChild(name);

    if (d.min === 0 && d.max === 1 && d.step === 1) {
      // پارامتر دوحالته — دو دکمه
      row.classList.add('m3d-ctl-bool');
      const seg = document.createElement('div');
      seg.className = 'm3d-ctl-seg';
      const lbl = (d.label || '').trim();
      const opts = lbl ? ['بدون ' + lbl, 'با ' + lbl] : ['خاموش', 'روشن'];
      opts.forEach((txt, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'm3d-ctl-opt' + (Number(root._m3dVals[d.key]) === i ? ' on' : '');
        b.textContent = txt;
        b.addEventListener('click', () => {
          root._m3dVals[d.key] = i;
          seg.querySelectorAll('.m3d-ctl-opt').forEach((x) => x.classList.remove('on'));
          b.classList.add('on');
          scheduleRefresh(root);
        });
        seg.appendChild(b);
      });
      row.appendChild(seg);
    } else {
      const val = document.createElement('span');
      val.className = 'm3d-ctl-val';
      val.textContent = fmtVal(d, root._m3dVals[d.key]);
      const input = document.createElement('input');
      input.type = 'range';
      input.min = d.min; input.max = d.max; input.step = d.step;
      input.value = root._m3dVals[d.key];
      input.setAttribute('aria-label', d.label);
      input.addEventListener('input', () => {
        root._m3dVals[d.key] = Number(input.value);
        val.textContent = fmtVal(d, input.value);
        scheduleRefresh(root);
      });
      row.appendChild(input);
      row.appendChild(val);
    }
    host.appendChild(row);
  }
}

function syncControls(root, data) {
  root._m3dVals = Object.assign({}, data.params);
  const host = root.querySelector('.m3d-controls');
  if (host) {
    const defs = data.param_defs || [];
    const rows = host.querySelectorAll('.m3d-ctl');
    defs.forEach((d, i) => {
      const row = rows[i];
      if (!row) return;
      if (row.classList.contains('m3d-ctl-bool')) {
        row.querySelectorAll('.m3d-ctl-opt').forEach((b, j) => {
          b.classList.toggle('on', Number(data.params[d.key]) === j);
        });
      } else {
        const input = row.querySelector('input[type="range"]');
        const val = row.querySelector('.m3d-ctl-val');
        if (input) input.value = data.params[d.key];
        if (val) val.textContent = fmtVal(d, data.params[d.key]);
      }
    });
  }
  emitParams(root, data);
}

/* P0 — پیکربندی هندسی به فرم سفارش: پس از هر بازسازی/حل، مقادیر فعلی
   پارامترها + تعریف‌هایشان (با نگاشت body) روی document رویداد می‌شود.
   صفحهٔ محصول این رویداد را به فیلد bp_params و فیلدهای ابعاد فرم وصل
   می‌کند؛ خود ویجت به فرم وابسته نیست (استودیو و مستندات هم بی‌ضرر). */
function emitParams(root, data) {
  if (!data || !Array.isArray(data.param_defs) || !data.param_defs.length) return;
  document.dispatchEvent(new CustomEvent('m3d:params', {
    detail: { params: Object.assign({}, root._m3dVals), defs: data.param_defs },
  }));
}

let _m3dAbort = null;
async function refresh(root) {
  /* حالت فروشگاه: GET با پارامترهای query. حالت استودیو: POST با رسپیِ در حال
     ویرایش + مقادیر اسلایدرها تا پیش‌نمایش دقیقاً با همان موتور سرور حساب شود.
     خطاها هرگز بی‌صدا نمی‌مانند (مأموریت §۱۴): در استودیو به پنل خطا، در
     فروشگاه به جعبهٔ خطای ویجت می‌روند. */
  const postUrl = root.dataset.postUrl;
  const qs = new URLSearchParams(root._m3dVals || {}).toString();
  try {
    if (_m3dAbort) _m3dAbort.abort();
    _m3dAbort = new AbortController();
    const opts = { signal: _m3dAbort.signal, headers: { 'X-Requested-With': 'XMLHttpRequest' } };
    if (postUrl) {
      const body = { params: root._m3dVals || {} };
      if (typeof root._m3dRecipe === 'function') body.recipe = root._m3dRecipe();
      opts.method = 'POST';
      opts.headers['Content-Type'] = 'application/json';
      opts.headers['X-CSRFToken'] = getCookie('csrftoken');
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(postUrl || `${root.dataset.url}?${qs}`, opts);
    if (!res.ok) {
      const items = await apiErrorItems(res);
      if (typeof root._m3dOnErrors === 'function') root._m3dOnErrors(items);
      else showM3dError(root, items);
      return;
    }
    const data = await res.json();
    if (!data.ok) {
      const items = data.error
        ? [{ code: data.error.code, message: data.error.message }, ...(data.errors || [])]
        : (data.errors || []);
      if (typeof root._m3dOnErrors === 'function') root._m3dOnErrors(items);
      else showM3dError(root, items);
      return;
    }
    if (data.mode !== 'recipe') {
      showM3dError(root, [{ message: 'پاسخ سرور قابل رندر نیست (حالت ناشناخته)' }]);
      return;
    }
    root._m3dLoaded = true;
    root._m3dData = data;
    const empty = root.querySelector('.m3d-stage .m3d-empty');
    if (empty) empty.remove();
    if (typeof root._m3dOnErrors === 'function') root._m3dOnErrors(data.errors || []);
    else clearM3dError(root);
    const model = modelFromRecipe(data);
    draw2D(root, data, flipFor2D(model));
    drawLegendRecipe(root, data);
    updatePrice(root, data);
    syncControls(root, data);
    syncDimsChip(root);
    if (root._m3d3d) root._m3d3d.update(model);
  } catch (e) {
    if (e && e.name === 'AbortError') return;   // لغو درخواست قبلی — طبیعی
    const msg = [{ message: 'خطای شبکه — ارتباط با سرور برقرار نشد.' }];
    if (typeof root._m3dOnErrors === 'function') root._m3dOnErrors(msg);
    else showM3dError(root, msg);
  }
}

function scheduleRefresh(root) {
  clearTimeout(root._m3dT);
  root._m3dT = setTimeout(() => refresh(root), 120);
}

async function initRecipe(root, data) {
  const model = modelFromRecipe(data);
  draw2D(root, data, flipFor2D(model));
  drawLegendRecipe(root, data);
  updatePrice(root, data);
  buildControls(root, data);

  const stage = root.querySelector('.m3d-stage');
  const start = () => {
    try {
      const c = document.createElement('canvas');
      const ok = !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')));
      if (!ok) {
        showM3dError(root, [{
          message: 'نمای سه‌بعدی در این مرورگر فعال نیست (WebGL ندارد) — نمای دوبعدی نمایش می‌شود.',
        }]);
        return;
      }
    } catch {
      showM3dError(root, [{ message: 'بررسی WebGL ممکن نشد — نمای دوبعدی نمایش می‌شود.' }]);
      return;
    }
    start3D(root, data, model).then((h) => {
      root._m3d3d = h;
      root.querySelector('.m3d-2d').setAttribute('hidden', '');
      root.querySelector('.m3d-3d').removeAttribute('hidden');
      const reset = root.querySelector('[data-m3d="reset"]');
      if (reset) reset.hidden = false;
    }).catch((e) => {
      console.warn('m3d: سه‌بعدی لود نشد — فالبک ۲بعدی', e);
      showM3dError(root, [{
        message: 'بارگذاری نمای سه‌بعدی ناموفق بود — نمای دوبعدی نمایش می‌شود.',
      }]);
    });
  };
  /* مرورگر بدون IntersectionObserver: رندر تنبل‌وار ممکن نیست — بلافاصله
     شروع می‌شود (مأموریت §۱۴: مسیر جایگزین برای شروع رندر). */
  if (!('IntersectionObserver' in window)) { start(); return; }
  const io = new IntersectionObserver((es) => {
    if (es[0].isIntersecting) { io.disconnect(); start(); }
  }, { rootMargin: '350px 0px' });
  io.observe(stage);
}

/* ── راه‌اندازی همهٔ ریشه‌ها ─────────────────────────────────────── */
async function init(root) {
  /* استودیو: بار اول هم با POST تا رسپیِ در حال ویرایش (نه ذخیره‌شده) رندر شود */
  if (root.dataset.postUrl) {
    await refresh(root);
    const data = root._m3dData;
    if (data && (data.parts || []).length) {
      initRecipe(root, data);
    } else {
      const stage = root.querySelector('.m3d-stage');
      if (stage && !stage.querySelector('.m3d-empty')) {
        stage.insertAdjacentHTML('beforeend',
          '<div class="m3d-empty">پیش‌نمایش هنوز آماده نیست — عبارت‌ها را کامل کنید</div>');
      }
    }
    return;
  }
  let data;
  try {
    const res = await fetch(root.dataset.url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    if (!res.ok) {
      /* پاسخ خطای ساختاریافتهٔ API (§۴) — به‌جای بی‌صدا برگشتن، دیده می‌شود */
      const items = await apiErrorItems(res);
      const stage = root.querySelector('.m3d-stage');
      if (stage) stage.innerHTML =
        '<div class="m3d-empty">نمای سه‌بعدی در دسترس نیست.</div>';
      showM3dError(root, items);
      return;
    }
    data = await res.json();
  } catch {
    const stage = root.querySelector('.m3d-stage');
    if (stage) stage.innerHTML =
      '<div class="m3d-empty">نمای سه‌بعدی در دسترس نیست.</div>';
    showM3dError(root, [{ message: 'خطای شبکه — دادهٔ نمای سه‌بعدی دریافت نشد.' }]);
    return;
  }
  if (!data || !data.ok || !(data.parts || []).length) {
    const stage = root.querySelector('.m3d-stage');
    if (stage) stage.innerHTML = '<div class="m3d-empty">فرمول ساخت ثبت نشده است.</div>';
    if (data && !data.ok) showM3dError(root,
      data.error ? [data.error] : (data.errors || []));
    return;
  }
  if (data.mode === 'recipe') { initRecipe(root, data); return; }
  /* حالت فرمول ساخت: مکان‌ها از سرور (boxes)؛ نبودش = سرور قدیمی، حدس مرورگر */
  const model = (data.boxes && data.boxes.length) ? modelFromBoxes(data) : assemble(data);
  draw2D(root, data, flipFor2D(model));
  drawLegend(root, data);

  const stage = root.querySelector('.m3d-stage');
  let started = false;
  const start = () => {
    if (started) return;
    started = true;
    try {
      const c = document.createElement('canvas');
      const ok = !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')));
      if (!ok) {
        showM3dError(root, [{
          message: 'نمای سه‌بعدی در این مرورگر فعال نیست (WebGL ندارد) — نمای دوبعدی نمایش می‌شود.',
        }]);
        return;
      }
    } catch {
      showM3dError(root, [{ message: 'بررسی WebGL ممکن نشد — نمای دوبعدی نمایش می‌شود.' }]);
      return;
    }
    start3D(root, data, model).then((h) => {
      root._m3d3d = h;
      root.querySelector('.m3d-2d').setAttribute('hidden', '');
      root.querySelector('.m3d-3d').removeAttribute('hidden');
      const reset = root.querySelector('[data-m3d="reset"]');
      if (reset) reset.hidden = false;
    }).catch((e) => {
      console.warn('m3d: سه‌بعدی لود نشد — فالبک ۲بعدی', e);
      showM3dError(root, [{
        message: 'بارگذاری نمای سه‌بعدی ناموفق بود — نمای دوبعدی نمایش می‌شود.',
      }]);
    });
  };
  /* بدون IntersectionObserver: شروع فوری (مسیر جایگزین §۱۴) */
  if (!('IntersectionObserver' in window)) { start(); return; }
  const io = new IntersectionObserver((es) => {
    if (es[0].isIntersecting) { io.disconnect(); start(); }
  }, { rootMargin: '350px 0px' });
  io.observe(stage);
}

document.querySelectorAll('.m3d').forEach(init);

/* برای صفحاتی که رندر را از بیرون (مثل استودیو اسمبل) تازه می‌خواهند */
window.m3dScheduleRefresh = (root) => scheduleRefresh(root);
