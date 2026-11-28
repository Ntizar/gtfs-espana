#!/usr/bin/env python3
"""Extrae del NAP lo que el primer pipeline tiró: horarios completos y tarifas.

El pipeline original leía stop_times.txt para contar viajes y lo descartaba («60 M de filas
no caben»), así que el visor solo tenía frecuencias agregadas, sin hora de paso ni precio.
Esto guarda, por red y en data/completo/<cid>/:

  st.txt.gz     stop_times entero (trip_id, stop_id, llegada, salida, secuencia), comprimido
  fares.json    {atributos: [...], reglas: [...], moneda: "EUR"} si el feed las trae
  servicio.json {trip_id: [route_id, service_id]} y calendarios, para saber qué corre cada día
  meta.json     nombre, operador, rutas por modo

Reanudable (data/completo/estado.json) y con guarda de disco: si quedan menos de 500 MB libres
se para en vez de llenar la máquina.

Uso: python3 completa.py [--max N] [--solo cid,cid]
"""
import csv, gzip, io, json, os, shutil, sys, time, urllib.request, zipfile

BASE = "https://nap.transportes.gob.es/api/v2/fichero/{}/descarga"
KEY = open(os.path.expanduser("~/.hermes/nap.key")).read().strip()
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TMP = os.path.join(D, "tmp")
OUT = os.path.join(D, "completo")
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
EST = os.path.join(OUT, "estado.json")
estado = json.load(open(EST)) if os.path.exists(EST) else {"hechos": {}, "fallos": {}}
MIN_LIBRE = 500 * 1024 * 1024


def guardar():
    json.dump(estado, open(EST, "w"), ensure_ascii=False)


def libre():
    st = os.statvfs(OUT)
    return st.f_bavail * st.f_frsize


