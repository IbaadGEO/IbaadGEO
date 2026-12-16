// Draws every profile card (light and dark) into profile/cards/ and writes README.md.
import { readFile, writeFile, mkdir, rm } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import sharp from 'sharp';
import { fileURLToPath } from 'node:url';
import * as icons from 'simple-icons';
import subsetFont from 'subset-font';

const DIR = new URL('.', import.meta.url);
const ROOT = new URL('../', DIR);
const CARDS = new URL('cards/', DIR);
const config = JSON.parse(await readFile(new URL('config.json', DIR), 'utf8'));
const dataFile = new URL('data/github.json', DIR);
const SAMPLE = !existsSync(dataFile);
const data = SAMPLE ? sampleData() : JSON.parse(await readFile(dataFile, 'utf8'));

const fontFile = (w) => new URL(`../node_modules/@fontsource/jetbrains-mono/files/jetbrains-mono-latin-${w}-normal.woff2`, DIR);
const FONTS = { 400: await readFile(fontFile(400)), 700: await readFile(fontFile(700)) };

const THEMES = {
  light: { bg: '#FBF3EC', border: '#EAD3CC', text: '#1E0B0C', muted: '#7A5E5A', sq: ['#F1E2DD', '#F7C6BF', '#F08A80', '#E1141A', '#9A0B10'] },
  dark: { bg: '#140A0B', border: '#2E1A1C', text: '#FBF3EC', muted: '#A98F8B', sq: ['#24100F', '#5A0D12', '#9A1218', '#E1141A', '#FF5A5E'] },
};
const T = 12; // seconds per build/hold/clear loop
const W = 1280, HALF = 630;

// ---------- helpers ----------
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unesc = (s) => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');
const r1 = (n) => Math.round(n * 10) / 10;
const textW = (s, size) => s.length * size * 0.6; // JetBrains Mono advance is 0.6em

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function wrap(text, max) {
  const lines = [];
  let line = '';
  for (const word of text.split(/\s+/)) {
    if (line && (line + ' ' + word).length > max) { lines.push(line); line = word; } else line = line ? line + ' ' + word : word;
  }
  if (line) lines.push(line);
  return lines;
}

function mix(a, b, t) {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, '0')).join('');
}

const fmtDate = (iso) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

// Animation: every animated element shares one loop; its class sets the move, a delay class staggers it.
// backwards fill hides it until its delay, so the build ripples; reduced motion shows the finished card.
function anim() {
  const delays = new Map();
  return {
    a(kind, delay) {
      const q = Math.round(delay / 0.04);
      delays.set(q, `.t${q}{animation-delay:${(q * 0.04).toFixed(2)}s}`);
      return `${kind} t${q}`;
    },
    css: () => [...delays.values()].join(''),
  };
}

const KEYFRAMES = `
.p,.f,.d,.x,.s{animation:${T}s cubic-bezier(.2,.8,.3,1.15) infinite backwards;transform-box:fill-box;transform-origin:center}
.p{animation-name:p}.f{animation-name:f}.d{animation-name:d}.x{animation-name:x}.s{animation-name:s;transform-origin:left center}
@keyframes p{0%{opacity:0;transform:scale(.2)}3%{opacity:1;transform:none}90%{opacity:1;transform:none}95%,100%{opacity:0;transform:scale(.2)}}
@keyframes f{0%{opacity:0}4%{opacity:1}90%{opacity:1}95%,100%{opacity:0}}
@keyframes d{0%{opacity:0;transform:translateY(-70px)}4%{opacity:1;transform:none}90%{opacity:1;transform:none}95%,100%{opacity:0;transform:translateY(12px)}}
@keyframes x{0%{opacity:0;transform:scaleX(0)}4%{opacity:1;transform:none}90%{opacity:1;transform:none}95%,100%{opacity:0;transform:scaleX(0)}}
@keyframes s{0%{transform:scaleX(0)}25%{transform:none}90%{transform:none;opacity:1}95%,100%{transform:none;opacity:0}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}`;

