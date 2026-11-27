// Resume líneas por modo y operador leyendo los tiles de z6-z8 del PMTiles.
import { PMTiles } from "pmtiles";
import { VectorTile } from "@mapbox/vector-tile";
import Pbf from "pbf";
import fs from "fs";

const p = new PMTiles("http://127.0.0.1:8100/lines.pmtiles");
const h = await p.getHeader();
console.log("zooms", h.minZoom, h.maxZoom);

function lonLatToTile(lon, lat, z) {
  const n = 2 ** z;
  const x = ((lon + 180) / 360) * n;
  const lr = (lat * Math.PI) / 180;
  const y = ((1 - Math.log(Math.tan(lr) + 1 / Math.cos(lr)) / Math.PI) / 2) * n;
  return [Math.floor(x), Math.floor(y)];
}

const [x0, y0] = lonLatToTile(-10, 44.5, 6);
const [x1, y1] = lonLatToTile(5, 34.5, 6);
const vistos = new Map(); // op|short|tipo -> {op, short, tipo}
let tiles = 0;
for (let x = x0; x <= x1; x++) {
  for (let y = y0; y <= y1; y++) {
    let t;
    try { t = await p.getZxy(6, x, y); } catch { continue; }
    if (!t) continue;
    tiles++;
    const vt = new VectorTile(new Pbf(new Uint8Array(t.data)));
    const l = vt.layers.lines;
    if (!l) continue;
    for (let i = 0; i < l.length; i++) {
      const pr = l.feature(i).properties;
      const k = (pr.op || "") + "|" + (pr.short || "") + "|" + (pr.tipo || "");
      if (!vistos.has(k)) vistos.set(k, { op: pr.op || "", short: pr.short || "", tipo: pr.tipo || "" });
    }
  }
}
console.log("tiles", tiles, "lineas unicas", vistos.size);

const modos = {};
const ops = {};
for (const v of vistos.values()) {
  modos[v.tipo || "?"] = (modos[v.tipo || "?"] || 0) + 1;
  ops[v.op || "(sin operador)"] = (ops[v.op || "(sin operador)"] || 0) + 1;
}
fs.writeFileSync("modos.json", JSON.stringify(modos, null, 1));
fs.writeFileSync("operadores.json", JSON.stringify(ops, null, 1));
console.log("modos", modos);
console.log("operadores", Object.keys(ops).length, Object.entries(ops).sort((a, b) => b[1] - a[1]).slice(0, 8));
