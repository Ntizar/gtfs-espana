#!/usr/bin/env python3
"""Red de tren, metro y tranvía para zoom nacional (red-baja.geojson).

`lines.pmtiles` empieza en z6, así que a escala de España no se dibuja nada y el mapa parece
descuadrado: sólo hay puntos sueltos. Aquí se construye una versión ligera para z3-z6 uniendo las
paradas de cada línea (a ese zoom nadie nota que falta el trazado exacto de la vía).

Lee `lineas/<cid>.json` (recorrido ordenado de paradas) y `paradas/<cid>.json` (coordenadas).
Solo modos 0 (tranvía), 1 (metro) y 2 (tren): el bus urbano es el 90% de las líneas y a escala
nacional no aporta.
"""
import glob
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
MODOS = {0: "tram", 1: "metro", 2: "tren"}
MAX_PUNTOS = 14   # a z3-z6 no se nota el detalle y el tile baja de 890 KB a la mitad
SALIDA = os.path.join(BASE, "red-baja.geojson")


def simplifica(coords, maximo=MAX_PUNTOS):
    """Muestreo uniforme: conserva los extremos y reparte el resto."""
    if len(coords) <= maximo:
        return coords
    paso = (len(coords) - 1) / (maximo - 1)
    return [coords[round(i * paso)] for i in range(maximo)]


def main():
    features = []
    sin_coords = 0
    for ruta in sorted(glob.glob(os.path.join(BASE, "lineas", "*.json"))):
        cid = os.path.basename(ruta)[:-5]
        try:
            lineas = json.load(open(ruta))
        except Exception:
            continue
        p_ruta = os.path.join(BASE, "paradas", cid + ".json")
        if not os.path.exists(p_ruta):
            continue
        try:
            paradas = json.load(open(p_ruta))
        except Exception:
            continue

        for rid, valor in lineas.items():
            try:
                short, modo, recorrido = valor[0], int(valor[1]), valor[2]
            except (ValueError, IndexError, TypeError):
                continue
            if modo not in MODOS or not isinstance(recorrido, list) or len(recorrido) < 2:
                continue
            coords = []
            for sid in recorrido:
                p = paradas.get(str(sid))
                if not p:
                    sin_coords += 1
                    continue
                coords.append([round(p[2], 5), round(p[1], 5)])
            if len(coords) < 2:
                continue
            coords = simplifica(coords)
            features.append({
                "type": "Feature",
                "properties": {"cid": cid, "sh": short, "modo": MODOS[modo]},
                "geometry": {"type": "LineString", "coordinates": coords},
            })

    with open(SALIDA, "w") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f,
                  separators=(",", ":"), ensure_ascii=False)
    kb = os.path.getsize(SALIDA) // 1024
    print(f"{len(features)} lineas -> {kb} KB (sin coordenadas: {sin_coords})")
    por_modo = {}
    for f in features:
        por_modo[f["properties"]["modo"]] = por_modo.get(f["properties"]["modo"], 0) + 1
    print("por modo:", por_modo)


if __name__ == "__main__":
    main()