async function svg({ w, h, title, body, css = '' }, t) {
  const chars = [...(body.match(/>[^<>]+</g) ?? [])].map((m) => unesc(m.slice(1, -1))).join('') + ' ';
  const face = async (weight) => {
    const sub = await subsetFont(FONTS[weight], chars, { targetFormat: 'woff2' });
    return `@font-face{font-family:JBM;font-weight:${weight};src:url(data:font/woff2;base64,${sub.toString('base64')}) format('woff2')}`;
  };
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img"><title>${esc(title)}</title>` +
    `<style>${await face(400)}${await face(700)}text{font-family:JBM,ui-monospace,monospace;fill:${t.text}}.m{fill:${t.muted}}.b{font-weight:700}${KEYFRAMES}${css}</style>` +
    `<rect x=".5" y=".5" width="${w - 1}" height="${h - 1}" rx="14" fill="${t.bg}" stroke="${t.border}"/>${body}</svg>`;
}

function heading(t, label, x = 32, y = 46) {
  return `<rect x="${x}" y="${y - 13}" width="14" height="14" rx="3" fill="${t.sq[3]}"/><text x="${x + 24}" y="${y}" font-size="18" class="m">${esc(label)}</text>`;
}

const sampleTag = (t, w) => (SAMPLE ? `<rect x="${w - 150}" y="24" width="122" height="28" rx="14" fill="none" stroke="${t.border}"/><text x="${w - 89}" y="43" font-size="13" text-anchor="middle" class="m">Sample data</text>` : '');

// simple-icons logo, or a simple line icon when the logo isn't there. Drawn in a 24x24 box.
function icon(slug, x, y, size, color) {
  const s = size / 24;
  const key = slug ? 'si' + slug[0].toUpperCase() + slug.slice(1) : '';
  const tr = `transform="translate(${x} ${y}) scale(${r1(s * 100) / 100})"`;
  if (icons[key]) return `<path ${tr} fill="${color}" d="${icons[key].path}"/>`;
  const line = `fill="none" stroke="${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"`;
  return `<g ${tr} ${line}><rect x="2" y="3" width="20" height="18" rx="3"/><path d="M7 9l3 3-3 3M12 15h5"/></g>`;
}
const linkedinIcon = (x, y, size, color) =>
  `<g transform="translate(${x} ${y}) scale(${r1((size / 24) * 100) / 100})" fill="none" stroke="${color}" stroke-width="1.8" stroke-linecap="round"><rect x="2" y="2" width="20" height="20" rx="4"/><path d="M7.5 10.5v6M7.5 7.3v.2M11.5 16.5v-6M11.5 13.2c0-1.7 1.1-2.7 2.5-2.7s2.5 1 2.5 2.7v3.3"/></g>`;
const anyIcon = (item, x, y, size, color) => (item.label === 'LinkedIn' && !item.icon ? linkedinIcon(x, y, size, color) : icon(item.icon, x, y, size, color));

// ---------- data ----------
function sampleData() {
  const rand = rng(7);
  const today = new Date();
  const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 364));
  start.setUTCDate(start.getUTCDate() - start.getUTCDay());
  const calendar = [];
  for (let d = new Date(start); d <= today; d.setUTCDate(d.getUTCDate() + 1)) {
    const r = rand();
    calendar.push({ date: d.toISOString().slice(0, 10), count: r < 0.45 ? 0 : Math.floor(r * r * 12) });
  }
  return {
    stats: { commits: 412, prs: 18, issues: 9, stars: 24, repos: 14, followers: 20 },
    languages: { JavaScript: 520000, Python: 310000, HTML: 90000, CSS: 60000, 'Jupyter Notebook': 40000 },
    calendar,
  };
}

function streaks(cal) {
  let best = { len: 0 }, run = null;
  cal.forEach((d, i) => {
    if (d.count > 0) {
      run = run ? { ...run, end: i, len: run.len + 1 } : { start: i, end: i, len: 1 };
      if (run.len > best.len) best = { ...run };
    } else run = null;
  });
  let end = cal.length - 1;
  if (cal[end]?.count === 0) end--; // today can still be empty
  let s = end;
  while (s >= 0 && cal[s].count > 0) s--;
  const current = end >= 0 && cal[end].count > 0 ? { start: s + 1, end, len: end - s } : { len: 0 };
  return { best, current, total: cal.reduce((n, d) => n + d.count, 0) };
}

