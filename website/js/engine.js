// CLIX reel engine: one plain three.js class behind the page.
// Every part is procedural geometry in real millimetres (1 unit = 1 mm):
// a 300 mm metal film reel, a 35 mm film strip and three vertical clips.
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const RED = new THREE.Color('#ff2e63');
const BLUE = new THREE.Color('#2e8bff');
const clamp01 = (v) => Math.min(1, Math.max(0, v));
const ease = (t) => t * t * (3 - 2 * t);

// ---------- Reel measurements (mm) ----------
const REEL = { radius: 150, flange: 2.4, gap: 36, hub: 26, pack: 118 };
const FRAME_MM = 42;          // film frame pitch along the strip (stylised; real 35 mm is 19 mm)
const STRIP_W = 48;   // stylised wider than real 35 mm so the frames read on screen

export const PARAM_KEYS = ['tx', 'ty', 'tz', 'frame', 'el', 'az', 'off', 'explode', 'clips',
  'color', 'scan', 'sel', 'cut', 'film', 'dim'];

export class ReelEngine {
  constructor(canvas, { reducedMotion = false, mobile = false } = {}) {
    this.canvas = canvas;
    this.reduced = reducedMotion;
    this.mobile = mobile;
    this.target = { tx: 380, ty: -40, tz: 0, frame: 1000, el: 8, az: -18, off: 0.2, explode: 0,
      clips: 1, color: 0.55, scan: 0, sel: 0, cut: 0, film: 0.6, dim: 0 };
    this.p = { ...this.target };
    this.pointer = new THREE.Vector2();
    this.pointerS = new THREE.Vector2();
    this.hold = 0;            // 0..1 hold-to-roll power
    this.holding = false;
    this.time = 0;
    this.filmPos = 0;         // film travel in frames
    this.reelAngle = 0;
    this.blueprint = false;
    this.quality = { ratio: Math.min(window.devicePixelRatio || 1, mobile ? 1.5 : 1.75), bloom: true };
    this.fps = { frames: 0, t: 0, low: 0 };
    this.sound = null;
    this.lastTick = 0;
    this.anchors = {};
  }

