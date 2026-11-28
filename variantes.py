#!/usr/bin/env python3
"""Genera variantes/<cid>.json: todos los recorridos distintos de cada linea.

Hoy lineas/<cid>.json guarda UN recorrido por ruta (el mas largo). Eso pierde las ramificaciones
-reales- de muchas lineas: el C1 de Cercanias Madrid termina en Chamartin pero tambien va al T4.
Este script baja cada GTFS del NAP, agrupa los viajes por (route_id, secuencia de paradas) y
guarda hasta 8 variantes por ruta, ordenadas por numero de viajes.

Formato: {route_id: [[stop_id, ...], ...]}  (la variante [0] es la mas usada)

Uso:
  python3 variantes.py                 # todos los feeds del manifiesto
  python3 variantes.py 920 896         # solo esos cids
  python3 variantes.py --solo-faltan   # solo los cids sin variantes/<cid>.json
"""
import csv
import io
import json
import os
import sys
import urllib.request
import zipfile
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
API = "https://nap.transportes.gob.es/api/v2"
SALIDA = os.path.join(BASE, "variantes")
UA = "Mozilla/5.0 (Mastermind GTFS)"
MAX_VARIANTES = 8


def clave():
    ruta = os.path.expanduser("~/.hermes/nap.key")
    with open(ruta) as f:
        return f.read().strip()


def pide(url, binario=False):
    req = urllib.request.Request(url, headers={"ApiKey": clave(), "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read() if binario else json.loads(r.read().decode())


def descarga(cid, fichero):
    """Devuelve el ZIP del feed. Prefiere el GTFS-ZIP sobre los TXT sueltos."""
    d = pide(f"{API}/fichero/{fichero}/descarga")
    enlace = (d.get("data") or {}).get("enlaceDescarga")
    if not enlace:
        return None
    return pide(enlace, binario=True)


def variantes_de_zip(datos):
    """Variantes por ruta leyendo stop_times en streaming.

    Los feeds grandes (EMT Madrid, Cercanias) tienen cientos de miles de filas: cargarlas todas
    en una lista se come 1 GB. GTFS ordena stop_times por trip_id, asi que se puede emitir el
    patron de un viaje en cuanto cambia el trip_id y quedarse solo con los patrones distintos.
    """
    z = zipfile.ZipFile(io.BytesIO(datos))
    nombres = set(z.namelist())
    if "trips.txt" not in nombres or "stop_times.txt" not in nombres:
        return None

    def filas(n):
        with z.open(n) as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                yield r

    viaje_ruta = {}
    for t in filas("trips.txt"):
        tid, rid = t.get("trip_id"), t.get("route_id")
        if tid and rid:
            viaje_ruta[tid] = rid

    vistos = set()
    cuenta = defaultdict(lambda: defaultdict(int))
    actual, paradas, desordenado = None, [], False

    def emite(tid, ps):
        rid = viaje_ruta.get(tid)
        if not rid or len(ps) < 2:
            return
        ps.sort()
        cuenta[rid][tuple(p[1] for p in ps)] += 1

    for r in filas("stop_times.txt"):
        tid = r.get("trip_id")
        sid = r.get("stop_id")
        if not tid or not sid:
            continue
        if actual is not None and tid != actual:
            if tid in vistos:
                desordenado = True
            emite(actual, paradas)
            paradas = []
        vistos.add(tid)
        actual = tid
        try:
            paradas.append((int(float(r.get("stop_sequence") or 0)), sid))
        except ValueError:
            continue
    if actual is not None:
        emite(actual, paradas)

    out = {}
    for rid, patrones in cuenta.items():
        orden = sorted(patrones.items(), key=lambda kv: -kv[1])[:MAX_VARIANTES]
        out[rid] = [list(p) for p, _ in orden]
    if desordenado:
        print("    aviso: stop_times no viene agrupado por trip_id; puede faltar alguna variante")
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    solo_faltan = "--solo-faltan" in sys.argv
    os.makedirs(SALIDA, exist_ok=True)

    manifiesto = json.load(open(os.path.join(BASE, "data", "manifiesto.json")))
    if args:
        manifiesto = [f for f in manifiesto if str(f["conjunto"]) in args]
    if solo_faltan:
        manifiesto = [f for f in manifiesto
                      if not os.path.exists(os.path.join(SALIDA, f"{f['conjunto']}.json"))]

    print(f"{len(manifiesto)} feeds a procesar")
    hechos = 0
    for f in manifiesto:
        cid = str(f["conjunto"])
        destino = os.path.join(SALIDA, f"{cid}.json")
        if os.path.exists(destino) and not args:
            continue
        try:
            datos = descarga(cid, f["fichero"])
            if not datos:
                print(f"  {cid}: sin enlace de descarga")
                continue
            v = variantes_de_zip(datos)
            if v is None:
                print(f"  {cid}: el fichero no es un GTFS con trips")
                continue
            with open(destino, "w") as g:
                json.dump(v, g, separators=(",", ":"))
            nvar = sum(len(x) for x in v.values())
            hechos += 1
            print(f"  {cid}: {len(v)} rutas, {nvar} variantes, {os.path.getsize(destino) // 1024} KB")
        except Exception as e:
            print(f"  {cid}: fallo {type(e).__name__} {e}")
    print(f"listo: {hechos} feeds")


if __name__ == "__main__":
    main()