// ---------- photo ----------
async function photoGrid() {
  const N = 40;
  const src = sharp(fileURLToPath(new URL(config.photo.file, DIR)));
  const { width, height } = await src.metadata();
  const c = config.photo.crop;
  const size = Math.round(Math.min(width, height) * c.size);
  const { data: px } = await src
    .extract({ left: Math.round(width * c.left), top: Math.round(height * c.top), width: size, height: size })
    .resize(N, N, { kernel: 'lanczos3' }).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const lum = [], plainBg = [];
  for (let i = 0; i < N * N; i++) {
    const [r, g, b] = [px[i * 3], px[i * 3 + 1], px[i * 3 + 2]];
    lum.push(0.2126 * r + 0.7152 * g + 0.0722 * b);
    plainBg.push(lum[i] > 175 && Math.max(r, g, b) - Math.min(r, g, b) < 30);
  }
  // Background = light, grey pixels reachable from the top and side edges.
  const bg = new Array(N * N).fill(false);
  const stack = [];
  for (let i = 0; i < N; i++) stack.push(i, i * N, i * N + N - 1);
  while (stack.length) {
    const i = stack.pop();
    if (bg[i] || !plainBg[i]) continue;
    bg[i] = true;
    const x = i % N, y = Math.floor(i / N);
    if (x > 0) stack.push(i - 1);
    if (x < N - 1) stack.push(i + 1);
    if (y > 0) stack.push(i - N);
    if (y < N - 1) stack.push(i + N);
  }
  // Equalise the face into 7 bands so features stay readable whatever the lighting.
  const fg = lum.map((l, i) => [l, i]).filter(([, i]) => !bg[i]).sort((a, b) => a[0] - b[0]);
  const band = new Array(N * N).fill(-1);
  fg.forEach(([, i], k) => (band[i] = Math.min(6, Math.floor((k / fg.length) * 7))));
  return { N, band }; // band: -1 background, 0 darkest .. 6 brightest
}

// ---------- cards ----------
const FONT5x7 = {
  A: '01110 10001 10001 11111 10001 10001 10001', B: '11110 10001 10001 11110 10001 10001 11110', C: '01110 10001 10000 10000 10000 10001 01110',
  D: '11110 10001 10001 10001 10001 10001 11110', E: '11111 10000 10000 11110 10000 10000 11111', F: '11111 10000 10000 11110 10000 10000 10000',
  G: '01110 10001 10000 10111 10001 10001 01111', H: '10001 10001 10001 11111 10001 10001 10001', I: '01110 00100 00100 00100 00100 00100 01110',
  J: '00111 00010 00010 00010 00010 10010 01100', K: '10001 10010 10100 11000 10100 10010 10001', L: '10000 10000 10000 10000 10000 10000 11111',
  M: '10001 11011 10101 10101 10001 10001 10001', N: '10001 10001 11001 10101 10011 10001 10001', O: '01110 10001 10001 10001 10001 10001 01110',
  P: '11110 10001 10001 11110 10000 10000 10000', Q: '01110 10001 10001 10001 10101 10010 01101', R: '11110 10001 10001 11110 10100 10010 10001',
  S: '01111 10000 10000 01110 00001 00001 11110', T: '11111 00100 00100 00100 00100 00100 00100', U: '10001 10001 10001 10001 10001 10001 01110',
  V: '10001 10001 10001 10001 10001 01010 00100', W: '10001 10001 10001 10101 10101 10101 01010', X: '10001 10001 01010 00100 01010 10001 10001',
  Y: '10001 10001 01010 00100 00100 00100 00100', Z: '11111 00001 00010 00100 01000 10000 11111', ' ': '00000 00000 00000 00000 00000 00000 00000',
};