def jget(u):
    r = urllib.request.Request(u, headers={"ApiKey": KEY, "accept": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())


def descargar(fid, dst):
    j = jget(BASE.format(fid))
    enlace = j["data"]["enlaceDescarga"]
    if enlace.startswith("fichero/") or enlace.startswith("/"):
        enlace = "https://nap.transportes.gob.es/api/" + enlace.lstrip("/")
    req = urllib.request.Request(enlace, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=600) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    return os.path.getsize(dst)


def busca(z, nombre):
    """Los ZIP del NAP meten los .txt dentro de una carpeta: hay que buscar por sufijo."""
    for n in z.namelist():
        if n.lower().endswith(nombre.lower()):
            return n
    return None


def leer_csv(z, nombre):
    """El handle del ZIP se cierra al salir del with: hay que leer los bytes y soltarlo."""
    n = busca(z, nombre)
    if not n:
        return []
    with z.open(n) as f:
        datos = f.read()
    return list(csv.DictReader(io.StringIO(datos.decode("utf-8-sig", errors="replace"))))


def procesar(zip_path, meta):
    cid = str(meta["conjunto"])
    dst = os.path.join(OUT, cid)
    os.makedirs(dst, exist_ok=True)
    z = zipfile.ZipFile(zip_path)

    # horarios completos, tal cual y comprimidos: es el dato que faltaba
    st_n = busca(z, "stop_times.txt")
    filas = 0
    if st_n:
        with z.open(st_n) as src, gzip.open(os.path.join(dst, "st.txt.gz"), "wb", compresslevel=6) as out:
            for bloque in iter(lambda: src.read(1 << 20), b""):
                out.write(bloque)
                filas += bloque.count(b"\n")
    else:
        return 0, 0, "sin stop_times"

    # tarifas: solo algunos feeds las traen (Metro Bilbao y Metro Ligero, por ejemplo)
    fares = {"atributos": [], "reglas": []}
    for fila in leer_csv(z, "fare_attributes.txt"):
        fares["atributos"].append({
            "fare_id": fila.get("fare_id"), "precio": fila.get("price"),
            "moneda": fila.get("currency_type") or "EUR",
            "transbordos": fila.get("transfers"), "duracion": fila.get("transfer_duration"),
        })
    for fila in leer_csv(z, "fare_rules.txt"):
        fares["reglas"].append({
            "fare_id": fila.get("fare_id"), "ruta": fila.get("route_id"),
            "origen": fila.get("origin_id"), "destino": fila.get("destination_id"),
        })
    if fares["atributos"]:
        json.dump(fares, open(os.path.join(dst, "fares.json"), "w"), ensure_ascii=False)

    # qué viaje es de qué ruta y qué servicio, más los calendarios
    trips = {}
    for t in leer_csv(z, "trips.txt"):
        trips[t.get("trip_id")] = [t.get("route_id"), t.get("service_id"), t.get("shape_id")]
    cal, cald = {}, []
    for c in leer_csv(z, "calendar.txt"):
        cal[c.get("service_id")] = [c.get("monday"), c.get("tuesday"), c.get("wednesday"),
                                    c.get("thursday"), c.get("friday"), c.get("saturday"),
                                    c.get("sunday"), c.get("start_date"), c.get("end_date")]
    for c in leer_csv(z, "calendar_dates.txt"):
        cald.append([c.get("service_id"), c.get("date"), c.get("exception_type")])
    json.dump({"trips": trips, "calendario": cal, "excepciones": cald},
              open(os.path.join(dst, "servicio.json"), "w"), ensure_ascii=False)

    rutas = {}
    for r in leer_csv(z, "routes.txt"):
        rt = (r.get("route_type") or "").strip()
        rutas[rt] = rutas.get(rt, 0) + 1
    json.dump({"cid": cid, "nombre": meta["nombre"][:90], "tipo_catalogo": meta["tipo"],
               "rutas_por_modo": rutas, "paradas": meta.get("paradas"),
               "viajes": meta.get("viajes"), "tarifas": len(fares["atributos"])},
              open(os.path.join(dst, "meta.json"), "w"), ensure_ascii=False)
    z.close()
    return filas, len(fares["atributos"]), "ok"


def main():
    maxn = 10 ** 9
    solo = None
    if "--max" in sys.argv:
        maxn = int(sys.argv[sys.argv.index("--max") + 1])
    if "--solo" in sys.argv:
        solo = {x.strip() for x in sys.argv[sys.argv.index("--solo") + 1].split(",")}
    filas = json.load(open(os.path.join(D, "manifiesto.json")))
    pend = [f for f in filas if str(f["conjunto"]) not in estado["hechos"]]
    if solo:
        pend = [f for f in pend if str(f["conjunto"]) in solo]
    pend.sort(key=lambda f: -f.get("viajes", 0))   # primero lo que más se usa
    print(f"pendientes {len(pend)} de {len(filas)} | libre {libre()/1048576:.0f} MB", flush=True)
    t0 = time.time()
    for i, f in enumerate(pend[:maxn], 1):
        if libre() < MIN_LIBRE:
            print("PARO: quedan menos de 500 MB libres", flush=True)
            break
        cid = str(f["conjunto"])
        zp = os.path.join(TMP, f"{cid}.zip")
        try:
            tam = descargar(f["fichero"], zp)
            filas_st, nfares, nota = procesar(zp, f)
            estado["hechos"][cid] = {"filas": filas_st, "tarifas": nfares, "nota": nota,
                                     "mb": round(tam / 1048576, 1)}
            guardar()
            uso = sum(os.path.getsize(os.path.join(OUT, c)) for c in os.listdir(OUT)
                      if os.path.isdir(os.path.join(OUT, c)))
            print(f"[{i}/{len(pend)}] {f['nombre'][:40]:40} {tam/1048576:6.1f}MB "
                  f"stop_times={filas_st/1000:.0f}k tarifas={nfares} "
                  f"total={uso/1048576:.0f}MB t={time.time()-t0:.0f}s", flush=True)
        except Exception as e:
            estado["fallos"][cid] = f"{type(e).__name__}: {e}"[:200]
            guardar()
            print(f"[{i}/{len(pend)}] FALLO {f['nombre'][:36]}: {type(e).__name__}: {e}", flush=True)
        finally:
            if os.path.exists(zp):
                os.remove(zp)
    print("FIN", flush=True)


if __name__ == "__main__":
    main()
