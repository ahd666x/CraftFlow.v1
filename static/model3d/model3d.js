/* model3d.js — نمای سه‌بعدی پارامتریک سلوی (الگوی unfnshed: ۲بعدی همیشه + ۳بعدی تنبل‌وار)
   داده از endpoint فرمول ساخت می‌آید؛ هندسه از پارامترها ساخته می‌شود، نه فایل مدل. */

const FA = '۰۱۲۳۴۵۶۷۸۹';
const toFa = (n) => String(n).replace(/\d/g, (d) => FA[+d]);
const cm = (mm) => Math.round(mm / 10);

const ROLE_FA = { shelf: 'طبقه', panel_v: 'پنل عمودی', back: 'پشت', post: 'پایه' };

/* ── چینش قطعات (mm) — مشترک ۲بعدی و ۳بعدی ─────────────────────────
   مختصات: X پهنای جلو، Y ارتفاع، Z عمق؛ مبنا پایین-وسط */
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

  const FILL = { shelf: '#d9b98c', panel_v: '#c9a36e', back: '#e4d4b8', post: '#b98d55' };
  for (const b of boxes) {
    // نمای روبه‌رو: فقط پنل‌های عمودی، طبقه‌ها و پایه‌ها دیده می‌شوند
    const x = b.x - b.dx / 2, y = b.y - b.dy / 2;
    if (b.role === 'back') continue;
    svg.appendChild(el('rect', {
      x, y, width: b.dx, height: b.dy,
      fill: FILL[b.role] || '#d9b98c', stroke: '#a98a5e', 'stroke-width': 1.5, rx: 4,
    }));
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
      x, y, fill: '#4a3f2c', 'font-size': Math.max(W, H) * 0.055,
      'text-anchor': anchor || 'middle', 'font-family': 'Vazirmatn, sans-serif',
      stroke: 'none',
    });
    t.textContent = s;
    g.appendChild(t);
  };
  txt(W / 2, yW - 14, `عرض ${toFa(cm(W))} cm`);
  txt(xH + 14, H / 2, `ارتفاع ${toFa(cm(H))} cm`, 'start');
  txt(M * 0.2, -M * 0.35, `عمق ${toFa(cm(D))} cm`, 'start');
  svg.appendChild(g);

  host.innerHTML = '';
  host.appendChild(svg);
}