async function header(t, mode, photo) {
  const A = anim();
  let body = '';
  // photo: 40x40 squares in 7 shades; dark mode lights the bright parts, light mode the dark parts
  const shades = Array.from({ length: 7 }, (_, i) => mix(t.sq[1], t.sq[4], i / 6));
  const cell = 9, ox = 40, oy = 30;
  for (let y = 0; y < photo.N; y++) for (let x = 0; x < photo.N; x++) {
    const b = photo.band[y * photo.N + x];
    const fill = b < 0 ? t.sq[0] : shades[mode === 'dark' ? b : 6 - b];
    body += `<rect class="${A.a('p', 0.1 + (x + y) * 0.03)}" x="${ox + x * cell}" y="${oy + y * cell}" width="7.6" height="7.6" rx="1.6" fill="${fill}"/>`;
  }
  // name on a contribution graph
  const name = config.name.toUpperCase().slice(0, 8).replace(/[^A-Z ]/g, ' ');
  const nameCols = name.length * 6 - 1, cols = Math.max(36, nameCols + 4), rows = 11;
  const cs = Math.min(20, 780 / cols), gx = 470, gy = 36;
  const c0 = Math.floor((cols - nameCols) / 2), r0 = 2;
  const on = new Set();
  [...name].forEach((ch, k) => FONT5x7[ch].split(' ').forEach((row, ry) => [...row].forEach((bit, rx) => bit === '1' && on.add(`${c0 + k * 6 + rx},${r0 + ry}`))));
  const rand = rng(name.length * 977 + name.charCodeAt(0));
  let lit = '', clip = '';
  for (let x = 0; x < cols; x++) for (let y = 0; y < rows; y++) {
    const r = rand();
    const lvl = r < 0.62 ? 0 : r < 0.88 ? 1 : 2; // kept faint so the name stands out
    const [px, py, s] = [r1(gx + x * cs), r1(gy + y * cs), r1(cs - 4)];
    body += `<rect x="${px}" y="${py}" width="${s}" height="${s}" rx="3" fill="${t.sq[lvl]}"/>`;
    if (on.has(`${x},${y}`)) {
      lit += `<rect class="${A.a('p', 0.8 + (x - c0) * 0.06 + y * 0.01)}" x="${px}" y="${py}" width="${s}" height="${s}" rx="3" fill="${t.sq[4]}"/>`;
      clip += `<rect x="${px}" y="${py}" width="${s}" height="${s}" rx="3"/>`;
    }
  }
  const gw = cols * cs;
  body += lit + `<defs><clipPath id="nm">${clip}</clipPath><linearGradient id="sw"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".6"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>` +
    `<g clip-path="url(#nm)"><rect class="sweep" x="${gx - 260}" y="${gy}" width="240" height="${rows * cs}" fill="url(#sw)"/></g>`;
  const css = `.sweep{animation:sweep ${T}s ease-in-out infinite}@keyframes sweep{0%,26%{transform:translateX(0)}46%,100%{transform:translateX(${Math.round(gw + 280)}px)}}`;
  // role and location
  const roleLines = wrap(config.role, Math.floor(780 / (21 * 0.6)));
  roleLines.forEach((l, i) => (body += `<text class="${A.a('f', 1.6 + i * 0.2)}" x="${gx}" y="${300 + i * 30}" font-size="21">${esc(l)}</text>`));
  const ly = 300 + roleLines.length * 30 + 14;
  body += `<g class="${A.a('f', 2.2)}"><rect x="${gx}" y="${ly - 13}" width="14" height="14" rx="3" fill="${t.sq[3]}"/><text x="${gx + 24}" y="${ly}" font-size="18" class="m">${esc(config.location)}  ·  github.com/${esc(config.username)}</text></g>`;
  return svg({ w: W, h: 420, title: `${config.name}: ${config.role}`, body, css: A.css() + css }, t);
}

