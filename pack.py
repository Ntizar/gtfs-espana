#!/usr/bin/env python3
"""Empaqueta tiles/{capa}/z/x/y.pbf en {capa}.mbtiles para convertirlo a PMTiles."""
import os, sqlite3, sys

BASE = os.path.dirname(os.path.abspath(__file__))
T = os.path.join(BASE, "tiles")
BOUNDS = (-10.0, 34.5, 4.8, 44.2)
CENTER = (-3.7, 40.2, 6)


def pack(capa, zmin, zmax):
    src = os.path.join(T, capa)
    if not os.path.isdir(src):
        print("no existe", src); return None
    dst = os.path.join(BASE, capa + ".mbtiles")
    if os.path.exists(dst):
        os.remove(dst)
    con = sqlite3.connect(dst)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    con.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    meta = {"name": capa, "format": "pbf", "minzoom": str(zmin), "maxzoom": str(zmax),
            "bounds": ",".join(map(str, BOUNDS)), "center": f"{CENTER[0]},{CENTER[1]},{CENTER[2]}",
            "type": "overlay", "version": "1",
            "json": '{"vector_layers":[{"id":"%s","fields":{}}]}' % capa}
    con.executemany("INSERT INTO metadata VALUES (?,?)", meta.items())
    n = 0
    filas = []
    for z in range(zmin, zmax + 1):
        dz = os.path.join(src, str(z))
        if not os.path.isdir(dz):
            continue
        for xd in os.listdir(dz):
            if not xd.isdigit():
                continue
            x = int(xd)
            dx = os.path.join(dz, xd)
            for f in os.listdir(dx):
                if not f.endswith(".pbf"):
                    continue
                y = int(f[:-4])
                with open(os.path.join(dx, f), "rb") as fh:
                    data = fh.read()
                filas.append((z, x, (2 ** z) - 1 - y, sqlite3.Binary(data)))
                n += 1
                if len(filas) >= 2000:
                    con.executemany("INSERT INTO tiles VALUES (?,?,?,?)", filas)
                    filas = []
    if filas:
        con.executemany("INSERT INTO tiles VALUES (?,?,?,?)", filas)
    con.execute("CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row)")
    con.commit()
    con.close()
    print(capa, n, "tiles", round(os.path.getsize(dst) / 1048576, 1), "MB")
    return dst


if __name__ == "__main__":
    zs = {"stops": (4, 14), "lines": (6, 14)}
    for capa in (sys.argv[1:] or ["stops", "lines"]):
        if capa in zs:
            pack(capa, *zs[capa])
