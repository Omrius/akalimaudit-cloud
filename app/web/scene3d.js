// Scènes 3D AkalimAudit (Three.js, rendu local, aucune dépendance réseau).
import * as THREE from "/static/vendor/three.module.min.js";

const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const light = () => document.documentElement.dataset.theme !== "dark";
const COL = { crit: 0xff6b7a, warn: 0xf5b841, ok: 0x5be49b, cyan: 0x3de0d0, violet: 0x9b8cff, blue: 0x4c8dff };

function base(el, { camPos = [9, 7.5, 11], fov = 38 } = {}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  el.prepend(renderer.domElement);
  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(light() ? 0xeef2f8 : 0x070d1f, 18, 42);
  const camera = new THREE.PerspectiveCamera(fov, 1, 0.1, 100);
  camera.position.set(...camPos);
  camera.lookAt(0, 1.2, 0);
  scene.add(new THREE.AmbientLight(light() ? 0xffffff : 0x8fa6ff, light() ? 1.1 : 0.55));
  const key = new THREE.DirectionalLight(0xffffff, 1.4); key.position.set(6, 12, 8); scene.add(key);
  const rim1 = new THREE.PointLight(COL.cyan, 40, 30); rim1.position.set(-8, 5, -4); scene.add(rim1);
  const rim2 = new THREE.PointLight(COL.violet, 30, 30); rim2.position.set(8, 4, -6); scene.add(rim2);
  const resize = () => {
    const w = el.clientWidth || 600, h = el.clientHeight || 400;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
  };
  const ro = new ResizeObserver(resize); ro.observe(el); resize();
  const mouse = { x: 0, y: 0, nx: -9, ny: -9 };
  el.addEventListener("pointermove", (e) => {
    const r = el.getBoundingClientRect();
    mouse.nx = ((e.clientX - r.left) / r.width) * 2 - 1; mouse.ny = -((e.clientY - r.top) / r.height) * 2 + 1;
    mouse.x = mouse.nx; mouse.y = mouse.ny; mouse.cx = e.clientX; mouse.cy = e.clientY;
  });
  el.addEventListener("pointerleave", () => { mouse.nx = mouse.ny = -9; });
  let alive = true;
  const dispose = () => { alive = false; ro.disconnect(); renderer.dispose(); renderer.domElement.remove(); };
  return { renderer, scene, camera, mouse, isAlive: () => alive && el.isConnected, dispose };
}

function floor(scene, size = 30) {
  const L = light();
  const g = new THREE.GridHelper(size, size, L ? 0xa9b8d8 : 0x2a4a8f, L ? 0xd3dbec : 0x16244a);
  g.material.transparent = true; g.material.opacity = 0.55; scene.add(g);
  const disc = new THREE.Mesh(new THREE.CircleGeometry(size / 2.2, 64), new THREE.MeshBasicMaterial({ color: L ? 0xffffff : 0x0b1840, transparent: true, opacity: L ? 0.55 : 0.6 }));
  disc.rotation.x = -Math.PI / 2; disc.position.y = -0.01; scene.add(disc);
  // particules
  const pts = new Float32Array(600 * 3);
  for (let i = 0; i < 600; i++) { pts[i * 3] = (Math.random() - 0.5) * size; pts[i * 3 + 1] = Math.random() * 9; pts[i * 3 + 2] = (Math.random() - 0.5) * size; }
  const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(pts, 3));
  const p = new THREE.Points(geo, new THREE.PointsMaterial({ color: L ? 0x5b7fc8 : 0x7fb4ff, size: 0.04, transparent: true, opacity: L ? 0.45 : 0.6 }));
  scene.add(p);
  return p;
}

function column(h, color, w = 0.9) {
  const grp = new THREE.Group();
  const mat = new THREE.MeshPhysicalMaterial({ color, emissive: color, emissiveIntensity: 0.22, metalness: 0.25, roughness: 0.25,
    transparent: true, opacity: 0.88, clearcoat: 1, clearcoatRoughness: 0.2 });
  const geo = new THREE.BoxGeometry(w, 1, w); geo.translate(0, 0.5, 0);
  const m = new THREE.Mesh(geo, mat); m.scale.y = 0.001; grp.add(m);
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.9 }));
  edges.scale.y = 0.001; grp.add(edges);
  const cap = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.98, w * 0.98), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.35 }));
  cap.rotation.x = -Math.PI / 2; grp.add(cap);
  const glow = new THREE.Mesh(new THREE.RingGeometry(w * 0.7, w * 1.15, 40), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.35, side: THREE.DoubleSide }));
  glow.rotation.x = -Math.PI / 2; glow.position.y = 0.01; grp.add(glow);
  grp.userData = { mesh: m, edges, cap, glow, target: Math.max(0.12, h), mat };
  return grp;
}

