#!/usr/bin/env python3
"""Descarga los GTFS del NAP y extrae paradas, rutas y shapes (memoria acotada).

Reanudable: guarda data/estado.json. Borra cada ZIP tras extraerlo.
Uso: python3 pipeline.py [--max N]
"""
import csv, io, json, os, subprocess, sys, time, zipfile, urllib.request

BASE = "https://nap.transportes.gob.es/api/v2/fichero/{}/descarga"
KEY = open(os.path.expanduser("~/.hermes/nap.key")).read().strip()
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TMP = os.path.join(D, "tmp")
OUT = os.path.join(D, "csv")
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

EST = os.path.join(D, "estado.json")
estado = json.load(open(EST)) if os.path.exists(EST) else {"hechos": [], "fallos": {}}


def guardar():
    json.dump(estado, open(EST, "w"))


def get_json(url):
    req = urllib.request.Request(url, headers={"ApiKey": KEY, "accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def descargar(fid, dst):
    j = get_json(BASE.format(fid))
    enlace = j["data"]["enlaceDescarga"]
    if enlace.startswith("fichero/") or enlace.startswith("/"):
        enlace = "https://nap.transportes.gob.es/api/" + enlace.lstrip("/")
    req = urllib.request.Request(enlace, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dst, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    return os.path.getsize(dst)


def buscar(z, base):
    for x in z.namelist():
        if x == base or x.endswith("/" + base):
            return x
    return None


def iter_csv(z, nombre):
    """Generador de dicts, sin cargar el fichero en memoria."""
    if not nombre:
        return
    with z.open(nombre) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace"))


class Appender:
    def __init__(self, nombre, campos):
        self.p = os.path.join(OUT, nombre)
        nuevo = not os.path.exists(self.p)
        self.f = open(self.p, "a", newline="", encoding="utf-8")
        self.w = csv.DictWriter(self.f, fieldnames=campos, extrasaction="ignore")
        if nuevo:
            self.w.writeheader()

    def write(self, fila):
        self.w.writerow(fila)

    def close(self):
        self.f.close()


def procesar(zip_path, meta):
    z = zipfile.ZipFile(zip_path)
    cid, nom, tipo = meta["conjunto"], meta["nombre"], meta["tipo"]

    operador = nom[:80]
    for a in iter_csv(z, buscar(z, "agency.txt")):
        operador = (a.get("agency_name") or nom).strip()[:80]
        break

    stops = Appender("stops.csv", ["stop_id", "nombre", "lat", "lon", "conjunto", "tipo", "operador"])
    ns = 0
    for s in iter_csv(z, buscar(z, "stops.txt")):
        try:
            lat, lon = float(s["stop_lat"]), float(s["stop_lon"])
        except (KeyError, ValueError, TypeError):
            continue
        if not (-10.5 < lon < 5.0 and 34.0 < lat < 44.5):
            continue
        stops.write({"stop_id": (s.get("stop_id") or "")[:40], "nombre": (s.get("stop_name") or "")[:90],
                     "lat": round(lat, 5), "lon": round(lon, 5), "conjunto": cid, "tipo": tipo,
                     "operador": operador})
        ns += 1
    stops.close()

    routes = Appender("routes.csv", ["route_id", "short", "long", "tipo_ruta", "color", "conjunto", "tipo", "operador"])
    nr = 0
    for r in iter_csv(z, buscar(z, "routes.txt")):
        routes.write({"route_id": (r.get("route_id") or "")[:40], "short": (r.get("route_short_name") or "")[:20],
                      "long": (r.get("route_long_name") or "")[:80], "tipo_ruta": r.get("route_type", ""),
                      "color": (r.get("route_color") or "").strip(), "conjunto": cid, "tipo": tipo,
                      "operador": operador})
        nr += 1
    routes.close()

    rs = Appender("route_shapes.csv", ["route_id", "shape_id", "conjunto"])
    vistos = set()
    for t in iter_csv(z, buscar(z, "trips.txt")):
        rid, sid = t.get("route_id"), t.get("shape_id")
        # todas las parejas ruta-shape, no solo la primera: cada ruta tiene variantes
        if rid and sid and (rid, sid) not in vistos:
            vistos.add((rid, sid))
            rs.write({"route_id": rid[:40], "shape_id": sid[:40], "conjunto": cid})
    rs.close()

    # shapes: streaming agrupado por shape_id (GTFS los trae ordenados). Sin sort externo.
    nsh = 0
    sh = buscar(z, "shapes.txt")
    if sh:
        salida = os.path.join(OUT, "shapes.geojsonl")
        actual, pts = None, []

        def volcar(sid, puntos, o):
            if sid and len(puntos) >= 2:
                o.write(json.dumps({"type": "Feature", "properties": {"shape_id": sid, "conjunto": cid},
                                    "geometry": {"type": "LineString", "coordinates": puntos}},
                                   ensure_ascii=False) + "\n")
                return 1
            return 0

        with z.open(sh) as f, open(salida, "a", encoding="utf-8") as o:
            for s in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", errors="replace")):
                sid = (s.get("shape_id") or "")[:40]
                if sid != actual:
                    if volcar(actual, pts, o):
                        nsh += len(pts)
                    actual, pts = sid, []
                try:
                    pts.append([round(float(s["shape_pt_lon"]), 5), round(float(s["shape_pt_lat"]), 5)])
                except (KeyError, ValueError):
                    pass
            if volcar(actual, pts, o):
                nsh += len(pts)

    z.close()
    return ns, nr, nsh


def main():
    maxn = 10**9
    if "--max" in sys.argv:
        maxn = int(sys.argv[sys.argv.index("--max") + 1])
    filas = json.load(open(os.path.join(D, "manifiesto.json")))
    pend = [f for f in filas if f["fichero"] not in estado["hechos"]]
    print(f"pendientes {len(pend)} de {len(filas)}", flush=True)
    t0 = time.time()
    for i, f in enumerate(pend[:maxn], 1):
        zip_path = os.path.join(TMP, f"{f['fichero']}.zip")
        try:
            tam = descargar(f["fichero"], zip_path)
            ns, nr, nsh = procesar(zip_path, f)
            estado["hechos"].append(f["fichero"])
            guardar()
            print(f"[{i}/{len(pend)}] {f['nombre'][:45]} {tam/1048576:.1f}MB "
                  f"paradas={ns} rutas={nr} shape_pts={nsh} t={time.time()-t0:.0f}s", flush=True)
        except Exception as e:
            estado["fallos"][str(f["fichero"])] = f"{type(e).__name__}: {e}"[:200]
            guardar()
            print(f"[{i}/{len(pend)}] FALLO {f['nombre'][:40]}: {type(e).__name__}: {e}", flush=True)
        finally:
            if os.path.exists(zip_path):
                os.remove(zip_path)
    print("FIN", flush=True)


if __name__ == "__main__":
    main()