  // ---------- Boot ----------
  async init(onProgress = () => {}) {
    const r = this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: false, powerPreference: 'high-performance' });
    r.setClearColor(0x000000, 1);
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.toneMappingExposure = 1.05;
    r.outputColorSpace = THREE.SRGBColorSpace;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1, 5, 30000);
    onProgress(0.1);

    this.buildStudio();          onProgress(0.25);
    this.buildReel();            onProgress(0.45);
    this.buildStrip();           onProgress(0.6);
    this.buildClips();           onProgress(0.7);
    this.buildParticles();
    this.buildBlueprint();       onProgress(0.8);
    this.buildPost();
    this.resize();
    window.addEventListener('resize', () => this.resize());
    if (r.compileAsync) await r.compileAsync(this.scene, this.camera);
    onProgress(1);
    this.clock = new THREE.Clock();
    r.setAnimationLoop(() => this.frame());
  }

  // A tiny photo studio, baked into the environment: dark room, one key softbox, two strip lights.
  buildStudio() {
    const studio = new THREE.Scene();
    const room = new THREE.Mesh(new THREE.BoxGeometry(8000, 8000, 8000), new THREE.MeshBasicMaterial({ color: 0x17171b, side: THREE.BackSide }));
    studio.add(room);
    const panel = (w, h, pos, color, k) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(k), side: THREE.DoubleSide }));
      m.position.set(...pos); m.lookAt(0, 0, 0); studio.add(m);
    };
    panel(2600, 1600, [-2400, 2200, 2400], '#ffffff', 3.2);   // key softbox, off-axis
    panel(260, 3600, [3000, 300, 1400], '#ff2e63', 2.4);      // strip: magenta edge line
    panel(260, 3600, [-2800, -200, -1600], '#2e8bff', 2.6);   // strip: blue edge line
    panel(3200, 3200, [0, 3800, -400], '#ffffff', 0.45);      // soft top fill
    panel(1400, 500, [1600, -2600, 2200], '#ffffff', 0.6);    // low kicker for the rim
    panel(5200, 2600, [-300, 1300, 3600], '#ffffff', 1.7);    // big front softbox: what the flat faces reflect
    panel(1300, 900, [2200, -700, 2800], '#dfe6ff', 0.7);     // front-right fill
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(studio, 0.03, 10, 20000).texture;
    this.scene.environmentIntensity = 1.5;
    pmrem.dispose();
  }

  // ---------- Textures made in code ----------
  brushedTexture() {
    // Circular brushing, used as a roughness map: rings of slightly different roughness.
    const s = 512, c = document.createElement('canvas'); c.width = c.height = s;
    const g = c.getContext('2d');
    g.fillStyle = '#7a7a7a'; g.fillRect(0, 0, s, s);
    let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let rr = 2; rr < s * 0.72; rr += 0.9) {
      const v = 108 + rnd() * 62 | 0;
      g.strokeStyle = `rgb(${v},${v},${v})`; g.lineWidth = 1 + rnd();
      g.beginPath(); g.arc(s / 2, s / 2, rr, 0, Math.PI * 2); g.stroke();
    }
    const t = new THREE.CanvasTexture(c);
    t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
    // Extrude caps use shape coordinates (mm) as UVs: map -150..150 mm onto 0..1.
    t.repeat.set(1 / 300, 1 / 300); t.offset.set(0.5, 0.5);
    return t;
  }

  filmAtlas() {
    // 8 frames of a podcast, drawn in colour; the shader decides how much colour shows.
    const TW = 256, TH = 320, N = 8;
    const c = document.createElement('canvas'); c.width = TW * N; c.height = TH;
    const g = c.getContext('2d');
    const palettes = [['#ff2e63', '#3b0b1d'], ['#2e8bff', '#081a38'], ['#ffb547', '#3a1f05'], ['#9b5cff', '#1b0b3a'],
      ['#ff2e63', '#081a38'], ['#2ee6c8', '#06302a'], ['#2e8bff', '#3b0b1d'], ['#ffb547', '#1b0b3a']];
    for (let i = 0; i < N; i++) {
      const x0 = i * TW;
      g.clearRect(x0, 0, TW, TH);
      g.fillStyle = '#0c0a09'; g.fillRect(x0, 0, TW, TH);                       // film base
      const [a, b] = palettes[i];
      const ix = x0 + 14, iy = 64, iw = TW - 28, ih = TH - 128;                 // image area
      const grad = g.createLinearGradient(ix, iy, ix + iw, iy + ih);
      grad.addColorStop(0, a); grad.addColorStop(1, b);
      g.fillStyle = grad; g.fillRect(ix, iy, iw, ih);
      // lamp glow
      const glow = g.createRadialGradient(ix + iw * (0.2 + 0.08 * i % 0.6), iy + 30, 4, ix + iw * 0.3, iy + 30, 120);
      glow.addColorStop(0, 'rgba(255,240,220,.55)'); glow.addColorStop(1, 'rgba(255,240,220,0)');
      g.fillStyle = glow; g.fillRect(ix, iy, iw, ih);
      // two speakers at a desk with microphones
      const lean = Math.sin(i * 1.7) * 8, laugh = i % 3 === 1;
      const person = (px, tone, tilt) => {
        g.fillStyle = tone;
        g.beginPath(); g.ellipse(px, iy + ih - 18, 46, 52, 0, Math.PI, 0); g.fill();               // shoulders
        g.beginPath(); g.arc(px + tilt, iy + ih - 86 - (laugh ? 6 : 0), 21, 0, Math.PI * 2); g.fill(); // head
      };
      person(ix + 62, 'rgba(10,10,14,.92)', lean);
      person(ix + iw - 62, 'rgba(18,16,22,.92)', -lean * 0.6);
      g.fillStyle = '#1a1a1f'; g.fillRect(ix, iy + ih - 22, iw, 22);                                // desk
      g.strokeStyle = '#c7cad1'; g.lineWidth = 3;
      [[ix + 96, -1], [ix + iw - 96, 1]].forEach(([mx, d]) => {
        g.beginPath(); g.moveTo(mx, iy + ih - 22); g.lineTo(mx + d * 10, iy + ih - 64); g.stroke();
        g.fillStyle = '#c7cad1'; g.beginPath(); g.ellipse(mx + d * 12, iy + ih - 70, 6, 10, d * 0.3, 0, Math.PI * 2); g.fill();
      });
      // frame line between images
      g.fillStyle = '#000'; g.fillRect(x0 + TW - 3, 0, 3, TH);
      // sprocket holes, punched out (transparent)
      for (let k = 0; k < 4; k++) {
        const hx = x0 + 18 + k * 60;
        g.clearRect(hx, 14, 30, 30); g.clearRect(hx, TH - 44, 30, 30);
      }
    }
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    t.generateMipmaps = true;
    return t;
  }

  // ---------- Geometry ----------
  flangeGeometry() {
    const R = REEL.radius, shape = new THREE.Shape();
    // Six kidney-shaped windows between r = 44 and r = 128 mm, drawn as explicit outlines.
    const win = (Math.PI * 2) / 6, span = win - 0.42, gapMid = 0.12 + span + 0.21;
    // Start the rim in the gap between two windows: a start point next to a window confuses triangulation.
    shape.absarc(0, 0, R, gapMid, gapMid + Math.PI * 2, false);
    for (let i = 0; i < 6; i++) {
      const a0 = i * win + 0.12, a1 = a0 + span, pts = [];
      for (let k = 0; k <= 18; k++) { const a = a0 + (a1 - a0) * k / 18; pts.push(new THREE.Vector2(Math.cos(a) * 128, Math.sin(a) * 128)); }
      for (let k = 0; k <= 8; k++) { const a = a1 - 0.05 - (a1 - a0 - 0.1) * k / 8; pts.push(new THREE.Vector2(Math.cos(a) * 44, Math.sin(a) * 44)); }
      shape.holes.push(new THREE.Path(pts.reverse()));
    }
    const spindle = new THREE.Path();                                   // square spindle hole
    spindle.moveTo(-7, -7); spindle.lineTo(-7, 7); spindle.lineTo(7, 7); spindle.lineTo(7, -7); spindle.closePath();
    shape.holes.push(spindle);
    const geo = new THREE.ExtrudeGeometry(shape, {
      depth: REEL.flange, bevelEnabled: true, bevelSize: 0.6, bevelThickness: 0.6, bevelSegments: 3,
      curveSegments: this.mobile ? 48 : 96,
    });
    geo.translate(0, 0, -REEL.flange / 2);
    return geo;   // material index 0 = flat faces, 1 = sides and bevels
  }

  buildReel() {
    const brushed = this.brushedTexture();
    this.mats = {
      satin: new THREE.MeshPhysicalMaterial({ color: '#d6dae1', metalness: 1, roughness: 0.62, roughnessMap: brushed, clearcoat: 0.25, clearcoatRoughness: 0.4 }),
      polished: new THREE.MeshPhysicalMaterial({ color: '#eef0f4', metalness: 1, roughness: 0.06 }),
      hub: new THREE.MeshPhysicalMaterial({ color: '#b3b8c0', metalness: 1, roughness: 0.3, anisotropy: 0.6 }),
      film: new THREE.MeshPhysicalMaterial({ color: '#1a120e', roughness: 0.3, metalness: 0.1, clearcoat: 1, clearcoatRoughness: 0.15, sheen: 0.4, sheenColor: '#553322' }),
    };
    const reel = this.reel = new THREE.Group();
    const spin = this.spin = new THREE.Group();
    reel.add(spin);
    const fg = this.flangeGeometry();
    const z = REEL.gap / 2 + REEL.flange / 2;
    const front = new THREE.Mesh(fg, [this.mats.satin, this.mats.polished]); front.position.z = z;
    const back = new THREE.Mesh(fg, [this.mats.satin, this.mats.polished]); back.position.z = -z;

    // Wound film: a lathe profile drawn counter-clockwise so faces point outward.
    const pts = [], h = REEL.gap / 2 - 0.5;
    for (let i = 0; i <= 24; i++) pts.push(new THREE.Vector2(REEL.hub + (REEL.pack - REEL.hub) * i / 24, -h));
    pts.push(new THREE.Vector2(REEL.pack, h));
    for (let i = 24; i >= 0; i--) pts.push(new THREE.Vector2(REEL.hub + (REEL.pack - REEL.hub) * i / 24, h));
    const packGeo = new THREE.LatheGeometry(pts, this.mobile ? 64 : 128); packGeo.rotateX(Math.PI / 2);
    const pack = new THREE.Mesh(packGeo, this.mats.film);

    const hubGeo = new THREE.CylinderGeometry(REEL.hub, REEL.hub, REEL.gap + 10, 64, 1, false); hubGeo.rotateX(Math.PI / 2);
    const hub = new THREE.Mesh(hubGeo, this.mats.hub);
    const capGeo = new THREE.TorusGeometry(REEL.hub - 4, 2.2, 16, 64);
    const cap1 = new THREE.Mesh(capGeo, this.mats.polished); cap1.position.z = REEL.gap / 2 + 5;
    const cap2 = cap1.clone(); cap2.position.z = -(REEL.gap / 2 + 5);
    const hubGroup = new THREE.Group(); hubGroup.add(hub, cap1, cap2);

    // Exploded view: each part has a base, a lift and an order (top parts leave first, come back last).
    this.parts = [
      { obj: front, base: front.position.clone(), lift: new THREE.Vector3(0, 0, 190), order: 1.0 },
      { obj: pack, base: new THREE.Vector3(), lift: new THREE.Vector3(0, 0, 80), order: 0.7 },
      { obj: hubGroup, base: new THREE.Vector3(), lift: new THREE.Vector3(0, 0, 10), order: 0.4 },
      { obj: back, base: back.position.clone(), lift: new THREE.Vector3(0, 0, -150), order: 0.1 },
    ];
    spin.add(front, back, pack, hubGroup);
    this.reelMeshes = [front, back, pack, hub, cap1, cap2];
    this.scene.add(reel);
    this.anchors.listen = new THREE.Vector3(0, REEL.pack * 0.8, 0);
    this.anchors.empower = new THREE.Vector3(0, 0, 0);
  }

  buildStrip() {
    // The path the film takes from the reel to the clips.
    const curve = this.curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(108, 46, 0), new THREE.Vector3(185, 84, 18), new THREE.Vector3(265, 62, 40),
      new THREE.Vector3(322, 0, 50), new THREE.Vector3(352, -82, 40), new THREE.Vector3(392, -152, 20),
      new THREE.Vector3(455, -192, 0),
    ], false, 'catmullrom', 0.4);
    const N = this.mobile ? 240 : 480, len = curve.getLength();
    const pos = [], uv = [], along = [], idx = [];
    const Z = new THREE.Vector3(0, 0, 1), W = new THREE.Vector3(), Wface = new THREE.Vector3();
    for (let i = 0; i <= N; i++) {
      const s = i / N, P = curve.getPointAt(s), T = curve.getTangentAt(s);
      const W0 = Z.clone().sub(T.clone().multiplyScalar(Z.dot(T))).normalize();   // width along the reel axis
      Wface.crossVectors(Z, T).normalize();                                        // twisted to face the viewer
      W.copy(W0).lerp(Wface, ease(clamp01(s / 0.16))).normalize();
      for (const side of [-1, 1]) {
        pos.push(P.x + W.x * side * STRIP_W / 2, P.y + W.y * side * STRIP_W / 2, P.z + W.z * side * STRIP_W / 2);
        uv.push(s * len / FRAME_MM, side < 0 ? 0 : 1);
        along.push(s);
      }
      if (i < N) { const a = i * 2; idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    geo.setAttribute('along', new THREE.Float32BufferAttribute(along, 1));
    geo.setIndex(idx);
    this.stripMat = new THREE.ShaderMaterial({
      side: THREE.DoubleSide, transparent: true,
      uniforms: {
        uAtlas: { value: this.filmAtlas() }, uOffset: { value: 0 }, uColorStart: { value: 0.5 },
        uScan: { value: -1 }, uScanOn: { value: 0 }, uSel: { value: 0 }, uCut: { value: 0 },
        uRed: { value: RED.clone() }, uBlue: { value: BLUE.clone() },
        uBlueprint: { value: 0 },
      },
      vertexShader: /* glsl */`
        attribute float along; varying vec2 vUv; varying float vL;
        void main(){ vUv = uv; vL = along; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: /* glsl */`
        uniform sampler2D uAtlas; uniform float uOffset, uColorStart, uScan, uScanOn, uSel, uCut, uBlueprint;
        uniform vec3 uRed, uBlue; varying vec2 vUv; varying float vL;
        void main(){
          float fu = vUv.x - uOffset; float idx = floor(fu); float fx = fract(fu);
          float tile = mod(idx, 8.0);
          vec4 c = texture2D(uAtlas, vec2((tile + fx) / 8.0, vUv.y));
          if (c.a < 0.5) discard;
          float g = dot(c.rgb, vec3(0.299, 0.587, 0.114));
          vec3 mono = vec3(g) * vec3(1.0, 0.97, 0.92) * 0.9;
          float colorMix = smoothstep(uColorStart - 0.14, uColorStart + 0.02, vL);
          vec3 col = mix(mono, c.rgb * 1.15, colorMix);
          // moments CLIX keeps: frames 2-4 and 8-9 of every 12
          float m = mod(idx, 12.0);
          float sel = step(1.5, m) * step(m, 4.5) + step(7.5, m) * step(m, 9.5);
          float inImg = step(0.18, vUv.y) * step(vUv.y, 0.82);
          float edge = 1.0 - step(0.05, fx) * step(fx, 0.95) * step(0.23, vUv.y) * step(vUv.y, 0.77);
          float seen = uScanOn > 0.5 ? step(vL, uScan + 0.02) : 1.0;
          col = mix(col, uRed * 1.8, sel * uSel * edge * inImg * seen);
          col += uRed * 0.18 * sel * uSel * inImg * seen;
          float d = vL - uScan; float beam = exp(-d * d * 1400.0) * uScanOn;
          col += uBlue * beam * 2.6;
          float alpha = mix(1.0, mix(0.08, 1.0, sel), uCut);
          if (uBlueprint > 0.5) { col = uBlue * (edge * inImg + 0.08); }
          gl_FragColor = vec4(col, alpha);
        }`,
    });
    this.strip = new THREE.Mesh(geo, this.stripMat);
    this.strip.renderOrder = 2;
    this.scene.add(this.strip);
    this.anchors.select = curve.getPointAt(0.5);
  }

  clipTexture(i) {
    const W = 360, H = 640, c = document.createElement('canvas'); c.width = W; c.height = H;
    const g = c.getContext('2d');
    const cols = [['#ff2e63', '#2b0a40'], ['#2e8bff', '#0a1b3b'], ['#ffb547', '#3b0b1d']][i];
    g.save(); g.beginPath(); g.roundRect(4, 4, W - 8, H - 8, 34); g.clip();
    const gr = g.createLinearGradient(0, 0, W, H); gr.addColorStop(0, cols[0]); gr.addColorStop(1, cols[1]);
    g.fillStyle = gr; g.fillRect(0, 0, W, H);
    const glow = g.createRadialGradient(W * 0.7, H * 0.22, 10, W * 0.7, H * 0.22, 260);
    glow.addColorStop(0, 'rgba(255,255,255,.45)'); glow.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = glow; g.fillRect(0, 0, W, H);
    g.fillStyle = 'rgba(6,6,10,.9)';                                     // speaker
    g.beginPath(); g.ellipse(W / 2, H * 0.78, 130, 150, 0, Math.PI, 0); g.fill();
    g.beginPath(); g.arc(W / 2, H * 0.44, 64, 0, Math.PI * 2); g.fill();
    g.fillStyle = 'rgba(0,0,0,.55)'; g.fillRect(0, H - 150, W, 150);
    g.fillStyle = '#fff'; g.font = '600 26px "IBM Plex Sans Arabic", sans-serif'; g.textAlign = 'center'; g.direction = 'rtl';
    const caps = ['وبعدين الـ startup دي قفلت', 'الـ feedback لازم ييجي بدري', 'قالي الـ deadline بكرة'];
    g.fillText(caps[i], W / 2, H - 98);
    g.direction = 'ltr'; g.font = '700 24px "Instrument Sans", sans-serif'; g.fillStyle = cols[0] === '#ffb547' ? '#ffd38a' : '#ffffff';
    const titles = ['Our startup died in 90 days', 'Get feedback before you build', "When 'tomorrow' is the deadline"];
    g.fillText(titles[i], W / 2, H - 52);
    g.restore();
    g.strokeStyle = 'rgba(255,255,255,.7)'; g.lineWidth = 4; g.beginPath(); g.roundRect(4, 4, W - 8, H - 8, 34); g.stroke();
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
    return t;
  }

  buildClips() {
    this.clips = [];
    const spots = [[600, 150, -60, 0.1], [646, -40, 20, 0], [566, -226, -30, -0.1]];
    const geo = new THREE.PlaneGeometry(108, 192);
    spots.forEach(([x, y, z, ry], i) => {
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: this.clipTexture(i), transparent: true, toneMapped: false, side: THREE.DoubleSide }));
      m.position.set(x, y, z); m.rotation.y = ry; m.userData = { base: m.position.clone(), i };
      this.scene.add(m); this.clips.push(m);
    });
    this.anchors.create = this.clips[1].position.clone().add(new THREE.Vector3(56, 40, 0));
  }

  buildParticles() {
    const n = this.mobile ? 160 : 360, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
    let seed = 3; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < n; i++) {
      const p = this.curve.getPointAt(rnd());
      pos.set([p.x + (rnd() - 0.5) * 260, p.y + (rnd() - 0.5) * 220, p.z + (rnd() - 0.5) * 220], i * 3);
      const c = rnd() > 0.5 ? BLUE : RED; col.set([c.r, c.g, c.b], i * 3);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    this.particles = new THREE.Points(geo, new THREE.PointsMaterial({ size: 2.6, vertexColors: true, transparent: true, opacity: 0.7, blending: THREE.AdditiveBlending, depthWrite: false }));
    this.scene.add(this.particles);
  }

  // Blueprint mode: swap every reel surface for its edges, proof it's geometry, not a video.
  buildBlueprint() {
    const lineMat = new THREE.LineBasicMaterial({ color: BLUE, transparent: true, opacity: 0.85 });
    this.lines = this.reelMeshes.map((m) => {
      m.userData.mat = m.material;
      const l = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 28), lineMat);
      l.visible = false; m.add(l); return l;
    });
  }
  setBlueprint(on) {
    this.blueprint = on;
    this.reelMeshes.forEach((m) => {
      m.material = on ? (Array.isArray(m.userData.mat) ? m.userData.mat.map(() => this.ghost()) : this.ghost()) : m.userData.mat;
    });
    this.lines.forEach((l) => (l.visible = on));
    this.stripMat.uniforms.uBlueprint.value = on ? 1 : 0;
  }
  ghost() { return this._ghost || (this._ghost = new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.0, depthWrite: false })); }

  buildPost() {
    const size = new THREE.Vector2(innerWidth, innerHeight);
    const rt = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, samples: this.mobile ? 0 : 4 });
    this.composer = new EffectComposer(this.renderer, rt);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(size, 0.55, 0.5, 0.86);         // high threshold: glints only
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());                          // ACES + sRGB
    this.grain = new ShaderPass({
      uniforms: { tDiffuse: { value: null }, uTime: { value: 0 }, uAmount: { value: 0.045 }, uDim: { value: 0 } },
      vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
      fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime, uAmount, uDim; varying vec2 vUv;
        float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
        void main(){ vec4 c = texture2D(tDiffuse, vUv);
          float n = h(vUv * 1000.0 + uTime) - 0.5;
          float v = smoothstep(1.1, 0.35, length(vUv - 0.5));
          c.rgb = (c.rgb + n * uAmount) * mix(1.0, v, 0.55) * (1.0 - uDim);
          gl_FragColor = c; }`,
    });
    this.composer.addPass(this.grain);
  }

  resize() {
    const w = innerWidth, h = innerHeight;
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
    this.renderer.setPixelRatio(this.quality.ratio);
    this.renderer.setSize(w, h, false);
    if (this.composer) { this.composer.setPixelRatio(this.quality.ratio); this.composer.setSize(w, h); }
  }

  // ---------- Input ----------
  setPointer(x, y) { this.pointer.set(x, y); }
  setHolding(on) { this.holding = on; if (on) this.ensureSound(); }
  ensureSound() {
    if (this.sound) { this.sound.ctx.resume(); return; }
    const AC = window.AudioContext || window.webkitAudioContext; if (!AC) return;
    const ctx = new AC(), len = ctx.sampleRate * 0.04, buf = ctx.createBuffer(1, len, ctx.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 6);
    const master = ctx.createGain(); master.gain.value = 0.5; master.connect(ctx.destination);
    this.sound = { ctx, buf, master, on: true };
  }
  setSound(on) { if (on) this.ensureSound(); if (this.sound) this.sound.on = on; }
  tick(level) {   // one sprocket click: a filtered noise burst
    const s = this.sound; if (!s || !s.on || s.ctx.state !== 'running') return;
    const src = s.ctx.createBufferSource(); src.buffer = s.buf;
    const f = s.ctx.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = 1800 + Math.random() * 900; f.Q.value = 3;
    const g = s.ctx.createGain(); g.gain.value = 0.25 * level;
    src.connect(f); f.connect(g); g.connect(s.master); src.start();
  }

  // ---------- Per frame ----------
  frame() {
    const dt = Math.min(this.clock.getDelta(), 0.05);
    this.time += dt;
    const k = this.reduced ? 1 : 1 - Math.exp(-dt * 3.2);              // ease toward the scroll target
    for (const key of PARAM_KEYS) this.p[key] += (this.target[key] - this.p[key]) * k;
    const p = this.p;
    this.pointerS.lerp(this.pointer, 1 - Math.exp(-dt * 4));
    this.hold += ((this.holding ? 1 : 0) - this.hold) * (1 - Math.exp(-dt * (this.holding ? 1.6 : 0.9)));

    // One clock drives the reel and the film, so they never drift apart.
    const speed = (this.reduced ? 0.15 : p.film) * 0.55 + this.hold * 4.2;            // frames per second
    this.filmPos += speed * dt;
    this.reelAngle -= (speed * FRAME_MM / REEL.pack) * dt;
    this.spin.rotation.z = this.reelAngle;
    const perfs = Math.floor(this.filmPos * 4);
    if (perfs !== this.lastTick && speed > 1.2) { this.lastTick = perfs; this.tick(Math.min(1, speed / 4)); }
    else if (speed <= 1.2) this.lastTick = perfs;

    // Exploded view
    const e = p.explode;
    for (const part of this.parts) {
      const delay = (1 - part.order) * 0.42, t = ease(clamp01((e - delay) / 0.58));
      part.obj.position.copy(part.base).addScaledVector(part.lift, t);
    }

    // Film strip uniforms
    const u = this.stripMat.uniforms;
    u.uOffset.value = this.filmPos;
    u.uColorStart.value = 1.02 - p.color * 0.95;
    u.uScanOn.value = p.scan > 0.05 ? 1 : 0;
    u.uScan.value = this.reduced ? 0.7 : (this.time * 0.18) % 1.15;
    u.uSel.value = p.sel; u.uCut.value = p.cut;

    // Clips grow in one after another and float
    this.clips.forEach((m, i) => {
      const t = ease(clamp01(p.clips * 1.6 - i * 0.3));
      m.scale.setScalar(Math.max(0.001, t));
      m.material.opacity = t;
      const bob = this.reduced ? 0 : Math.sin(this.time * 0.9 + i * 1.8) * 6;
      m.position.copy(m.userData.base).add(new THREE.Vector3(0, bob, 0));
      m.lookAt(this.camera.position.x * 0.2 + m.position.x * 0.8, this.camera.position.y * 0.3 + m.position.y * 0.7, this.camera.position.z);
    });
    if (!this.reduced) { this.particles.rotation.y = Math.sin(this.time * 0.05) * 0.05; this.particles.position.y = Math.sin(this.time * 0.3) * 6; }
    this.particles.material.opacity = 0.25 + p.scan * 0.5;

    // Reel floats gently; cursor rotates the studio, not the object
    if (!this.reduced) this.reel.position.y = Math.sin(this.time * 0.6) * 4;
    this.scene.environmentRotation.set(this.pointerS.y * 0.45, -this.pointerS.x * 0.8, 0);
    this.placeCamera();

    this.grain.uniforms.uTime.value = this.reduced ? 0 : this.time;
    this.grain.uniforms.uDim.value = p.dim;
    this.bloom.enabled = this.quality.bloom;
    this.composer.render(dt);
    this.watchFps(dt);
    if (this.onFrame) this.onFrame();
  }

  // Frame by size, not distance: "fit `frame` mm on screen" works on a phone and a monitor.
  placeCamera() {
    const p = this.p, cam = this.camera;
    const half = THREE.MathUtils.degToRad(cam.fov / 2);
    let dist = (p.frame / 2) / Math.tan(half);
    if (cam.aspect < 1) dist /= Math.max(cam.aspect, 0.5);
    const el = THREE.MathUtils.degToRad(p.el + this.pointerS.y * -2), az = THREE.MathUtils.degToRad(p.az + this.pointerS.x * 3);
    const T = new THREE.Vector3(p.tx, p.ty, p.tz);
    cam.position.set(T.x + dist * Math.cos(el) * Math.sin(az), T.y + dist * Math.sin(el), T.z + dist * Math.cos(el) * Math.cos(az));
    cam.lookAt(T);
    // Screen offset: slide the frame sideways so the object sits beside the text.
    const off = cam.aspect < 0.8 ? 0 : p.off;
    const right = new THREE.Vector3().setFromMatrixColumn(cam.matrixWorld, 0);
    const visW = 2 * dist * Math.tan(half) * cam.aspect;
    const shift = right.multiplyScalar(-off * visW);
    cam.position.add(shift); T.add(shift); cam.lookAt(T);
  }

  // Adaptive quality: if fps stays under 40, lower resolution first, then turn bloom off.
  watchFps(dt) {
    const f = this.fps; f.frames++; f.t += dt;
    if (f.t < 2) return;
    const fps = f.frames / f.t; f.frames = 0; f.t = 0;
    if (fps < 40 && document.visibilityState === 'visible') {
      if (this.quality.ratio > 1) { this.quality.ratio = Math.max(1, this.quality.ratio - 0.35); this.resize(); }
      else if (this.quality.bloom) this.quality.bloom = false;
    }
  }

  // Screen position (px) of a named anchor, for HTML callouts.
  project(name) {
    const a = this.anchors[name]; if (!a) return null;
    const v = a.clone();
    if (name === 'listen') v.add(this.parts[1].obj.position);
    v.y += this.reel.position.y;
    v.project(this.camera);
    return { x: (v.x + 1) / 2 * innerWidth, y: (1 - v.y) / 2 * innerHeight, front: v.z < 1 };
  }
}
