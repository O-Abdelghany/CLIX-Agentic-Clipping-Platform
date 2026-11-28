// Page director: reads the scroll position and tells the reel engine where the camera should be.
// Reveals and the demo are driven from scroll position too (observers skip beats on heavy GPU frames).
import { ReelEngine, PARAM_KEYS } from './engine.js';

// Camera script: one shot per section. Units are millimetres; el/az in degrees.
const CUES = {
  hero:       { tx: 260, ty: -10, tz: 0,  frame: 820,  el: 8,  az: -16, off: 0.22,  explode: 0,    clips: 1,    color: 0.55, scan: 0, sel: 0,   cut: 0,    film: 0.6,  dim: 0 },
  problem:    { tx: 300, ty: 30,  tz: 45, frame: 300,  el: 4,  az: 14,  off: -0.2,  explode: 0,    clips: 0,    color: 0,    scan: 0, sel: 0,   cut: 0,    film: 0.15, dim: 0 },
  meet:       { tx: 230, ty: -20, tz: 0,  frame: 900,  el: 14, az: 8,   off: 0.25,  explode: 0,    clips: 0.25, color: 0.25, scan: 1, sel: 0.7, cut: 0,    film: 0.4,  dim: 0 },
  listen:     { tx: 0,   ty: 0,   tz: 40, frame: 600,  el: 22, az: -38, off: 0.22,  explode: 1,    clips: 0,    color: 0.15, scan: 0, sel: 0,   cut: 0,    film: 0.3,  dim: 0 },
  select:     { tx: 330, ty: -20, tz: 45, frame: 480,  el: 6,  az: 4,   off: -0.22,  explode: 0.25, clips: 0,    color: 0.5,  scan: 1, sel: 1,   cut: 0,    film: 0.35, dim: 0 },
  create:     { tx: 590, ty: -40, tz: 0,  frame: 800,  el: 4,  az: -10, off: -0.22,  explode: 0,    clips: 1,    color: 1,    scan: 0, sel: 1,   cut: 0.75, film: 0.4,  dim: 0 },
  empower:    { tx: 40,  ty: 0,   tz: 0,  frame: 520,  el: 26, az: 32,  off: 0.22,  explode: 0,    clips: 0.6,  color: 1,    scan: 0, sel: 0.3, cut: 0,    film: 0.5,  dim: 0 },
  features:   { tx: 240, ty: -20, tz: 0,  frame: 1000, el: 30, az: 62,  off: -0.22, explode: 0.15, clips: 0,    color: 0.8,  scan: 0, sel: 0,   cut: 0,    film: 0.5,  dim: 0 },
  experience: { tx: 260, ty: -30, tz: 0,  frame: 1050, el: 10, az: -5,  off: 0,     explode: 0,    clips: 1,    color: 1,    scan: 1, sel: 1,   cut: 0,    film: 0.5,  dim: 0.72 },
  why:        { tx: 120, ty: -20, tz: 0,  frame: 800,  el: 12, az: -58, off: 0.24,  explode: 0,    clips: 1,    color: 1,    scan: 0, sel: 0,   cut: 0,    film: 0.4,  dim: 0 },
  cta:        { tx: 260, ty: -20, tz: 0,  frame: 1700, el: 18, az: -12, off: -0.3,    explode: 0,    clips: 1,    color: 1,    scan: 0, sel: 0,   cut: 0,    film: 0.5,  dim: 0.72 },
};
const STEP_LABELS = { listen: ['01', 'Listen'], select: ['02', 'Select'], create: ['03', 'Create'], empower: ['04', 'Empower'] };

const $ = (s) => document.querySelector(s);
const clamp01 = (v) => Math.min(1, Math.max(0, v));
const smooth = (t) => t * t * (3 - 2 * t);
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const mobile = matchMedia('(max-width: 900px)').matches;
let engine = null, keys = [];

// ---------- Scroll → camera ----------
function measure() {
  const vh = innerHeight;
  keys = [];
  document.querySelectorAll('[data-cue]').forEach((el) => {
    const r = el.getBoundingClientRect(), top = r.top + scrollY, h = r.height, cue = el.dataset.cue;
    if (h > vh * 1.5) { keys.push({ y: top + vh / 2, cue }); keys.push({ y: top + h - vh / 2, cue }); }
    else keys.push({ y: top + h / 2, cue });
  });
  keys.sort((a, b) => a.y - b.y);
}
function blend() {
  const y = scrollY + innerHeight / 2;
  let i = 0;
  while (i < keys.length - 1 && keys[i + 1].y <= y) i++;
  const a = keys[i], b = keys[Math.min(i + 1, keys.length - 1)];
  const t = b === a || y <= a.y ? 0 : smooth(clamp01((y - a.y) / (b.y - a.y)));
  const A = CUES[a.cue], B = CUES[b.cue], out = {};
  for (const k of PARAM_KEYS) out[k] = A[k] + (B[k] - A[k]) * t;
  // nearest step, for the callout
  const near = keys.reduce((m, kf) => (Math.abs(kf.y - y) < Math.abs(m.y - y) ? kf : m), keys[0]);
  return { params: out, near, dist: Math.abs(near.y - y) };
}