const ease = (t) => 1 - Math.pow(1 - t, 4);

/** Ville 3D du groupe : une colonne par société (hauteur = CA, couleur = statut). */
export function skyline(el, items, { onPick, onHover } = {}) {
  const S = base(el, { camPos: [11, 9.5, 14.5] });
  const dust = floor(S.scene);
  const world = new THREE.Group(); S.scene.add(world);
  const n = items.length, cols = Math.ceil(Math.sqrt(n * 1.6)), gap = 2.1;
  const max = Math.max(1, ...items.map((i) => i.value));
  const cols3d = items.map((it, k) => {
    const c = column(0.4 + 5.2 * Math.sqrt(it.value / max), COL[it.status] || COL.cyan);
    const r = Math.floor(k / cols), q = k % cols;
    c.position.set((q - (cols - 1) / 2) * gap, 0, (r - (Math.ceil(n / cols) - 1) / 2) * gap);
    c.userData.item = it; c.userData.delay = k * 70; world.add(c);
    const lab = document.createElement("div"); lab.className = "lbl3d"; lab.textContent = it.label; el.appendChild(lab); c.userData.lab = lab;
    return c;
  });
  [...cols3d].sort((a, b) => b.userData.item.value - a.userData.item.value).forEach((c, r) => (c.userData.rank = r));
  const ray = new THREE.Raycaster(); let hovered = null; const t0 = performance.now();
  el.addEventListener("click", () => { if (hovered && onPick) onPick(hovered.userData.item); });
  const v = new THREE.Vector3();
  const loop = (t) => {
    if (!S.isAlive()) { cols3d.forEach((c) => c.userData.lab.remove()); return; }
    const el_ = t - t0;
    cols3d.forEach((c) => {
      const u = c.userData, k = reduce ? 1 : ease(Math.min(1, Math.max(0, (el_ - u.delay) / 1400)));
      const hh = u.target * k * (c === hovered ? 1.06 : 1);
      u.mesh.scale.y += (hh - u.mesh.scale.y) * 0.25; u.edges.scale.y = u.mesh.scale.y; u.cap.position.y = u.mesh.scale.y + 0.002;
      u.glow.material.opacity = 0.25 + 0.15 * Math.sin(t / 700 + u.delay);
      u.mat.emissiveIntensity += ((c === hovered ? 0.7 : 0.22) - u.mat.emissiveIntensity) * 0.15;
      v.set(0, u.mesh.scale.y + 0.35, 0); c.localToWorld(v); v.project(S.camera);
      u.lab.style.left = ((v.x + 1) / 2) * el.clientWidth + "px"; u.lab.style.top = ((1 - v.y) / 2) * el.clientHeight + "px";
      u.lab.style.opacity = v.z < 1 && (c === hovered || (!hovered && u.rank < 6)) ? (c === hovered ? 1 : 0.8) : 0;
    });
    if (!reduce) { world.rotation.y = Math.sin(t / 9000) * 0.35 + S.mouse.x * 0.12; dust.rotation.y = t / 60000; }
    S.camera.position.y += ((9.5 + S.mouse.y * 1.2) - S.camera.position.y) * 0.04; S.camera.lookAt(0, 2.4, 0);
    ray.setFromCamera({ x: S.mouse.nx, y: S.mouse.ny }, S.camera);
    const hit = ray.intersectObjects(cols3d.map((c) => c.userData.mesh))[0];
    const h = hit ? cols3d.find((c) => c.userData.mesh === hit.object) : null;
    if (h !== hovered) { hovered = h; el.style.cursor = h ? "pointer" : "default"; onHover && onHover(h ? h.userData.item : null, S.mouse); }
    S.renderer.render(S.scene, S.camera);
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  return S;
}

/** Barres 3D mensuelles : séries côte à côte (ex. CA et charges). */
export function monthBars(el, months, series, { onHover } = {}) {
  const S = base(el, { camPos: [0, 6.2, 13], fov: 34 });
  floor(S.scene, 24);
  const world = new THREE.Group(); S.scene.add(world);
  const max = Math.max(1, ...months.flatMap((m) => series.map((s) => Math.abs(m[s.key] || 0))));
  const span = Math.min(16, months.length * 1.25), step = span / Math.max(1, months.length);
  const bars = [];
  months.forEach((m, i) => {
    series.forEach((s, j) => {
      const val = Math.abs(m[s.key] || 0);
      const c = column(0.05 + 4.6 * (val / max), COL[s.color], step * 0.32);
      c.position.set(-span / 2 + step * (i + 0.5) + (j - (series.length - 1) / 2) * step * 0.36, 0, j * 0.0);
      c.userData.delay = i * 60 + j * 30; c.userData.item = { mois: m.mois, serie: s.label, valeur: m[s.key] };
      world.add(c); bars.push(c);
    });
  });
  const ray = new THREE.Raycaster(); let hovered = null; const t0 = performance.now();
  const loop = (t) => {
    if (!S.isAlive()) return;
    bars.forEach((c) => {
      const u = c.userData, k = reduce ? 1 : ease(Math.min(1, Math.max(0, (t - t0 - u.delay) / 1200)));
      u.mesh.scale.y += (u.target * k - u.mesh.scale.y) * 0.25; u.edges.scale.y = u.mesh.scale.y; u.cap.position.y = u.mesh.scale.y + 0.002;
      u.mat.emissiveIntensity += ((c === hovered ? 0.8 : 0.2) - u.mat.emissiveIntensity) * 0.15;
    });
    if (!reduce) world.rotation.y = S.mouse.x * 0.25 + Math.sin(t / 7000) * 0.08;
    world.rotation.x = reduce ? 0 : -S.mouse.y * 0.05;
    ray.setFromCamera({ x: S.mouse.nx, y: S.mouse.ny }, S.camera);
    const hit = ray.intersectObjects(bars.map((c) => c.userData.mesh))[0];
    const h = hit ? bars.find((c) => c.userData.mesh === hit.object) : null;
    if (h !== hovered) { hovered = h; onHover && onHover(h ? h.userData.item : null, S.mouse); }
    S.renderer.render(S.scene, S.camera);
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  return S;
}

// Bruit simplex 3D (Ashima Arts, licence MIT)
const NOISE = `
vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}
vec4 permute(vec4 x){return mod289(((x*34.)+1.)*x);}vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){const vec2 C=vec2(1./6.,1./3.);const vec4 D=vec4(0.,.5,1.,2.);vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.-g;vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
i=mod289(i);vec4 p=permute(permute(permute(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
float n_=.142857142857;vec3 ns=n_*D.wyz-D.xzx;vec4 j=p-49.*floor(p*ns.z*ns.z);vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.*x_);
vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.-abs(x)-abs(y);vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
vec4 s0=floor(b0)*2.+1.;vec4 s1=floor(b1)*2.+1.;vec4 sh=-step(h,vec4(0.));vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;
return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}`;

function textSprite(txt, color, light) {
  const c = document.createElement("canvas"); c.width = 256; c.height = 96;
  const g = c.getContext("2d");
  g.font = "600 40px Sora, Inter, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
  const w = Math.min(240, g.measureText(txt).width + 44);
  g.fillStyle = light ? "rgba(255,255,255,.85)" : "rgba(10,20,48,.7)"; g.strokeStyle = color; g.lineWidth = 3;
  const x = (256 - w) / 2; g.beginPath(); g.roundRect(x, 18, w, 60, 30); g.fill(); g.stroke();
  g.fillStyle = color; g.fillText(txt, 128, 50);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, transparent: true, depthWrite: false }));
  sp.scale.set(1.15, 0.43, 1); return sp;
}

