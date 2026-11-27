#!/usr/bin/env python3
"""Genera busqueda.json y tipos.json desde data/csv/stops.csv, deduplicando."""
import csv, json, os

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "csv")
vistos = set()
filas = []
tipos = {}
with open(os.path.join(D, "stops.csv"), encoding="utf-8") as f:
    for r in csv.DictReader(f):
        clave = (r["conjunto"], r["stop_id"])
        if clave in vistos:
            continue
        vistos.add(clave)
        nom = r["nombre"].strip()
        if not nom:
            continue
        tipos[r["tipo"]] = tipos.get(r["tipo"], 0) + 1
        filas.append([nom, float(r["lat"]), float(r["lon"]), r["tipo"]])

# índice de búsqueda: dedup por nombre+coord redondeada (muchas paradas comparten nombre)
vistos2 = set()
idx = []
for nom, lat, lon, tipo in filas:
    k = (nom.lower(), round(lat, 3), round(lon, 3))
    if k in vistos2:
        continue
    vistos2.add(k)
    idx.append([nom, round(lat, 4), round(lon, 4), tipo])

base = os.path.dirname(D)
json.dump(idx, open(os.path.join(base, "..", "busqueda.json"), "w"), ensure_ascii=False, separators=(",", ":"))
json.dump(tipos, open(os.path.join(base, "..", "tipos.json"), "w"), ensure_ascii=False)
print("paradas", len(filas), "indice", len(idx), "tipos", tipos)
print("MB busqueda", round(os.path.getsize(os.path.join(base, "..", "busqueda.json")) / 1048576, 2))