// ---------- Callout for the four steps ----------
const cLine = $('#calloutLine'), cDot = $('#calloutDot'), cSvg = $('#callout'), cLabel = $('#calloutLabel');
function callout(near, dist) {
  const step = STEP_LABELS[near.cue];
  const show = engine && step && dist < innerHeight * 0.3 && innerWidth > 900;
  cSvg.style.opacity = cLabel.style.opacity = show ? 1 : 0;
  if (!show) return;
  const p = engine.project(near.cue);
  if (!p) return;
  const lx = Math.min(innerWidth - 220, p.x + 80), ly = Math.max(90, p.y - 70);
  cDot.setAttribute('cx', p.x); cDot.setAttribute('cy', p.y);
  cLine.setAttribute('x1', p.x); cLine.setAttribute('y1', p.y); cLine.setAttribute('x2', lx); cLine.setAttribute('y2', ly + 18);
  if (cLabel.dataset.cue !== near.cue) { cLabel.dataset.cue = near.cue; cLabel.innerHTML = `<b>${step[0]}</b>${step[1]}`; }
  cLabel.style.transform = `translate(${lx}px, ${ly}px)`;
  cLabel.style.left = '0'; cLabel.style.top = '0';
}

// ---------- Text reveals from scroll position ----------
const reveals = [...document.querySelectorAll('.reveal')];
function revealAll() {
  if (reduced) return;
  const vh = innerHeight;
  for (const el of reveals) {
    const r = el.getBoundingClientRect();
    if (r.height > vh * 0.9) { el.style.opacity = 1; el.style.transform = 'none'; continue; }
    const d = Math.abs(r.top + r.height / 2 - vh / 2) / (vh * 0.5 + r.height / 2);
    const o = smooth(clamp01((1 - d) * 2.2));
    el.style.opacity = o.toFixed(3);
    el.style.transform = `translateY(${((1 - o) * 26).toFixed(1)}px)`;
  }
}

// ---------- The CLIX experience demo ----------
const MOMENTS = [
  { s: 0.11, e: 0.17, tag: 'Story', len: '0:58', ar: 'وبعدين الـ startup دي قفلت في 3 شهور', ti: 'Our first startup died in 90 days', c: ['#ff2e63', '#2b0a40'] },
  { s: 0.32, e: 0.37, tag: 'Advice', len: '0:41', ar: 'أهم حاجة الـ feedback ييجي بدري', ti: 'Get feedback before you build', c: ['#2e8bff', '#0a1b3b'] },
  { s: 0.56, e: 0.60, tag: 'Joke', len: '0:27', ar: 'قالي الـ deadline بكرة… بكرة إمتى؟', ti: "When 'tomorrow' is the deadline", c: ['#ffb547', '#3b0b1d'] },
  { s: 0.78, e: 0.85, tag: 'Debate', len: '1:12', ar: 'مش موافق، الـ AI مش هياخد شغلك', ti: 'Will AI take your job? Two takes', c: ['#9b5cff', '#0a1b3b'] },
];
const wave = $('#wave'), scanEl = $('#scan'), segsEl = $('#segs'), clipsEl = $('#clipsrow'), status = $('#xstatus'), xsec = $('#experience');
const BARS = mobile ? 90 : 160;
let seed = 11; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const bars = Array.from({ length: BARS }, (_, i) => {
  const b = document.createElement('i'), x = i / BARS;
  const loud = MOMENTS.some((m) => x >= m.s && x <= m.e) ? 0.35 : 0;
  b.style.height = `${Math.round((0.18 + rnd() * 0.5 + loud) * 100) / 1.3}%`;
  b.dataset.hit = loud ? 1 : 0;
  wave.appendChild(b); return b;
});
MOMENTS.forEach((m) => {
  const s = document.createElement('div'); s.className = 'seg'; s.textContent = m.tag;
  s.style.left = `${m.s * 100}%`; s.style.width = `${Math.max(7, (m.e - m.s) * 100)}%`;
  segsEl.appendChild(s); m.segEl = s;
  const c = document.createElement('div'); c.className = 'vclip';
  c.style.background = `radial-gradient(circle at 72% 20%, rgba(255,255,255,.4), transparent 45%), linear-gradient(160deg, ${m.c[0]}, ${m.c[1]})`;
  c.innerHTML = '<span class="tag"></span><span class="len"></span><div class="who"></div><div class="cap"><p class="ar"></p><p class="ti"></p></div>';
  c.querySelector('.tag').textContent = m.tag; c.querySelector('.len').textContent = m.len;
  c.querySelector('.ar').textContent = m.ar; c.querySelector('.ti').textContent = m.ti;
  clipsEl.appendChild(c); m.clipEl = c;
});
const note = document.createElement('p'); note.className = 'xnote'; note.textContent = 'Sample episode and captions, made up to show the flow.';
$('#xdemo').appendChild(note);
let lastP = -1;
function demo() {
  const r = xsec.getBoundingClientRect();
  const p = clamp01(-r.top / Math.max(1, r.height - innerHeight));
  if (Math.abs(p - lastP) < 0.002) return; lastP = p;
  const s = clamp01(p / 0.42);
  scanEl.style.left = `calc(${(s * 100).toFixed(2)}% - 1px)`;
  scanEl.style.opacity = s >= 1 ? 0 : 1;
  bars.forEach((b, i) => { const on = i / BARS <= s; b.classList.toggle('on', on && b.dataset.hit === '0'); b.classList.toggle('hit', on && b.dataset.hit === '1'); });
  MOMENTS.forEach((m, i) => {
    m.segEl.classList.toggle('show', s >= m.e);
    m.clipEl.classList.toggle('show', p > 0.5 + i * 0.07);
  });
  status.textContent = p > 0.72 ? '4 clips ready for review' : s >= 1 ? '4 moments found' : 'Scanning';
}

