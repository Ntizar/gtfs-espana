#!/usr/bin/env python3
"""Genera paradas/<conjunto>.json = {stop_id: [nombre, lat, lon]} desde data/csv/stops.csv.

Es el índice que cruza los horarios (que van por stop_id) con lo que ve el usuario.
"""
import csv, json, os, collections

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "csv", "stops.csv")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paradas")
os.makedirs(OUT, exist_ok=True)

por_red = collections.defaultdict(dict)
with open(D, encoding="utf-8", errors="replace") as f:
    for r in csv.DictReader(f):
        por_red[r["conjunto"]][r["stop_id"]] = [r["nombre"], float(r["lat"]), float(r["lon"])]

total = 0
for cid, d in por_red.items():
    with open(os.path.join(OUT, "%s.json" % cid), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    total += len(d)
print("redes", len(por_red), "paradas", total)