/** Écran de connexion : « globe comptable » — sphère de 14 000 particules animées par un bruit 3D,
 *  noyau cristallin, anneaux orbitaux où circulent des flux (transactions) et repères PCG en orbite. */
export function crystal(el) {
  const L = light();
  const S = base(el, { camPos: [0, 1.0, 15], fov: 38 });
  S.scene.fog = null;
  const world = new THREE.Group(); world.position.y = 1.5; S.scene.add(world);
  const blend = L ? THREE.NormalBlending : THREE.AdditiveBlending;

  // 1. sphère de particules (répartition de Fibonacci) déformée par le bruit
  const N = 14000, pos = new Float32Array(N * 3), rnd = new Float32Array(N);
  const ga = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < N; i++) {
    const y = 1 - (i / (N - 1)) * 2, rad = Math.sqrt(1 - y * y), th = ga * i;
    pos.set([Math.cos(th) * rad * 2.6, y * 2.6, Math.sin(th) * rad * 2.6], i * 3); rnd[i] = Math.random();
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3)); geo.setAttribute("aRnd", new THREE.BufferAttribute(rnd, 1));
  const uni = { uTime: { value: 0 }, uMouse: { value: new THREE.Vector3(0, 0, 3) }, uPulse: { value: 0 }, uPix: { value: Math.min(devicePixelRatio, 2) },
    uA: { value: new THREE.Color(L ? 0x0e9f98 : 0x3de0d0) }, uB: { value: new THREE.Color(L ? 0x2d6bdb : 0x4c8dff) }, uC: { value: new THREE.Color(L ? 0xc27f0a : 0xf5b841) },
    uAlpha: { value: L ? 0.85 : 0.9 } };
  const mat = new THREE.ShaderMaterial({
    uniforms: uni, transparent: true, depthWrite: false, blending: blend,
    vertexShader: NOISE + `
      uniform float uTime, uPulse, uPix; uniform vec3 uMouse; attribute float aRnd; varying float vN; varying float vR; varying float vF;
      void main(){
        vec3 p = position; vec3 n = normalize(p);
        float t = uTime * .18;
        float d = snoise(n * 1.4 + vec3(t, t * .7, -t)) * .38 + snoise(n * 4.0 - t * 1.3) * .08;
        float m = smoothstep(1.6, 0., distance(p, uMouse));
        p += n * (d + m * .55 + uPulse * .25 * sin(uTime * 3. + aRnd * 6.28));
        vN = d; vR = aRnd; vec4 mv = modelViewMatrix * vec4(p, 1.);
        vF = smoothstep(-2.6, 2.6, -(mv.z + 11.));
        gl_PointSize = (1.4 + aRnd * 2.2 + m * 3.) * uPix * (11. / -mv.z);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `
      uniform vec3 uA, uB, uC; uniform float uAlpha; varying float vN; varying float vR; varying float vF;
      void main(){
        float r = length(gl_PointCoord - .5); if (r > .5) discard;
        vec3 col = mix(uB, uA, smoothstep(-.3, .35, vN)); col = mix(col, uC, step(.985, vR));
        float a = smoothstep(.5, .0, r) * uAlpha * (.35 + .65 * vF);
        gl_FragColor = vec4(col, a);
      }`,
  });
  const cloud = new THREE.Points(geo, mat); world.add(cloud);

  // 2. noyau cristallin + maillage
  const core = new THREE.Mesh(new THREE.IcosahedronGeometry(1.15, 2), new THREE.MeshPhysicalMaterial({
    color: L ? 0xffffff : 0x0e2a5a, emissive: L ? 0x0e9f98 : 0x1a6fd0, emissiveIntensity: L ? 0.12 : 0.55, metalness: 0.1, roughness: 0.08,
    transmission: 0.85, thickness: 1.5, ior: 1.45, transparent: true, opacity: L ? 0.9 : 0.85, clearcoat: 1 }));
  world.add(core);
  const wire = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.18, 1)),
    new THREE.LineBasicMaterial({ color: L ? 0x2d6bdb : 0x3de0d0, transparent: true, opacity: 0.55 }));
  world.add(wire);
  const halo = new THREE.Mesh(new THREE.SphereGeometry(1.9, 48, 48), new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: blend, side: THREE.BackSide,
    uniforms: { uC: { value: new THREE.Color(L ? 0x8fd8ff : 0x3de0d0) } },
    vertexShader: `varying vec3 vN; varying vec3 vV; void main(){ vN = normalize(normalMatrix * normal); vec4 mv = modelViewMatrix * vec4(position,1.); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform vec3 uC; varying vec3 vN; varying vec3 vV; void main(){ float f = pow(1. - abs(dot(vN, vV)), 2.5); gl_FragColor = vec4(uC, f * .45); }` }));
  world.add(halo);

  // 3. anneaux orbitaux et flux de transactions
  const rings = [];
  [[3.4, 0.35, 0.2, L ? 0x2d6bdb : 0x4c8dff], [3.9, -0.5, 0.9, L ? 0x0e9f98 : 0x3de0d0], [4.4, 1.15, -0.4, L ? 0xc27f0a : 0xf5b841]].forEach(([R, rx, rz, col], k) => {
    const g = new THREE.Group(); g.rotation.set(rx, 0, rz);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(R, 0.006, 6, 220), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.45 }));
    g.add(ring);
    const M = 46, pp = new Float32Array(M * 3), ph = [];
    for (let i = 0; i < M; i++) ph.push({ a: Math.random() * Math.PI * 2, v: 0.15 + Math.random() * 0.35 });
    const pg = new THREE.BufferGeometry(); pg.setAttribute("position", new THREE.BufferAttribute(pp, 3));
    const pts = new THREE.Points(pg, new THREE.PointsMaterial({ color: col, size: 0.09, transparent: true, opacity: 0.95, blending: blend, depthWrite: false }));
    g.add(pts); world.add(g); rings.push({ g, pts, ph, R, dir: k % 2 ? -1 : 1 });
  });

  // 4. repères comptables en orbite
  const tags = ["TVA 20 %", "Loi 69-21", "PCG", "3455", "4455", "5141", "DH", "Échéance", "Lettrage", "CPC"].map((t, i) => {
    const sp = textSprite(t, i % 3 === 0 ? (L ? "#C27F0A" : "#F5B841") : L ? "#2D6BDB" : "#3DE0D0", L);
    sp.userData = { a: (i / 10) * Math.PI * 2, r: 3.6 + (i % 3) * 0.35, y: Math.sin(i * 1.7) * 1.4, s: 0.05 + (i % 4) * 0.012 };
    world.add(sp); return sp;
  });

  const ray = new THREE.Raycaster(), plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), -2.2), hit = new THREE.Vector3();
  let pulse = 0;
  el.addEventListener("pointerdown", () => (pulse = 1));
  const t0 = performance.now();
  const loop = (now) => {
    if (!S.isAlive()) return;
    const t = (now - t0) / 1000;
    uni.uTime.value = reduce ? 0 : t;
    pulse *= 0.95; uni.uPulse.value = pulse;
    if (S.mouse.nx > -5) {
      ray.setFromCamera({ x: S.mouse.nx, y: S.mouse.ny }, S.camera);
      if (ray.ray.intersectPlane(plane, hit)) { world.worldToLocal(hit); uni.uMouse.value.lerp(hit, 0.12); }
    } else uni.uMouse.value.lerp(new THREE.Vector3(0, 0, 9), 0.05);
    if (!reduce) {
      cloud.rotation.y = t * 0.06; core.rotation.set(t * 0.2, t * 0.27, 0); wire.rotation.copy(core.rotation);
      world.rotation.y += ((S.mouse.x > -5 ? S.mouse.x : 0) * 0.35 - world.rotation.y) * 0.03;
      world.rotation.x += ((S.mouse.y > -5 ? -S.mouse.y : 0) * 0.18 - world.rotation.x) * 0.03;
      rings.forEach((r) => {
        const a = r.pts.geometry.attributes.position;
        r.ph.forEach((p, i) => { p.a += p.v * 0.016 * r.dir; a.setXYZ(i, Math.cos(p.a) * r.R, Math.sin(p.a) * r.R, 0); });
        a.needsUpdate = true; r.g.rotation.z += 0.0008 * r.dir;
      });
      tags.forEach((sp) => { const u = sp.userData; u.a += u.s * 0.016; sp.position.set(Math.cos(u.a) * u.r, u.y + Math.sin(t + u.a) * 0.15, Math.sin(u.a) * u.r);
        sp.material.opacity = 0.25 + 0.75 * (0.5 - 0.5 * Math.sin(u.a)); });
    } else {
      rings.forEach((r) => { const a = r.pts.geometry.attributes.position; r.ph.forEach((p, i) => a.setXYZ(i, Math.cos(p.a) * r.R, Math.sin(p.a) * r.R, 0)); a.needsUpdate = true; });
      tags.forEach((sp) => { const u = sp.userData; sp.position.set(Math.cos(u.a) * u.r, u.y, Math.sin(u.a) * u.r); });
    }
    S.camera.lookAt(0, 0.4, 0);
    S.renderer.render(S.scene, S.camera); requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  return S;
}