async function about(t) {
  const A = anim();
  const n = config.about.length, step = 56, y0 = 104;
  let body = heading(t, 'about') + `<text x="${W - 32}" y="46" font-size="16" text-anchor="end" class="m">$ git log --graph</text>`;
  const len = (n - 1) * step;
  body += `<line x1="56" y1="${y0 - 6}" x2="56" y2="${y0 - 6 + len}" stroke="${t.sq[2]}" stroke-width="3" class="branch" stroke-dasharray="${len}"/>`;
  config.about.forEach((c, i) => {
    const y = y0 + i * step, d = 0.3 + i * 0.45;
    const hash = createHash('sha1').update(c.message + c.date).digest('hex').slice(0, 7);
    body += `<rect class="${A.a('p', d)}" x="49" y="${y - 13}" width="14" height="14" rx="3" fill="${t.sq[i === 0 ? 4 : 3]}"/>` +
      `<text class="${A.a('f', d + 0.1)}" x="84" y="${y}" font-size="18"><tspan class="b" fill="${t.sq[3]}">${hash}</tspan>` +
      (i === 0 ? `<tspan class="b" fill="${t.sq[4]}"> (HEAD -&gt; main)</tspan>` : '') + `<tspan> ${esc(c.message)}</tspan></text>` +
      `<text class="${A.a('f', d + 0.2)} m" x="${W - 32}" y="${y}" font-size="16" text-anchor="end">${esc(c.date)}</text>`;
  });
  const css = `.branch{animation:draw ${T}s ease-out infinite}@keyframes draw{0%{stroke-dashoffset:${len}}22%{stroke-dashoffset:0}90%{stroke-dashoffset:0;opacity:1}95%,100%{stroke-dashoffset:0;opacity:0}}`;
  return svg({ w: W, h: y0 + len + 44, title: 'About: ' + config.about.map((c) => c.message).join('; '), body, css: A.css() + css }, t);
}

async function stack(t) {
  const A = anim();
  const per = 8, gap = 16, tile = (W - 64 - gap * (per - 1)) / per, y0 = 72;
  let body = heading(t, 'stack');
  config.stack.forEach((s, i) => {
    const x = 32 + (i % per) * (tile + gap), y = y0 + Math.floor(i / per) * (tile + gap);
    body += `<g class="${A.a('x', 0.2 + i * 0.12)}"><rect x="${x}" y="${y}" width="${tile}" height="${tile}" rx="12" fill="${t.sq[0]}" stroke="${t.border}"/>` +
      icon(s.icon, x + tile / 2 - 22, y + 26, 44, t.text) +
      `<text x="${x + tile / 2}" y="${y + tile - 22}" font-size="15" text-anchor="middle">${esc(s.name)}</text></g>`;
  });
  const rows = Math.ceil(config.stack.length / per);
  return svg({ w: W, h: y0 + rows * (tile + gap) + 16, title: 'Stack: ' + config.stack.map((s) => s.name).join(', '), body, css: A.css() }, t);
}

async function stats(t) {
  const A = anim();
  const items = [['commits (1y)', data.stats.commits], ['PRs', data.stats.prs], ['issues', data.stats.issues], ['stars', data.stats.stars], ['repos', data.stats.repos]];
  const max = Math.max(...items.map(([, v]) => v), 1);
  let body = heading(t, 'stats') + sampleTag(t, HALF);
  const base = 300, bh = 14, bw = 60;
  items.forEach(([label, v], i) => {
    const cx = 66 + i * 124;
    const blocks = v > 0 ? Math.max(1, Math.round((Math.log10(v + 1) / Math.log10(max + 1)) * 10)) : 0; // log scale keeps small numbers visible
    for (let j = 0; j < blocks; j++) {
      body += `<rect class="${A.a('d', 0.3 + i * 0.3 + j * 0.08)}" x="${cx - bw / 2}" y="${base - (j + 1) * (bh + 4)}" width="${bw}" height="${bh}" rx="3" fill="${t.sq[j === blocks - 1 ? 4 : 3]}"/>`;
    }
    const top = base - blocks * (bh + 4);
    body += `<text class="${A.a('f', 0.4 + i * 0.3 + blocks * 0.08)} b" x="${cx}" y="${top - 12}" font-size="24" text-anchor="middle">${v.toLocaleString('en-GB')}</text>` +
      `<text x="${cx}" y="${base + 30}" font-size="14" text-anchor="middle" class="m">${label}</text>`;
  });
  return svg({ w: HALF, h: 360, title: 'GitHub stats: ' + items.map(([l, v]) => `${v} ${l}`).join(', '), body, css: A.css() }, t);
}

