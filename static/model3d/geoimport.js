/* نمایشگر مؤلفه‌های تشخیص هندسی (§۱۲ مأموریت) — وایرفریم مش واقعی +
 * نشانگر سوراخ‌ها؛ هایلایت ردیف جدول = هایلایت مؤلفه.
 *
 * داده از #id-geo-import-payload می‌آید (visual_map.geometric). هیچ
 * ویرایشی این‌جا انجام نمی‌شود — فقط نمایش پیشنهاد تطبیق. */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const payloadEl = document.getElementById('id-geo-import-payload');
const host = document.getElementById('geo-import-canvas-host');
if (!payloadEl || !host) {
  // صفحهٔ محصولی بدون نگاشت هندسی — بی‌صدا رها
} else {
  const gv = JSON.parse(payloadEl.textContent);
  const u = (v) => v / 10;                     // mm → واحد صحنه
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf4f1ea);
  const camera = new THREE.PerspectiveCamera(45, 1, 1, 20000);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.appendChild(renderer.domElement);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  scene.add(new THREE.AmbientLight(0xffffff, 0.9));

  const group = new THREE.Group();
  scene.add(group);
  const STATUS_COLORS = {
    matched: 0x2f9e44, ambiguous: 0xe8b10e, unmatched: 0xd64545,
  };
  const dimMat = () => new THREE.LineBasicMaterial({
    color: 0xbdb7a8, transparent: true, opacity: 0.35 });

  const compMeshes = {};
  let allBox = new THREE.Box3();

  (gv.components || []).forEach((c) => {
    const mat = new THREE.LineBasicMaterial({
      color: STATUS_COLORS[c.match?.status] || 0x888888 });
    let obj = null;
    if (c.wire && c.wire.v && c.wire.e) {
      const pos = [];
      (c.wire.e || []).forEach(([a, b]) => {
        pos.push(...c.wire.v[a], ...c.wire.v[b]);
      });
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position',
        new THREE.Float32BufferAttribute(pos.map(u), 3));
      obj = new THREE.LineSegments(geo, mat);
    } else if (c.bbox) {
      const sz = [c.bbox.size[0], c.bbox.size[1], c.bbox.size[2]];
      const ps = [c.bbox.pos[0], c.bbox.pos[1], c.bbox.pos[2]];
      const geo = new THREE.BoxGeometry(u(sz[0]), u(sz[1]), u(sz[2]));
      obj = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({
        color: STATUS_COLORS[c.match?.status] || 0x888888,
        transparent: true, opacity: 0.25 }));
      obj.position.set(u(ps[0]), u(ps[1]), u(ps[2]));
    }
    if (obj) {
      group.add(obj);
      compMeshes[c.id] = obj;
      // نشانگر سوراخ‌ها: استوانهٔ کوچک روی مرکز هر سوراخ
      (c.holes || []).forEach((h) => {
        if (!h.center) return;
        const r = u(Math.max(h.diameter || 5, 2) / 2);
        const len = u(Math.max(h.depth || 10, 8));
        const cyl = new THREE.Mesh(
          new THREE.CylinderGeometry(r, r, len, 12),
          new THREE.MeshBasicMaterial({ color: 0x1d4ed8 }));
        const ax = new THREE.Vector3(...(h.axis || [0, 1, 0]));
        cyl.position.set(u(h.center[0]), u(h.center[1]), u(h.center[2]));
        cyl.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), ax);
        obj.add(cyl);
      });
      if (c.bbox) {
        allBox.expandByPoint(
          new THREE.Vector3(u(c.bbox.lo[0]), u(c.bbox.lo[1]), u(c.bbox.lo[2])));
        allBox.expandByPoint(
          new THREE.Vector3(u(c.bbox.hi[0]), u(c.bbox.hi[1]), u(c.bbox.hi[2])));
      }
    }
  });

  // دوربین روی کل مدل
  if (!allBox.isEmpty()) {
    const center = new THREE.Vector3();
    allBox.getCenter(center);
    const radius = Math.max(allBox.getSize(new THREE.Vector3()).length() / 2, 10);
    camera.position.set(center.x + radius * 0.9, center.y + radius * 0.7,
      center.z + radius * 1.1);
    camera.near = radius / 100;
    camera.far = radius * 40;
    camera.lookAt(center);
    controls.target.copy(center);
    controls.update();
  }

  // کلیک ردیف: هایلایت مؤلفه + نمایش جزئیات
  const rows = document.querySelectorAll('tr[data-geo-comp]');
  rows.forEach((row) => {
    row.style.cursor = 'pointer';
    row.addEventListener('click', () => {
      const id = row.dataset.geoComp;
      const detail = document.querySelector(
        `tr[data-geo-comp-detail="${id}"]`);
      if (detail) detail.hidden = !detail.hidden;
      Object.entries(compMeshes).forEach(([cid, mesh]) => {
        const isSel = cid === id;
        mesh.material.color.setHex(isSel ? 0x1d4ed8
          : (STATUS_COLORS[gv.components.find((c) => c.id === cid)
            ?.match?.status] || 0x888888));
        mesh.material.opacity = isSel ? 1.0 : 0.9;
      });
    });
  });

  const resize = () => {
    const w = host.clientWidth || 400, h = host.clientHeight || 340;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  window.addEventListener('resize', resize);
  resize();
  (function loop() {
    requestAnimationFrame(loop);
    controls.update();
    renderer.render(scene, camera);
  })();
}