function drawLegend(root, data) {
  const leg = root.querySelector('.m3d-legend');
  const counts = {};
  for (const p of data.parts || []) {
    if (p.role === 'hide' || !ROLE_FA[p.role]) continue;
    counts[p.role] = (counts[p.role] || 0) + p.qty;
  }
  const keys = Object.keys(counts);
  if (!keys.length) { leg.hidden = true; return; }
  leg.innerHTML = keys
    .map((k) => `<span><i></i>${ROLE_FA[k]} ×${toFa(counts[k])}</span>`)
    .join('');
  leg.hidden = false;
}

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
  const camera = new THREE.PerspectiveCamera(30, 1, 1, u(Math.max(W, H, D)) * 20);
  const dist = u(Math.max(W, H, D)) * 1.55;
  const CAM0 = { pos: new THREE.Vector3(dist * 0.9, u(H) * 0.72 + dist * 0.42, dist * 0.95), tgt: new THREE.Vector3(0, u(H) / 2, 0) };
  camera.position.copy(CAM0.pos);

  scene.add(new THREE.HemisphereLight(0xfff6e8, 0xb09a7a, 0.9));
  const sun = new THREE.DirectionalLight(0xffffff, 1.7);
  sun.position.set(u(D) * 2.2, u(H) * 2.6, u(D) * 2.4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  const sc = sun.shadow.camera;
  sc.left = -u(Math.max(W, D)) * 1.6; sc.right = u(Math.max(W, D)) * 1.6;
  sc.top = u(H) * 1.8; sc.bottom = -u(H) * 0.4;
  scene.add(sun);

  // بافت چوب؛ اگر لود نشد رنگ ساده
  const texLoader = new THREE.TextureLoader();
  const woodTex = texLoader.load('/static/model3d/wood.jpg', () => needsRender = true);
  woodTex.colorSpace = THREE.SRGBColorSpace;
  woodTex.wrapS = woodTex.wrapT = THREE.RepeatWrapping;
  let needsRender = true;

  const mats = {};
  const materialFor = (role) => {
    if (!mats[role]) {
      const t = woodTex.clone();
      t.needsUpdate = true;
      t.repeat.set(1.4, 1.4);
      t.offset.set(Math.random() * 0.6, Math.random() * 0.6);
      mats[role] = new THREE.MeshStandardMaterial({
        map: t, color: 0xffffff, roughness: 0.82, metalness: 0.0,
      });
    }
    return mats[role];
  };

  const group = new THREE.Group();
  group.position.set(-u(W) / 2, 0, -u(D) / 2); // مبنا گوشهٔ پایین در مختصات مرکزی
  for (const b of boxes) {
    const geo = new THREE.BoxGeometry(u(b.dx), u(b.dy), u(b.dz));
    const mesh = new THREE.Mesh(geo, materialFor(b.role));
    mesh.position.set(u(b.x), u(b.y), u(b.z));
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    group.add(mesh);
  }
  scene.add(group);

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(u(W) * 6, u(D) * 6),
    new THREE.ShadowMaterial({ opacity: 0.16 })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  // خطوط اندازه داخل صحنه (toggle با chip)
  const dims = new THREE.Group();
  const dimMat = new THREE.LineBasicMaterial({ color: 0x6b5d45 });
  const seg = (pts) => {
    const g = new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(...p)));
    dims.add(new THREE.Line(g, dimMat));
  };
  const off = u(Math.max(W, H, D)) * 0.09;
  seg([[0, -off, u(D)], [u(W), -off, u(D)]]);
  seg([[0, -off * 0.7, u(D)], [0, -off * 1.3, u(D)]]);
  seg([[u(W), -off * 0.7, u(D)], [u(W), -off * 1.3, u(D)]]);
  seg([[u(W) + off, 0, u(D)], [u(W) + off, u(H), u(D)]]);
  seg([[u(W) + off * 0.7, 0, u(D)], [u(W) + off * 1.3, 0, u(D)]]);
  seg([[u(W) + off * 0.7, u(H), u(D)], [u(W) + off * 1.3, u(H), u(D)]]);

  const label = (text, x, y, z, wWorld) => {
    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 128;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = 'rgba(255,255,255,0.94)';
    ctx.beginPath();
    ctx.roundRect(6, 24, 500, 80, 40);
    ctx.fill();
    ctx.fillStyle = '#4a3f2c';
    ctx.font = '600 52px Vazirmatn, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 256, 66);
    const t = new THREE.CanvasTexture(cv);
    t.colorSpace = THREE.SRGBColorSpace;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, depthTest: false }));
    const s = wWorld * 0.22;
    sp.scale.set(s, s * 0.25, 1);
    sp.position.set(x, y, z);
    dims.add(sp);
  };
  label(`عرض ${toFa(cm(W))} cm`, u(W) / 2, -off * 2.1, u(D), u(W));
  label(`ارتفاع ${toFa(cm(H))} cm`, u(W) + off * 2.6, u(H) / 2, u(D), u(W));
  label(`عمق ${toFa(cm(D))} cm`, 0, -off * 2.1, 0, u(W));
  group.add(dims); // مختصات محلی مثل بقیهٔ قطعات

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(CAM0.tgt);
  controls.enableZoom = false;
  controls.enablePan = false;
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.minPolarAngle = 0.3;
  controls.maxPolarAngle = 1.45;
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

  const chipDims = root.querySelector('[data-m3d="dims"]');
  if (chipDims) chipDims.addEventListener('click', () => {
    const on = chipDims.getAttribute('aria-pressed') !== 'true';
    chipDims.setAttribute('aria-pressed', String(on));
    dims.visible = on;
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
    controls.update();
    if (needsRender) { renderer.render(scene, camera); needsRender = false; }
  });

  const hint = root.querySelector('.m3d-hint');
  if (hint) hint.hidden = false;
  return { THREE };
}

/* ── راه‌اندازی همهٔ ریشه‌ها ─────────────────────────────────────── */
async function init(root) {
  let data;
  try {
    const res = await fetch(root.dataset.url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    if (!res.ok) return;
    data = await res.json();
  } catch { return; }
  if (!data || !data.ok || !(data.parts || []).length) {
    const stage = root.querySelector('.m3d-stage');
    if (stage) stage.innerHTML = '<div class="m3d-empty">فرمول ساخت ثبت نشده است.</div>';
    return;
  }
  const model = assemble(data);
  draw2D(root, data, model);
  drawLegend(root, data);

  const stage = root.querySelector('.m3d-stage');
  let started = false;
  const start = () => {
    if (started) return;
    started = true;
    try {
      const c = document.createElement('canvas');
      const ok = !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')));
      if (!ok) return;
    } catch { return; }
    start3D(root, data, model).then(() => {
      root.querySelector('.m3d-2d').setAttribute('hidden', '');
      root.querySelector('.m3d-3d').removeAttribute('hidden');
      const reset = root.querySelector('[data-m3d="reset"]');
      if (reset) reset.hidden = false;
    }).catch((e) => { console.warn('m3d: سه‌بعدی لود نشد — فالبک ۲بعدی', e); });
  };
  if (!('IntersectionObserver' in window)) return;
  const io = new IntersectionObserver((es) => {
    if (es[0].isIntersecting) { io.disconnect(); start(); }
  }, { rootMargin: '350px 0px' });
  io.observe(stage);
}

document.querySelectorAll('.m3d').forEach(init);
