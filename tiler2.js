// Genera tiles MVT de líneas recortando cada shape por tile (no se descarta ninguna).
// Salida: tiles/lines/{z}/{x}/{y}.pbf
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const vtpbf = require("vt-pbf");

const D = path.join(__dirname, "data", "csv");
const OUT = path.join(__dirname, "tiles");
const ZMIN = 6, ZMAX = 14, EXT = 4096;
const MAX_TILES_Z13 = 64; // a z>=13, shapes que abarcan más de 64 tiles: solo en z<=12

function csvLine(line) {
  const out = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; }
      else cur += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { out.push(cur); cur = ""; }
    else cur += ch;
  }
  out.push(cur);
  return out;
}

function lonLatToTile(lon, lat, z) {
  const n = 2 ** z;
  const x = ((lon + 180) / 360) * n;
  const lr = (lat * Math.PI) / 180;
  const y = ((1 - Math.log(Math.tan(lr) + 1 / Math.cos(lr)) / Math.PI) / 2) * n;
  return [x, y];
}

function escribir(capa, z, tx, ty, buf) {
  const dir = path.join(OUT, capa, String(z), String(tx));
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${ty}.pbf`), buf);
}

function perp(p, a, b) {
  const [x, y] = p, [x1, y1] = a, [x2, y2] = b;
  const dx = x2 - x1, dy = y2 - y1;
  if (dx === 0 && dy === 0) return Math.hypot(x - x1, y - y1);
  const t = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy);
  const cx = x1 + Math.max(0, Math.min(1, t)) * dx, cy = y1 + Math.max(0, Math.min(1, t)) * dy;
  return Math.hypot(x - cx, y - cy);
}
function dp(pts, tol) {
  if (pts.length <= 2) return pts;
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let idx = -1, maxd = 0;
    for (let i = a + 1; i < b; i++) {
      const d = perp(pts[i], pts[a], pts[b]);
      if (d > maxd) { maxd = d; idx = i; }
    }
    if (idx > 0 && maxd > tol) { keep[idx] = 1; stack.push([a, idx], [idx, b]); }
  }
  return pts.filter((_, i) => keep[i]);
}

// Liang-Barsky: recorta el segmento a.b a la caja [xmin,xmax]x[ymin,ymax]
function clipSeg(a, b, xmin, ymin, xmax, ymax) {
  let t0 = 0, t1 = 1;
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const p = [-dx, dx, -dy, dy];
  const q = [a[0] - xmin, xmax - a[0], a[1] - ymin, ymax - a[1]];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) { if (q[i] < 0) return null; continue; }
    const r = q[i] / p[i];
    if (p[i] < 0) { if (r > t1) return null; if (r > t0) t0 = r; }
    else { if (r < t0) return null; if (r < t1) t1 = r; }
  }
  return [[a[0] + t0 * dx, a[1] + t0 * dy], [a[0] + t1 * dx, a[1] + t1 * dy]];
}

// Devuelve una o varias polilíneas recortadas a la caja
function clipLine(pts, xmin, ymin, xmax, ymax) {
  const out = [];
  let cur = null;
  const eq = (u, v) => Math.abs(u[0] - v[0]) < 1e-9 && Math.abs(u[1] - v[1]) < 1e-9;
  for (let i = 0; i < pts.length - 1; i++) {
    const seg = clipSeg(pts[i], pts[i + 1], xmin, ymin, xmax, ymax);
    if (!seg) {
      if (cur && cur.length > 1) out.push(cur);
      cur = null;
      continue;
    }
    const [s0, s1] = seg;
    if (cur && eq(cur[cur.length - 1], s0)) cur.push(s1);
    else {
      if (cur && cur.length > 1) out.push(cur);
      cur = [s0, s1];
    }
  }
  if (cur && cur.length > 1) out.push(cur);
  return out;
}

async function lines() {
  const rutas = new Map();
  let rl = readline.createInterface({ input: fs.createReadStream(path.join(D, "routes.csv")), crlfDelay: Infinity });
  let first = true;
  for await (const line of rl) {
    if (first) { first = false; continue; }
    const p = csvLine(line);
    rutas.set(p[5] + ":" + p[0], { tipo: p[3], color: p[4], short: p[1], op: p[7] || "", rid: p[0] });
  }
  const s2r = new Map();
  rl = readline.createInterface({ input: fs.createReadStream(path.join(D, "route_shapes.csv")), crlfDelay: Infinity });
  first = true;
  for await (const line of rl) {
    if (first) { first = false; continue; }
    const p = csvLine(line);
    s2r.set(p[2] + ":" + p[1], p[0]);
  }
  console.log("rutas", rutas.size, "shape->route", s2r.size);

  for (let z = ZMIN; z <= ZMAX; z++) {
    const tol = z <= 7 ? 0.02 : z <= 9 ? 0.005 : z <= 11 ? 0.0015 : z <= 13 ? 0.0004 : 0.00012;
    const tiles = new Map();
    let n = 0, saltados = 0, recortes = 0;
    const rl2 = readline.createInterface({ input: fs.createReadStream(path.join(D, "shapes.geojsonl")), crlfDelay: Infinity });
    for await (const line of rl2) {
      if (!line.trim()) continue;
      let g;
      try { g = JSON.parse(line); } catch { continue; }
      const coords = g.geometry && g.geometry.coordinates;
      if (!coords || coords.length < 2) continue;
      const c = dp(coords, tol);
      if (c.length < 2) continue;
      const cid = g.properties.conjunto, sid = g.properties.shape_id;
      const rid = s2r.get(cid + ":" + sid);
      const meta = rid ? rutas.get(cid + ":" + rid) : null;
      const props = { tipo: meta ? meta.tipo : "", color: meta ? meta.color : "", short: meta ? meta.short : "",
        op: meta ? meta.op : "", cid: cid, rid: meta ? meta.rid : "" };

      const proj = c.map(([lon, lat]) => lonLatToTile(lon, lat, z));
      let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity;
      for (const [fx, fy] of proj) {
        if (fx < minx) minx = fx; if (fx > maxx) maxx = fx;
        if (fy < miny) miny = fy; if (fy > maxy) maxy = fy;
      }
      const tx0 = Math.floor(minx), tx1 = Math.floor(maxx), ty0 = Math.floor(miny), ty1 = Math.floor(maxy);
      const ntiles = (tx1 - tx0 + 1) * (ty1 - ty0 + 1);
      if (z >= 13 && ntiles > MAX_TILES_Z13) { saltados++; continue; }

      for (let tx = tx0; tx <= tx1; tx++) {
        for (let ty = ty0; ty <= ty1; ty++) {
          const partes = clipLine(proj, tx, ty, tx + 1, ty + 1);
          if (!partes.length) continue;
          const k = tx + "/" + ty;
          let arr = tiles.get(k);
          if (!arr) { arr = []; tiles.set(k, arr); }
          for (const parte of partes) {
            const geom = parte.map(([fx, fy]) => [Math.round((fx - tx) * EXT), Math.round((fy - ty) * EXT)]);
            if (geom.length < 2) continue;
            arr.push({ geometry: [geom], tags: props, type: 2 });
            recortes++;
          }
        }
      }
      n++;
    }
    let bytes = 0, nf = 0;
    for (const [k, featsTile] of tiles) {
      const [tx, ty] = k.split("/").map(Number);
      nf += featsTile.length;
      const buf = vtpbf.fromGeojsonVt({ lines: { features: featsTile } }, { extent: EXT, version: 2 });
      escribir("lines", z, tx, ty, buf);
      bytes += buf.length;
    }
    console.log(`lines z${z}: shapes=${n} saltados=${saltados} features=${nf} tiles=${tiles.size} MB=${(bytes / 1048576).toFixed(1)}`);
  }
}

lines();
