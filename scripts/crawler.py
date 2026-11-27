import csv
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
import requests

# Cabeceras estándar de navegador para evitar bloqueos 403 en GitHub Actions
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Referer": "https://www.espn.com/",
}

# (sport_api, league_slug, nombre_liga, deporte_fallback_tsdb)
CATALOGO = {
    "futbol": [
        ("soccer", "chi.1", "Primera División Chile", "Soccer"),
        ("soccer", "arg.1", "Liga Profesional Argentina", "Soccer"),
        ("soccer", "bra.1", "Brasileirao", "Soccer"),
        ("soccer", "conmebol.libertadores", "Copa Libertadores", "Soccer"),
        ("soccer", "conmebol.sudamericana", "Copa Sudamericana", "Soccer"),
        ("soccer", "esp.1", "LaLiga España", "Soccer"),
        ("soccer", "eng.1", "Premier League", "Soccer"),
        ("soccer", "ita.1", "Serie A Italia", "Soccer"),
        ("soccer", "ger.1", "Bundesliga", "Soccer"),
        ("soccer", "fra.1", "Ligue 1", "Soccer"),
        ("soccer", "uefa.champions", "Champions League", "Soccer"),
        ("soccer", "mex.1", "Liga MX", "Soccer"),
        ("soccer", "usa.1", "MLS", "Soccer"),
    ],
    "baloncesto": [
        ("basketball", "nba", "NBA", "Basketball"),
    ],
    "tenis": [
        ("tennis", "atp", "ATP Tour", "Tennis"),
        ("tennis", "wta", "WTA Tour", "Tennis"),
    ],
    "mma": [
        ("mma", "ufc", "UFC", "Fighting"),
    ],
    "futbol_americano": [
        ("football", "nfl", "NFL", "American Football"),
    ],
    "beisbol": [
        ("baseball", "mlb", "MLB", "Baseball"),
    ],
    "hockey": [
        ("hockey", "nhl", "NHL", "Ice Hockey"),
    ],
}

COLUMNAS = [
    "event_id", "deporte", "liga", "fecha_utc", "estado", "detalle_estado",
    "local", "visitante", "marcador_local", "marcador_visitante",
    "cuotas_casas", "mejor_cuota_local", "mejor_cuota_empate",
    "mejor_cuota_visitante", "linea_totales", "actualizado_utc"
]


def americana_a_decimal(valor):
    if valor is None:
        return None
    try:
        num = float(valor)
        if num > 0:
            return round((num / 100.0) + 1.0, 3)
        if num < 0:
            return round((100.0 / abs(num)) + 1.0, 3)
    except (ValueError, TypeError):
        return None
    return None


def extraer_cuotas(session, sport_api, league_slug, event_id, comp_id, fallback_odds, consultar_detalle):
    casas = []
    if consultar_detalle:
        url = f"https://sports.core.api.espn.com/v2/sports/{sport_api}/leagues/{league_slug}/events/{event_id}/competitions/{comp_id}/odds"
        try:
            r = session.get(url, timeout=8)
            if r.status_code == 200:
                for item in r.json().get("items", []):
                    proveedor = item.get("provider", {}).get("name")
                    c_local = americana_a_decimal(item.get("homeTeamOdds", {}).get("moneyLine"))
                    c_empate = americana_a_decimal(item.get("drawOdds", {}).get("moneyLine"))
                    c_visita = americana_a_decimal(item.get("awayTeamOdds", {}).get("moneyLine"))
                    totales = item.get("overUnder")
                    if proveedor and (c_local or c_visita):
                        casas.append({
                            "casa": proveedor,
                            "local": c_local,
                            "empate": c_empate,
                            "visitante": c_visita,
                            "totales": totales,
                        })
        except Exception:
            pass

    if not casas and fallback_odds:
        for item in fallback_odds:
            proveedor = item.get("provider", {}).get("name")
            c_local = americana_a_decimal(item.get("homeTeamOdds", {}).get("moneyLine"))
            c_empate = americana_a_decimal(item.get("drawOdds", {}).get("moneyLine"))
            c_visita = americana_a_decimal(item.get("awayTeamOdds", {}).get("moneyLine"))
            totales = item.get("overUnder")
            if proveedor and (c_local or c_visita):
                casas.append({
                    "casa": proveedor,
                    "local": c_local,
                    "empate": c_empate,
                    "visitante": c_visita,
                    "totales": totales,
                })

    mejor_local = max([c["local"] for c in casas if c["local"]], default=None)
    mejor_empate = max([c["empate"] for c in casas if c["empate"]], default=None)
    mejor_visita = max([c["visitante"] for c in casas if c["visitante"]], default=None)
    linea = next((c["totales"] for c in casas if c["totales"] is not None), None)

    return casas, mejor_local, mejor_empate, mejor_visita, linea


