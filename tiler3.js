// Genera tiles MVT (formato "aereo") desde aereo.geojson: lineas entre aeropuertos y puntos.
// Los vuelos se dibujan a escala de pais, asi que basta z3..z7. Se acumula por tile en memoria
// y solo se escribe lo que tiene contenido (unas decenas de tiles por zoom, no millones).
const fs = require("fs");
const path = require("path");
const vtpbf = require("vt-pbf");

const BASE = __dirname;
const EXT = 4096;
const ZMIN = 3, ZMAX = 7;

function lon2x(lon, z) { return (lon + 180) / 360 * (1 << z); }
function lat2y(lat, z) {
  const r = lat * Math.PI / 180;
  return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * (1 << z);
}

function geom(type, coords, z, tx, ty) {
  // coords -> espacio del tile, sin recortar (MapLibre recorta)
  const f = (lon, lat) => {
    const px = (lon2x(lon, z) - tx) * EXT;
    const py = (lat2y(lat, z) - ty) * EXT;
    return [Math.max(-8192, Math.min(8192, Math.round(px))),
            Math.max(-8192, Math.min(8192, Math.round(py)))];
  };
  if (type === "Point") {
    return { geometry: [f(coords[0], coords[1])], type: 1 };
  }
  // interpolar para que cada segmento caiga en su tile
  const pts = [];
  for (let i = 0; i < coords.length - 1; i++) {
    const [a, b] = [coords[i], coords[i + 1]];
    const n = 16;
    for (let k = 0; k < n; k++) {
      pts.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]);
    }
  }
  pts.push(coords[coords.length - 1]);
  // vt-pbf exige la geometria ANIDADA por anillos: [[ [x,y], ... ]]. Con la lista plana
  // codifica todo como (0,0) y la linea desaparece sin dar error.
  return { geometry: [pts.map(p => f(p[0], p[1]))], type: 2 };
}

const geo = JSON.parse(fs.readFileSync(path.join(BASE, "aereo.geojson"), "utf8"));

for (let z = ZMIN; z <= ZMAX; z++) {
  const tiles = new Map(); // "x/y" -> features
  let n = 0;
  for (const feat of geo.features) {
    const g = feat.geometry;
    const pts = g.type === "Point" ? [g.coordinates] : g.coordinates;
    const vistos = new Set();
    for (const p of pts) {
      const x = Math.floor(lon2x(p[0], z)), y = Math.floor(lat2y(p[1], z));
      const k = x + "/" + y;
      if (vistos.has(k)) continue;
      vistos.add(k);
      if (!tiles.has(k)) tiles.set(k, []);
      tiles.get(k).push(feat);
      n++;
    }
  }
  const out = path.join(BASE, "tiles", "aereo", String(z));
  fs.rmSync(out, { recursive: true, force: true });
  for (const [k, feats] of tiles) {
    const [x, y] = k.split("/").map(Number);
    const obj = { features: feats.map((f, i) => {
      const r = geom(f.geometry.type, f.geometry.coordinates, z, x, y);
      const props = Object.assign({}, f.properties, { g: r.type === 1 ? "p" : "l" });
      return { geometry: r.geometry, type: r.type, properties: props, id: i + 1 };
    }) };
    const buf = vtpbf.fromGeojsonVt({ aereo: obj });
    const dir = path.join(out, String(x));
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, y + ".pbf"), buf);
  }
  console.log(`z${z}: ${tiles.size} tiles, ${n} colocaciones`);
}