async function languages(t) {
  const A = anim();
  const entries = Object.entries(data.languages).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((n, [, v]) => n + v, 0) || 1;
  let langs = entries.slice(0, 5);
  const rest = entries.slice(5).reduce((n, [, v]) => n + v, 0);
  if (rest) langs.push(['Other', rest]);
  // largest-remainder rounding so the squares add up to exactly 100
  const raw = langs.map(([, v]) => (v / total) * 100);
  const pct = raw.map(Math.floor);
  raw.map((v, i) => [v - pct[i], i]).sort((a, b) => b[0] - a[0]).slice(0, 100 - pct.reduce((a, b) => a + b, 0)).forEach(([, i]) => pct[i]++);
  const colours = [t.sq[4], t.sq[3], t.sq[2], t.sq[1], t.muted, t.border];
  let body = heading(t, 'languages') + sampleTag(t, HALF);
  let k = 0;
  pct.forEach((p, li) => {
    for (let j = 0; j < p; j++, k++) {
      body += `<rect class="${A.a('p', 0.3 + k * 0.025)}" x="${32 + (k % 10) * 27}" y="${72 + Math.floor(k / 10) * 27}" width="23" height="23" rx="4" fill="${colours[li]}"/>`;
    }
  });
  langs.forEach(([name], i) => {
    const y = 96 + i * 36;
    body += `<g class="${A.a('f', 0.6 + i * 0.25)}"><rect x="340" y="${y - 14}" width="16" height="16" rx="3" fill="${colours[i]}"/>` +
      `<text x="366" y="${y}" font-size="16">${esc(name.slice(0, 16))}</text><text x="${HALF - 32}" y="${y}" font-size="16" text-anchor="end" class="m">${pct[i]}%</text></g>`;
  });
  return svg({ w: HALF, h: 360, title: 'Languages: ' + langs.map(([n], i) => `${n} ${pct[i]}%`).join(', '), body, css: A.css() }, t);
}

async function streak(t) {
  const A = anim();
  const cal = data.calendar.slice(-371);
  const first = new Date(cal[0].date + 'T00:00:00Z').getUTCDay();
  const counts = cal.map((d) => d.count).filter((c) => c > 0).sort((a, b) => a - b);
  const q = (p) => counts[Math.floor(p * (counts.length - 1))] ?? 1;
  const level = (c) => (c === 0 ? 0 : c <= q(0.25) ? 1 : c <= q(0.5) ? 2 : c <= q(0.75) ? 3 : 4);
  const s = streaks(cal);
  const pos = (i) => { const k = i + first; return [40 + Math.floor(k / 7) * 18, 76 + (k % 7) * 18]; };
  let body = heading(t, 'contributions') + sampleTag(t, W);
  let lastMonth = -1;
  cal.forEach((d, i) => {
    const [x, y] = pos(i);
    const m = new Date(d.date + 'T00:00:00Z').getUTCMonth();
    if (y === 76 && m !== lastMonth && x < 960) {
      body += `<text x="${x}" y="68" font-size="12" class="m">${new Date(d.date + 'T00:00:00Z').toLocaleString('en-GB', { month: 'short', timeZone: 'UTC' })}</text>`;
      lastMonth = m;
    }
    body += `<rect class="${A.a('f', 0.1 + (x - 40) / 18 * 0.02)}" x="${x}" y="${y}" width="15" height="15" rx="3" fill="${t.sq[level(d.count)]}"/>`;
  });
  if (s.best.len) {
    const step = Math.min(0.12, 2.6 / s.best.len);
    for (let i = s.best.start; i <= s.best.end; i++) {
      const [x, y] = pos(i);
      body += `<rect class="${A.a('p', 1.4 + (i - s.best.start) * step)}" x="${x - 1}" y="${y - 1}" width="17" height="17" rx="4" fill="${t.sq[4]}" stroke="${t.text}" stroke-width="1.2"/>`;
    }
  }
  const days = (n) => `${n} day${n === 1 ? '' : 's'}`;
  const range = (r) => (r.len ? `${fmtDate(cal[r.start].date)} – ${fmtDate(cal[r.end].date)}` : 'no active streak');
  const blocks = [['total contributions', s.total.toLocaleString('en-GB'), `${fmtDate(cal[0].date)} – now`], ['current streak', days(s.current.len), range(s.current)], ['longest streak', days(s.best.len), range(s.best)]];
  blocks.forEach(([label, value, sub], i) => {
    const y = 92 + i * 64;
    body += `<g class="${A.a('f', 0.8 + i * 0.3)}"><text x="1010" y="${y - 22}" font-size="13" class="m">${label}</text><text x="1010" y="${y + 4}" font-size="24" class="b"${i === 2 ? ` fill="${t.sq[4]}"` : ''}>${esc(value)}</text><text x="1010" y="${y + 22}" font-size="12" class="m">${esc(sub)}</text></g>`;
  });
  return svg({ w: W, h: 262, title: `Contributions: ${s.total} in the last year, longest streak ${s.best.len} days, current streak ${s.current.len} days`, body, css: A.css() }, t);
}

