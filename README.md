# GTFS España · visor del NAP

Demo de visualización de **toda la red de transporte público de España** publicada en el
Punto de Acceso Nacional (NAP) del Ministerio de Transportes: 169 feeds GTFS, 207.943 paradas
y 31.970 rutas, servidos como teselas vectoriales desde GitHub Pages.

**Datos:** [nap.transportes.gob.es](https://nap.transportes.gob.es) · Licencia de Datos Abiertos
MITRAMS. Cada operador conserva la titularidad de sus datos.

## Estructura de datos (pensada para un MCP)

Todo es estático y consultable por red, sin backend:

```
mcp/redes.json        {conjunto: {nombre, modo, paradas, rutas}}          15 KB
paradas/<cid>.json    {stop_id: [nombre, lat, lon]}                     12 MB
horarios/<cid>.json   {stop_id: [[linea, modo, [lab, sab, dom]], ...]}  28 MB
lineas/<cid>.json     {route_id: [linea, modo, [stop_id, ...]]}          5 MB
```

Cada perfil de día es `[n_servicios, primera, ultima, intervalo_min]` o `null` si no circula.
Con eso un MCP puede responder sin base de datos: buscar parada → horarios; buscar línea →
recorrido; filtrar por red, modo u operador.

## Empresas, modos y horarios

- **Empresas**: 129 operadores extraídos de `agency.txt`, con selector en el panel que filtra
  líneas y paradas a la vez.
- **Modos**: las líneas se reparten en tres capas según `route_type` — autobús abajo, ferry y
  ferrocarril (tren, metro, tranvía, funicular) encima y más gruesos — para que 11.253 líneas de
  bus no sepulten a las 70 de tren y 51 de metro. Leyenda con el conteo real de cada modo.
- **Horarios**: al hacer clic en una parada se carga `horarios/<conjunto>.json` (unos KB, no un
  JSON de 40 MB) y se muestra, por línea, frecuencia, primera y última salida y número de
  servicios en día laborable. Se calculan de `stop_times.txt` + `calendar.txt` y, cuando el feed
  usa plantillas (`frequencies.txt`, caso del Metro de Madrid), del intervalo declarado.

Cobertura real: **169.941 paradas con horario** de 235.317. Límites conocidos: solo día laborable
(sin sábados, domingos ni festivos); tres feeds (920, 964, 1541) no publican `trips.txt` ni
`stop_times.txt` en origen, así que no hay nada que calcular; y los tiempos se recortan a las
30:00, de modo que los servicios de madrugada del día siguiente no entran.

## Qué demuestra

- Servir cientos de miles de puntos y decenas de miles de líneas **sin servidor ni base de datos**:
  MVT preagregado en pirámide de zoom, empaquetado en PMTiles y servido por HTTP Range.
- Que el límite no son los datos: es lo que se pide. A zoom de país se piden agregados de 8 px;
  a zoom de calle, solo las paradas del tile.
- Que GitHub Pages aguanta esto si el fichero está bien troceado (≤100 MB por archivo).

## Arquitectura

```
NAP API ──► 169 ZIP GTFS ──► paradas / rutas / shapes (CSV + GeoJSONL)
                                   │
                                   ├─► agregación por celda z4–z11, puntos z12–z14  ─┐
                                   └─► simplificación Douglas-Peucker por zoom      ─┤
                                                                                     ▼
                                                        MVT (vt-pbf) ──► MBTiles ──► PMTiles
                                                                                     │
                                                                        GitHub Pages ◄┘
```

- `pipeline.py` — descarga cada GTFS del NAP y extrae paradas, rutas y shapes. Reanudable.
- `tiler.js` — paradas: agregadas por celda (8 px; 16 px a z≤8) en zoom bajo, puntos individuales
  a partir de z12. `tiler2.js` — líneas: simplificadas con Douglas-Peucker y **recortadas por tile**
  (Liang-Barsky), de modo que las rutas interurbanas siguen apareciendo a zoom de calle.
- `pack.py` — empaqueta los `.pbf` en MBTiles (TMS invertida) para convertirlos con `pmtiles`.
- `index.html` — MapLibre GL JS + PMTiles. Filtros por **modo** (bus, tren, metro, tranvía,
  ferry, funicular) y por **empresa** (129 operadores); bus capas separadas para que el ferrocarril
  no se pierda bajo 11.000 líneas de autobús.
- `estilo.json` — basemap de OpenFreeMap servido en local (sin depender de su CDN para el estilo).
- `resumen.mjs` — recorre los tiles y extrae los conteos de `modos.json` y `operadores.json`.

## Reproducir

```bash
echo TU_API_KEY_NAP > ~/.hermes/nap.key
python3 pipeline.py            # ~725 MB de ZIPs, se borran tras extraer
node tiler.js                  # tiles MVT
python3 pack.py                # stops.mbtiles + lines.mbtiles
pmtiles convert stops.mbtiles stops.pmtiles
pmtiles convert lines.mbtiles lines.pmtiles
python3 -m http.server 8099    # NO sirve: no soporta Range (usa un servidor con 206)
```

Necesita un servidor con `Range` (206) para probar en local; GitHub Pages lo hace.

## Atribución

Datos: Ministerio de Transportes y Movilidad Sostenible — NAP. Licencia de Datos Abiertos MITRAMS.
Mapa base: © OpenStreetMap contributors, © CARTO.
