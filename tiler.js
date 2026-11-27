// Genera tiles MVT para paradas (agregadas) y líneas (simplificadas) de los GTFS del NAP.
// Salida: tiles/{stops|lines}/{z}/{x}/{y}.pbf
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const vtpbf = require("vt-pbf");

const D = path.join(__dirname, "data", "csv");
const OUT = path.join(__dirname, "tiles");
const ZMIN = 4, ZMAX = 14, EXT = 4096;
const CELL = 64, NC = 64; // 4.096 celdas (8 px)
const CELL_BAJO = 128, NC_BAJO = 32; // a z<=8, celdas de 16 px: 4x menos puntos que pintar
const AGG_HASTA = 11;

// Parser CSV mínimo (comillas dobles, comas y saltos dentro de campo)
function csvLine(line) {
  const out = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"') {
        if (line[i + 1] === '"') { cur += '"'; i++; } else q = false;
      } else cur += ch;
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

const counts = {};
function escribir(capa, z, tx, ty, buf) {
  const dir = path.join(OUT, capa, String(z), String(tx));
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${ty}.pbf`), buf);
  counts[capa + z] = (counts[capa + z] || 0) + 1;
}

// ---------- PARADAS ----------
async function stops() {
  const filas = [];
  const rl = readline.createInterface({ input: fs.createReadStream(path.join(D, "stops.csv")), crlfDelay: Infinity });
  let first = true;
  for await (const line of rl) {
    if (first) { first = false; continue; }
    const p = csvLine(line);
    if (p.length < 6) continue;
    const lat = +p[2], lon = +p[3];
    if (!isFinite(lat) || !isFinite(lon)) continue;
    filas.push({ lon, lat, nombre: p[1], tipo: p[5], operador: p[6] || "", id: p[0], cid: p[4] });
  }
  console.log("paradas leidas", filas.length);

  for (let z = ZMIN; z <= ZMAX; z++) {
    const tiles = new Map();
    for (const f of filas) {
      const [fx, fy] = lonLatToTile(f.lon, f.lat, z);
      const tx = Math.floor(fx), ty = Math.floor(fy);
      const k = tx + "/" + ty;
      let m = tiles.get(k);
      if (!m) { m = new Map(); tiles.set(k, m); }
      let ck, val;
      if (z <= AGG_HASTA) {
        const px = Math.floor((fx - tx) * EXT), py = Math.floor((fy - ty) * EXT);
        const cell = z <= 8 ? CELL_BAJO : CELL, nc = z <= 8 ? NC_BAJO : NC;
        ck = Math.floor(py / cell) * nc + Math.floor(px / cell);
        val = m.get(ck);
        if (!val) { val = { n: 0, tipos: {} }; m.set(ck, val); }
      } else {
        ck = f.nombre + "|" + f.lat + "|" + f.lon + "|" + f.tipo + "|" + f.operador;
        val = m.get(ck);
        if (!val) { val = { n: 0, tipos: {}, f }; m.set(ck, val); }
      }
      val.n++;
      val.tipos[f.tipo] = (val.tipos[f.tipo] || 0) + 1;
    }
    let bytes = 0;
    for (const [k, m] of tiles) {
      const [tx, ty] = k.split("/").map(Number);
      const feats = [];
      for (const [ck, v] of m) {
        const tipo = Object.entries(v.tipos).sort((a, b) => b[1] - a[1])[0][0];
        if (z <= AGG_HASTA) {
          const cell = z <= 8 ? CELL_BAJO : CELL, nc = z <= 8 ? NC_BAJO : NC;
          const x = (ck % nc) * cell + cell / 2, y = Math.floor(ck / nc) * cell + cell / 2;
          feats.push({ geometry: [[x, y]], tags: { n: v.n, tipo }, type: 1 });
        } else {
          const [fx, fy] = lonLatToTile(v.f.lon, v.f.lat, z);
          feats.push({ geometry: [[Math.round((fx - tx) * EXT), Math.round((fy - ty) * EXT)]],
            tags: { n: v.n, tipo, nombre: v.f.nombre, op: v.f.operador, id: v.f.id, cid: v.f.cid }, type: 1 });
        }
      }
      const buf = vtpbf.fromGeojsonVt({ stops: { features: feats } }, { extent: EXT, version: 2 });
      escribir("stops", z, tx, ty, buf);
      bytes += buf.length;
    }
    console.log(`stops z${z}: tiles=${tiles.size} MB=${(bytes / 1048576).toFixed(1)}`);
  }
}

// ---------- LÍNEAS ----------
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

async function lines() {
  const rutas = new Map();
  let rl = readline.createInterface({ input: fs.createReadStream(path.join(D, "routes.csv")), crlfDelay: Infinity });
  let first = true;
  for await (const line of rl) {
    if (first) { first = false; continue; }
    const p = csvLine(line);
    rutas.set(p[5] + ":" + p[0], { tipo: p[3], color: p[4], short: p[1], op: p[7] || "" });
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

  // Una pasada por zoom: memoria acotada a los tiles de ese zoom.
  for (let z = 6; z <= ZMAX; z++) {
    const tol = z <= 7 ? 0.02 : z <= 9 ? 0.005 : z <= 11 ? 0.0015 : z <= 13 ? 0.0004 : 0.00012;
    const tiles = new Map();
    let n = 0, descartados = 0;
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
      const props = { tipo: meta ? meta.tipo : "", color: meta ? meta.color : "", short: meta ? meta.short : "", op: meta ? meta.op : "" };
      const proj = c.map(([lon, lat]) => lonLatToTile(lon, lat, z));
      let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity;
      for (const [fx, fy] of proj) {
        if (fx < minx) minx = fx; if (fx > maxx) maxx = fx;
        if (fy < miny) miny = fy; if (fy > maxy) maxy = fy;
      }
      if (maxx - minx > 2 || maxy - miny > 2) { descartados++; continue; }
      for (let tx = Math.floor(minx); tx <= Math.floor(maxx); tx++) {
        for (let ty = Math.floor(miny); ty <= Math.floor(maxy); ty++) {
          const geom = proj.map(([fx, fy]) => [Math.round((fx - tx) * EXT), Math.round((fy - ty) * EXT)]);
          if (!geom.some(([x, y]) => x >= 0 && x <= EXT && y >= 0 && y <= EXT)) continue;
          const k = tx + "/" + ty;
          let arr = tiles.get(k);
          if (!arr) { arr = []; tiles.set(k, arr); }
          arr.push({ geometry: [geom], tags: { tipo: meta ? meta.tipo : "", color: meta ? meta.color : "", short: meta ? meta.short : "", op: meta ? meta.op : "" }, type: 2 });
        }
      }
      n++;
    }
    let bytes = 0;
    for (const [k, featsTile] of tiles) {
      const [tx, ty] = k.split("/").map(Number);
      const buf = vtpbf.fromGeojsonVt({ lines: { features: featsTile } }, { extent: EXT, version: 2 });
      escribir("lines", z, tx, ty, buf);
      bytes += buf.length;
    }
    console.log(`lines z${z}: shapes=${n} descartados=${descartados} tiles=${tiles.size} MB=${(bytes / 1048576).toFixed(1)}`);
  }
}

(async () => {
  const que = process.argv[2] || "todo";
  if (que === "stops" || que === "todo") await stops();
  if (que === "lines" || que === "todo") await lines();
})();