async function projectsHeading(t) {
  const body = heading(t, 'projects', 32, 50) + `<text x="${W - 32}" y="50" font-size="16" text-anchor="end" class="m">click a card to open the repo</text>`;
  return svg({ w: W, h: 80, title: 'Projects', body }, t);
}

const LANG_COLOURS = { JavaScript: '#f1e05a', Python: '#3572A5', TypeScript: '#3178c6', HTML: '#e34c26', 'Jupyter Notebook': '#DA5B0B' };

async function project(t, p) {
  const A = anim();
  let body = `<g class="${A.a('p', 0.2)}">` + [0, 1, 2, 3].map((k) => `<rect x="${32 + (k % 2) * 11}" y="${30 + Math.floor(k / 2) * 11}" width="9" height="9" rx="2" fill="${t.sq[k === 3 ? 4 : 3]}"/>`).join('') + '</g>' +
    `<text class="${A.a('f', 0.35)} b" x="66" y="48" font-size="21">${esc(p.name)}</text>`;
  wrap(p.description, Math.floor((HALF - 64) / (16 * 0.6))).slice(0, 3).forEach((l, i) => (body += `<text class="${A.a('f', 0.6 + i * 0.15)} m" x="32" y="${92 + i * 25}" font-size="16">${esc(l)}</text>`));
  body += `<g class="${A.a('f', 1.1)}"><circle cx="38" cy="${174}" r="6" fill="${LANG_COLOURS[p.language] ?? t.sq[3]}"/><text x="52" y="179" font-size="14">${esc(p.language)}</text></g>`;
  let x = 52 + textW(p.language, 14) + 22;
  p.tags.forEach((tag, i) => {
    const w = textW(tag, 13) + 22;
    body += `<g class="${A.a('p', 1.3 + i * 0.15)}"><rect x="${x}" y="160" width="${w}" height="26" rx="13" fill="${t.sq[0]}" stroke="${t.border}"/><text x="${x + w / 2}" y="178" font-size="13" text-anchor="middle">${esc(tag)}</text></g>`;
    x += w + 8;
  });
  return svg({ w: HALF, h: 210, title: `${p.name}: ${p.description}`, body, css: A.css() }, t);
}

async function linkButton(t, l) {
  const A = anim();
  const body = `<g class="${A.a('p', 0.3)}">${anyIcon(l, 30, 30, 36, t.sq[4])}</g><text class="${A.a('f', 0.5)} b" x="84" y="56" font-size="22">${esc(l.label)}</text>`;
  return svg({ w: 300, h: 96, title: l.label, body, css: A.css() }, t);
}

