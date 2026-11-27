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


def horarios_feed(z, cid, buscar):
    """Horarios por parada y por linea, en tres perfiles: laborable, sabado y domingo/festivo.

    Estrategia de memoria: no se guardan listas de tiempos (60 M de filas no caben), solo
    contador, primera y ultima hora por (parada, linea, perfil); el intervalo se deduce.
    Salida:
      horarios/<cid>.json  {parada: [[linea, modo, [perfil0, perfil1, perfil2]], ...]}
      lineas/<cid>.json    {route_id: [linea, modo, operador, [paradas en orden]]}
    """
    import collections
    try:
        trips = {}
        t = buscar(z, "trips.txt")
        if not t:
            return 0
        for r in iter_csv(z, t):
            trips[r.get("trip_id")] = (r.get("route_id"), r.get("service_id"))

        # perfil por servicio: 0 laborable, 1 sabado, 2 domingo; los festivos van con el domingo
        act = {}
        c = buscar(z, "calendar.txt")
        if c:
            for r in iter_csv(z, c):
                sid = r.get("service_id")
                # un mismo servicio puede correr varios dias: se marca en TODOS los perfiles
                perf = []
                if any(r.get(d) == "1" for d in ("monday", "tuesday", "wednesday", "thursday", "friday")):
                    perf.append(0)
                if r.get("saturday") == "1":
                    perf.append(1)
                if r.get("sunday") == "1":
                    perf.append(2)
                if perf:
                    act[sid] = perf
        cd = buscar(z, "calendar_dates.txt")
        if cd:
            for r in iter_csv(z, cd):
                sid, tip = r.get("service_id"), r.get("exception_type")
                try:
                    import datetime
                    f = datetime.date(int(r["date"][:4]), int(r["date"][4:6]), int(r["date"][6:8]))
                    wd = f.weekday()
                except Exception:
                    wd = 0
                if tip == "1":
                    act[sid] = [2] if wd >= 6 else [0]
                # type 2 quita el servicio solo en esa fecha (un festivo suelto): no se aplica
                # al perfil tipico, o cualquier dia eliminado vaciaria el perfil entero
        # servicios que no declaran ningun dia ni aparecen en calendar_dates: se consideran diarios
        for sid in set(x[1] for x in trips.values() if x[1]):
            if sid not in act:
                act[sid] = [0, 1, 2]

        rutas = {}
        rr = buscar(z, "routes.txt")
        if rr:
            for r in iter_csv(z, rr):
                try:
                    rt = int(r.get("route_type") or 3)
                except (TypeError, ValueError):
                    rt = -1  # algunos feeds publican el modo como texto ("TransporteAereo")
                rutas[r.get("route_id")] = ((r.get("route_short_name") or r.get("route_long_name") or "")[:16], rt)

        def h2m(x):
            try:
                q = x.split(":")
                return int(q[0]) * 60 + int(q[1])
            except (ValueError, IndexError, AttributeError):
                return None

        freqs = {}
        ff = buscar(z, "frequencies.txt")
        if ff:
            for r in iter_csv(z, ff):
                tid = r.get("trip_id")
                a, b = h2m(r.get("start_time", "")), h2m(r.get("end_time", ""))
                try:
                    hw = int(r.get("headway_secs") or 0) // 60
                except ValueError:
                    hw = 0
                if tid and a is not None and b is not None and b > a and hw > 0:
                    freqs.setdefault(tid, []).append((a, b, hw))

        # [n, min, max] por (parada, linea, perfil)
        acc = collections.defaultdict(dict)

        def marca(sid, rid, perfil, a, b, n=1):
            cel = acc[sid].get(rid)
            if cel is None:
                cel = [[0, 9999, -1], [0, 9999, -1], [0, 9999, -1]]
                acc[sid][rid] = cel
            p = cel[perfil]
            p[0] += n
            if a < p[1]:
                p[1] = a
            if b > p[2]:
                p[2] = b

        st = buscar(z, "stop_times.txt")
        if not st:
            return 0
        # paradas en orden de la linea: se conserva el trip mas largo de cada ruta
        orden = {}
        trip_actual, trip_paradas = None, []
        for r in iter_csv(z, st):
            tid = r.get("trip_id")
            if tid != trip_actual:
                if trip_actual and trip_paradas:
                    tr = trips.get(trip_actual)
                    if tr and len(trip_paradas) > len(orden.get(tr[0], (0, []))[1]):
                        orden[tr[0]] = (1, trip_paradas)
                trip_actual, trip_paradas = tid, []
            sid_st = r.get("stop_id")
            if sid_st:
                trip_paradas.append(sid_st)
            tr = trips.get(tid)
            if not tr:
                continue
            perfiles = act.get(tr[1])
            if not perfiles:
                continue
            if tid in freqs:
                for a, b, hw in freqs[tid]:
                    for pf in perfiles:
                        marca(sid_st, tr[0], pf, a, b, max(1, (b - a) // hw))
                continue
            hh = r.get("departure_time") or r.get("arrival_time")
            if not hh:
                continue
            mm = h2m(hh)
            if mm is None or mm >= 1800:  # servicios de madrugada del dia siguiente
                continue
            for pf in perfiles:
                marca(sid_st, tr[0], pf, mm, mm)
        if trip_actual and trip_paradas:
            tr = trips.get(trip_actual)
            if tr and len(trip_paradas) > len(orden.get(tr[0], (0, []))[1]):
                orden[tr[0]] = (1, trip_paradas)

        def fmt(x):
            return "%02d:%02d" % (x // 60, x % 60)

        salida = {}
        for sid, porruta in acc.items():
            lst = []
            for rid, cel in porruta.items():
                perfiles = []
                for (n, mn, mx) in cel:
                    if n == 0 or mx < 0:
                        perfiles.append(None)
                    else:
                        iv = int(round((mx - mn) / (n - 1))) if n > 1 else 0
                        perfiles.append([n, fmt(mn), fmt(mx), iv])
                if any(p for p in perfiles):
                    sh, modo = rutas.get(rid, ("", 3))
                    lst.append([sh, modo, perfiles])
            if lst:
                lst.sort(key=lambda x: -(x[2][0][0] if x[2][0] else 0))
                salida[sid] = lst[:10]

        d = os.path.join(os.path.dirname(D), "horarios")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % cid), "w", encoding="utf-8") as f:
            json.dump(salida, f, ensure_ascii=False, separators=(",", ":"))

        # indice inverso: linea -> paradas en orden
        d2 = os.path.join(os.path.dirname(D), "lineas")
        os.makedirs(d2, exist_ok=True)
        idx = {}
        for rid, (_, paradas) in orden.items():
            if not paradas:
                continue
            sh, modo = rutas.get(rid, ("", 3))
            idx[rid[:40]] = [sh, modo, paradas[:400]]
        with open(os.path.join(d2, "%s.json" % cid), "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
        return len(salida)
    except Exception as e:
        import traceback
        traceback.print_exc()
        print("  horarios fallo:", e, file=sys.stderr)
        return 0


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

    nh = horarios_feed(z, cid, buscar)
    print(f"  horarios paradas={nh}", file=sys.stderr)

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