def nombre_participante(comp_obj):
    for clave in ("team", "athlete", "roster"):
        if clave in comp_obj:
            return comp_obj[clave].get("displayName") or comp_obj[clave].get("name") or "TBD"
    return "TBD"


def marcador_participante(comp_obj):
    if "score" in comp_obj and comp_obj["score"] != "":
        return str(comp_obj["score"])
    sets = [str(int(s.get("value", 0))) for s in comp_obj.get("linescores", []) if "value" in s]
    return "-".join(sets) if sets else ""


def procesar_competicion(session, comp, sport_key, sport_api, league_slug, liga_nombre, event_id):
    competitors = comp.get("competitors", [])
    if len(competitors) < 2:
        return None

    home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    status_info = comp.get("status", {}).get("type", {})
    raw_state = status_info.get("state", "pre")
    estado = {"pre": "proximo", "in": "en_vivo", "post": "finalizado"}.get(raw_state, raw_state)

    comp_id = str(comp.get("id", event_id))
    casas, m_loc, m_emp, m_vis, linea = extraer_cuotas(
        session,
        sport_api,
        league_slug,
        event_id,
        comp_id,
        comp.get("odds", []),
        consultar_detalle=(estado in ("proximo", "en_vivo")),
    )

    return {
        "event_id": comp_id,
        "deporte": sport_key,
        "liga": liga_nombre,
        "fecha_utc": comp.get("date", ""),
        "estado": estado,
        "detalle_estado": status_info.get("shortDetail", ""),
        "local": nombre_participante(home),
        "visitante": nombre_participante(away),
        "marcador_local": marcador_participante(home),
        "marcador_visitante": marcador_participante(away),
        "cuotas_casas": json.dumps(casas, ensure_ascii=False),
        "mejor_cuota_local": m_loc if m_loc is not None else "",
        "mejor_cuota_empate": m_emp if m_emp is not None else "",
        "mejor_cuota_visitante": m_vis if m_vis is not None else "",
        "linea_totales": linea if linea is not None else "",
        "actualizado_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def extraer_eventos_json(session, data, registros, sport_key, sport_api, slug, liga_nombre):
    for event in data.get("events", []):
        ev_id = str(event.get("id"))
        for comp in event.get("competitions", []):
            fila = procesar_competicion(session, comp, sport_key, sport_api, slug, liga_nombre, ev_id)
            if fila:
                registros[fila["event_id"]] = fila

        for group in event.get("groupings", []):
            torneo = f"{liga_nombre} - {event.get('name', '')}"
            for comp in group.get("competitions", []):
                fila = procesar_competicion(session, comp, sport_key, sport_api, slug, torneo, ev_id)
                if fila:
                    registros[fila["event_id"]] = fila


def fallback_thesportsdb(session, sport_key, tsdb_sport, fechas_iso):
    """Fuente de respaldo gratuita sin API key si el endpoint principal no devuelve datos."""
    registros = {}
    for fecha in fechas_iso:
        url = f"https://www.thesportsdb.com/api/v1/json/3/eventsday.php?d={fecha}&s={tsdb_sport}"
        try:
            r = session.get(url, timeout=12)
            if r.status_code != 200:
                continue
            eventos = r.json().get("events") or []
            for ev in eventos:
                ev_id = f"tsdb_{ev.get('idEvent')}"
                h_score = ev.get("intHomeScore")
                a_score = ev.get("intAwayScore")
                finalizado = h_score is not None and a_score is not None and str(h_score) != ""
                hora = ev.get("strTime") or "00:00:00"
                registros[ev_id] = {
                    "event_id": ev_id,
                    "deporte": sport_key,
                    "liga": ev.get("strLeague") or tsdb_sport,
                    "fecha_utc": f"{fecha}T{hora}Z",
                    "estado": "finalizado" if finalizado else "proximo",
                    "detalle_estado": ev.get("strStatus") or ("Finalizado" if finalizado else "Programado"),
                    "local": ev.get("strHomeTeam") or "TBD",
                    "visitante": ev.get("strAwayTeam") or "TBD",
                    "marcador_local": str(h_score) if finalizado else "",
                    "marcador_visitante": str(a_score) if finalizado else "",
                    "cuotas_casas": "[]",
                    "mejor_cuota_local": "",
                    "mejor_cuota_empate": "",
                    "mejor_cuota_visitante": "",
                    "linea_totales": "",
                    "actualizado_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
        except Exception as e:
            print(f"  [FALLBACK AVISO] {sport_key} ({fecha}): {e}")
    return registros


def rastrear_deporte(session, sport_key, ligas, fechas_compactas, fechas_iso):
    registros = {}
    tsdb_sport = ligas[0][3]

    for sport_api, slug, liga_nombre, _ in ligas:
        base_url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_api}/{slug}/scoreboard"
        antes = len(registros)

        # 1. Consulta jornada actual/activa sin parámetro dates (funciona en todos los deportes)
        try:
            resp = session.get(base_url, params={"limit": 100}, timeout=12)
            if resp.status_code == 200:
                extraer_eventos_json(session, resp.json(), registros, sport_key, sport_api, slug, liga_nombre)
            else:
                print(f"  [HTTP {resp.status_code}] {sport_key}/{slug} (base)")
        except Exception as e:
            print(f"  [ERROR] {sport_key}/{slug} (base): {e}")

        # 2. Consulta día por día (YYYYMMDD) para resultados recientes y próximos partidos
        if sport_key not in ("tenis", "mma"):
            for f_str in fechas_compactas:
                try:
                    resp = session.get(base_url, params={"dates": f_str, "limit": 100}, timeout=12)
                    if resp.status_code == 200:
                        extraer_eventos_json(session, resp.json(), registros, sport_key, sport_api, slug, liga_nombre)
                except Exception:
                    continue

        nuevos_liga = len(registros) - antes
        print(f"  -> {liga_nombre}: {nuevos_liga} eventos")

    # 3. Si la fuente principal no devolvió nada para este deporte, activar respaldo
    if not registros:
        print(f"  [RESPALDO] Usando fuente secundaria para {sport_key}...")
        registros = fallback_thesportsdb(session, sport_key, tsdb_sport, fechas_iso)

    return registros


def leer_csv_existente(ruta):
    filas = {}
    if os.path.exists(ruta):
        with open(ruta, mode="r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                filas[row["event_id"]] = row
    return filas


def guardar_csv(ruta, lista_filas):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNAS)
        writer.writeheader()
        writer.writerows(lista_filas)


def guardar_json(ruta, lista_filas):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    limpio = []
    for r in lista_filas:
        copia = dict(r)
        copia["cuotas_casas"] = json.loads(copia["cuotas_casas"]) if copia["cuotas_casas"] else []
        limpio.append(copia)
    with open(ruta, mode="w", encoding="utf-8") as f:
        json.dump(limpio, f, ensure_ascii=False, indent=2)


def actualizar_sqlite(db_path, todas_las_filas):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS partidos (
            event_id TEXT PRIMARY KEY,
            deporte TEXT,
            liga TEXT,
            fecha_utc TEXT,
            estado TEXT,
            detalle_estado TEXT,
            local TEXT,
            visitante TEXT,
            marcador_local TEXT,
            marcador_visitante TEXT,
            cuotas_casas TEXT,
            mejor_cuota_local REAL,
            mejor_cuota_empate REAL,
            mejor_cuota_visitante REAL,
            linea_totales REAL,
            actualizado_utc TEXT
        )
    """)
    for r in todas_las_filas:
        cur.execute("""
            INSERT OR REPLACE INTO partidos VALUES (
                :event_id, :deporte, :liga, :fecha_utc, :estado, :detalle_estado,
                :local, :visitante, :marcador_local, :marcador_visitante,
                :cuotas_casas, :mejor_cuota_local, :mejor_cuota_empate,
                :mejor_cuota_visitante, :linea_totales, :actualizado_utc
            )
        """, {
            **r,
            "mejor_cuota_local": r["mejor_cuota_local"] or None,
            "mejor_cuota_empate": r["mejor_cuota_empate"] or None,
            "mejor_cuota_visitante": r["mejor_cuota_visitante"] or None,
            "linea_totales": r["linea_totales"] or None,
        })
    conn.commit()
    conn.close()


def main():
    ahora = datetime.now(timezone.utc)
    anio = ahora.strftime("%Y")

    # Ventana de -2 días a +4 días en formato individual
    dias = [ahora + timedelta(days=offset) for offset in range(-2, 5)]
    fechas_compactas = [d.strftime("%Y%m%d") for d in dias]
    fechas_iso = [d.strftime("%Y-%m-%d") for d in dias]

    session = requests.Session()
    session.headers.update(HEADERS)

    resumen = {"actualizado_utc": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"), "deportes": {}}
    consolidadas = []

    for sport_key, ligas in CATALOGO.items():
        print(f"\n=== Rastreando {sport_key.upper()} ===")
        nuevos = rastrear_deporte(session, sport_key, ligas, fechas_compactas, fechas_iso)
        ruta_hist = f"data/{sport_key}/resultados_{anio}.csv"
        historial = leer_csv_existente(ruta_hist)

        proximos = []
        for ev_id, fila in nuevos.items():
            if fila["estado"] == "finalizado":
                if ev_id in historial and fila["cuotas_casas"] == "[]":
                    for k in ("cuotas_casas", "mejor_cuota_local", "mejor_cuota_empate", "mejor_cuota_visitante", "linea_totales"):
                        fila[k] = historial[ev_id][k]
                historial[ev_id] = fila
            else:
                proximos.append(fila)

        lista_hist = sorted(historial.values(), key=lambda x: x["fecha_utc"], reverse=True)
        lista_prox = sorted(proximos, key=lambda x: x["fecha_utc"])

        guardar_csv(ruta_hist, lista_hist)
        guardar_csv(f"data/{sport_key}/proximos.csv", lista_prox)
        guardar_json(f"data/{sport_key}/proximos.json", lista_prox)

        consolidadas.extend(lista_hist)
        consolidadas.extend(lista_prox)

        resumen["deportes"][sport_key] = {
            "proximos_y_en_vivo": len(lista_prox),
            "resultados_guardados": len(lista_hist),
        }
        print(f"[TOTAL {sport_key}] {len(lista_prox)} próximos | {len(lista_hist)} finalizados")

    if not consolidadas:
        print("\n[ERROR CRÍTICO] No se obtuvo ningún evento de ninguna fuente. Revisa los códigos HTTP arriba.")
        sys.exit(1)

    actualizar_sqlite("data/deportes.db", consolidadas)
    with open("data/resumen.json", "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=2)
    print(f"\n[COMPLETADO] {len(consolidadas)} eventos totales guardados en data/")


if __name__ == "__main__":
    main()