// ---------- Controls ----------
const holdBtn = $('#holdBtn'), holdRing = $('#holdRing'), holdLabel = $('#holdLabel'), soundBtn = $('#soundBtn'), bpBtn = $('#blueprintBtn');
const setHold = (on) => { if (engine) engine.setHolding(on); };
holdBtn.addEventListener('pointerdown', (e) => { holdBtn.setPointerCapture(e.pointerId); setHold(true); });
['pointerup', 'pointercancel', 'lostpointercapture'].forEach((t) => holdBtn.addEventListener(t, () => setHold(false)));
holdBtn.addEventListener('keydown', (e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); setHold(true); } });
holdBtn.addEventListener('keyup', (e) => { if (e.key === ' ' || e.key === 'Enter') setHold(false); });
holdBtn.addEventListener('contextmenu', (e) => e.preventDefault());
soundBtn.addEventListener('click', () => { if (!engine) return; const on = !(engine.sound && engine.sound.on); engine.setSound(on); });
bpBtn.addEventListener('click', () => { if (!engine) return; const on = !engine.blueprint; engine.setBlueprint(on); bpBtn.setAttribute('aria-pressed', on); });
addEventListener('pointermove', (e) => { if (engine) engine.setPointer(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight * 2 - 1)); }, { passive: true });

// ---------- Loop ----------
function update() {
  revealAll();
  demo();
  if (engine && keys.length) {
    const { params, near, dist } = blend();
    Object.assign(engine.target, params);
    callout(near, dist);
    holdRing.style.strokeDashoffset = (125.7 * (1 - engine.hold)).toFixed(1);
    holdLabel.textContent = engine.hold > 0.95 ? 'Rolling' : 'Hold to roll';
    const on = !!(engine.sound && engine.sound.on);
    if (soundBtn.dataset.on !== String(on)) { soundBtn.dataset.on = on; soundBtn.textContent = on ? 'Sound on' : 'Sound off'; soundBtn.setAttribute('aria-pressed', on); }
  }
  requestAnimationFrame(update);
}

// ---------- Boot ----------
function webglOK() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch { return false; }
}
async function boot() {
  const bar = $('#loaderBar'), loader = $('#loader');
  const fontsReady = Promise.race([document.fonts ? document.fonts.ready : Promise.resolve(), new Promise((r) => setTimeout(r, 2500))]);
  try {
    if (!webglOK()) throw new Error('WebGL is not available');
    await fontsReady;
    engine = new ReelEngine($('#stage'), { reducedMotion: reduced, mobile });
    await engine.init((p) => { bar.style.width = `${Math.round(p * 100)}%`; });
  } catch (err) {
    console.warn('CLIX: 3D view unavailable, showing the static logo instead.', err);
    document.documentElement.classList.add('no3d');
    engine = null;
  }
  measure();
  addEventListener('resize', measure);
  addEventListener('load', measure);
  loader.classList.add('done');
  requestAnimationFrame(update);
}
boot();