async function footer(t) {
  const A = anim();
  let body = `<text class="${A.a('f', 0.2)}" x="32" y="48" font-size="18"><tspan fill="${t.sq[3]}" class="b">$</tspan> git push origin main</text>` +
    `<text class="${A.a('f', 0.6)} m" x="32" y="84" font-size="16">Writing objects:</text>`;
  const n = 40;
  for (let i = 0; i < n; i++) body += `<rect class="${A.a('p', 0.8 + i * 0.05)}" x="${210 + i * 20}" y="70" width="16" height="16" rx="3" fill="${t.sq[i === n - 1 ? 4 : 3]}"/>`;
  body += `<text class="${A.a('f', 2.9)} m" x="${210 + n * 20 + 12}" y="84" font-size="16">100%</text>` +
    `<text class="${A.a('f', 3.3)} b" x="32" y="124" font-size="18" fill="${t.sq[4]}">Everything up-to-date</text>`;
  return svg({ w: W, h: 160, title: 'git push origin main: Everything up-to-date', body, css: A.css() }, t);
}

// ---------- write ----------
await rm(CARDS, { recursive: true, force: true });
await mkdir(CARDS, { recursive: true });
const photo = await photoGrid();
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-');
const jobs = [
  ['header', (t, m) => header(t, m, photo)], ['about', about], ['stack', stack], ['stats', stats], ['languages', languages],
  ['streak', streak], ['projects', projectsHeading],
  ...config.projects.map((p) => [`project-${slug(p.name)}`, (t) => project(t, p)]),
  ...config.links.map((l) => [`link-${slug(l.label)}`, (t) => linkButton(t, l)]),
  ['footer', footer],
];
for (const [name, fn] of jobs) for (const mode of ['light', 'dark']) {
  const out = await fn(THEMES[mode], mode);
  await sharp(Buffer.from(out)).png().toBuffer(); // throws if the SVG isn't valid
  await writeFile(new URL(`${name}-${mode}.svg`, CARDS), out);
}

// README: <picture> switches light/dark; preview uses fixed modes.
const pic = (name, alt, width, mode) => {
  const p = `profile/cards/${name}`;
  if (mode) return `<img src="${p}-${mode}.svg" width="${width}" alt="${esc(alt)}">`;
  return `<picture><source media="(prefers-color-scheme: dark)" srcset="${p}-dark.svg"><img src="${p}-light.svg" width="${width}" alt="${esc(alt)}"></picture>`;
};
const link = (url, inner) => `<a href="${esc(url)}">${inner}</a>`;
const page = (mode) => [
  pic('header', `${config.name}: ${config.role}, ${config.location}`, '100%', mode),
  pic('about', 'About: ' + config.about.map((c) => `${c.message} (${c.date})`).join('; '), '100%', mode),
  pic('stack', 'Stack: ' + config.stack.map((s) => s.name).join(', '), '100%', mode),
  `<p>${pic('stats', 'GitHub stats: commits, pull requests, issues, stars and repos', '49%', mode)} ${pic('languages', 'Languages used across my repos', '49%', mode)}</p>`,
  pic('streak', 'Contribution graph for the past year with the longest streak highlighted', '100%', mode),
  pic('projects', 'Projects', '100%', mode),
  `<p>${config.projects.map((p) => link(p.url, pic(`project-${slug(p.name)}`, `${p.name}: ${p.description}`, '49%', mode))).join(' ')}</p>`,
  `<p>${config.links.map((l) => link(l.url, pic(`link-${slug(l.label)}`, l.label, '23%', mode))).join(' ')}</p>`,
  pic('footer', 'git push origin main: Everything up-to-date', '100%', mode),
].join('\n\n');

await writeFile(new URL('README.md', ROOT), page() + '\n');
const col = (mode, bg) => `<section style="background:${bg};width:846px;padding:16px;box-sizing:content-box"><h2 style="color:${mode === 'dark' ? '#e6edf3' : '#1f2328'};font:600 16px system-ui">${mode}</h2>${page(mode).replace(/<p>/g, '<p style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px 0">').replace(/\n\n/g, '<br>')}</section>`;
await writeFile(new URL('preview.html', DIR), `<!doctype html><meta charset="utf-8"><title>Profile preview</title><base href="../"><style>a{display:contents}</style><body style="margin:0;display:flex;gap:24px;flex-wrap:wrap;background:#888">${col('light', '#ffffff')}${col('dark', '#0d1117')}</body>`);
console.log(`Rendered ${jobs.length * 2} cards${SAMPLE ? ' with sample data' : ''}; README.md and profile/preview.html written.`);
