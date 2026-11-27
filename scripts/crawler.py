import csv
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; OpenSportsDB/1.0)"}

# Catálogo de deportes y ligas abiertas (sin API key)
CATALOGO = {
    "futbol": [
        ("soccer", "chi.1", "Primera División Chile"),
        ("soccer", "arg.1", "Liga Profesional Argentina"),
        ("soccer", "bra.1", "Brasileirao"),
        ("soccer", "conmebol.libertadores", "Copa Libertadores"),
        ("soccer", "conmebol.sudamericana", "Copa Sudamericana"),
        ("soccer", "esp.1", "LaLiga España"),
        ("soccer", "eng.1", "Premier League"),
        ("soccer", "ita.1", "Serie A Italia"),
        ("soccer", "ger.1", "Bundesliga"),
        ("soccer", "fra.1", "Ligue 1"),
        ("soccer", "uefa.champions", "Champions League"),
        ("soccer", "mex.1", "Liga MX"),
        ("soccer", "usa.1", "MLS"),
    ],
    "baloncesto": [
        ("basketball", "nba", "NBA"),
    ],
    "tenis": [
        ("tennis", "atp", "ATP Tour"),
        ("tennis", "wta", "WTA Tour"),
    ],
    "mma": [
        ("mma", "ufc", "UFC"),
    ],
    "futbol_americano": [
        ("football", "nfl", "NFL"),
    ],
    "beisbol": [
        ("baseball", "mlb", "MLB"),
    ],
    "hockey": [
        ("hockey", "nhl", "NHL"),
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


def obtener_cuotas_detalladas(sport_api, league_slug, event_id, comp_id, fallback_odds):
    """Consulta todas las casas disponibles para el evento y calcula mejores cuotas."""
    casas = []
    url = f"https://sports.core.api.espn.com/v2/sports/{sport_api}/leagues/{league_slug}/events/{event_id}/competitions/{comp_id}/odds"
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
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

    # Respaldo con las cuotas incluidas directamente en el scoreboard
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
            return comp_obj[clave].get("displayName", "TBD")
    return "TBD"


def marcador_participante(comp_obj):
    if "score" in comp_obj and comp_obj["score"] != "":
        return str(comp_obj["score"])
    sets = [str(int(s.get("value", 0))) for s in comp_obj.get("linescores", []) if "value" in s]
    return "-".join(sets) if sets else ""


def procesar_competicion(comp, sport_key, sport_api, league_slug, liga_nombre, event_id):
    competitors = comp.get("competitors", [])
    if len(competitors) < 2:
        return None

    home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    status_info = comp.get("status", {}).get("type", {})
    raw_state = status_info.get("state", "pre")
    estado = {"pre": "proximo", "in": "en_vivo", "post": "finalizado"}.get(raw_state, raw_state)

    comp_id = str(comp.get("id", event_id))
    # Solo consultamos el detalle multi-casa en partidos próximos o en vivo para optimizar tiempo
    if estado in ("proximo", "en_vivo"):
        casas, m_loc, m_emp, m_vis, linea = obtener_cuotas_detalladas(
            sport_api, league_slug, event_id, comp_id, comp.get("odds", [])
        )
    else:
        casas, m_loc, m_emp, m_vis, linea = obtener_cuotas_detalladas(
            sport_api, league_slug, event_id, comp_id, comp.get("odds", [])
        ) if comp.get("odds") else ([], None, None, None, None)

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


def rastrear_deporte(sport_key, ligas, rango_fechas):
    registros = {}
    for sport_api, slug, liga_nombre in ligas:
        url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_api}/{slug}/scoreboard"
        params = {"limit": 200}
        if sport_key != "tenis":
            params["dates"] = rango_fechas

        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"[AVISO] Saltando {sport_key}/{slug}: {e}")
            continue

        for event in data.get("events", []):
            ev_id = str(event.get("id"))
            for comp in event.get("competitions", []):
                fila = procesar_competicion(comp, sport_key, sport_api, slug, liga_nombre, ev_id)
                if fila:
                    registros[fila["event_id"]] = fila

            for group in event.get("groupings", []):
                torneo = f"{liga_nombre} - {event.get('name', '')}"
                for comp in group.get("competitions", []):
                    fila = procesar_competicion(comp, sport_key, sport_api, slug, torneo, ev_id)
                    if fila:
                        registros[fila["event_id"]] = fila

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
    rango = f"{(ahora - timedelta(days=3)).strftime('%Y%m%d')}-{(ahora + timedelta(days=7)).strftime('%Y%m%d')}"

    resumen = {"actualizado_utc": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"), "deportes": {}}
    consolidadas = []

    for sport_key, ligas in CATALOGO.items():
        nuevos = rastrear_deporte(sport_key, ligas, rango)
        ruta_hist = f"data/{sport_key}/resultados_{anio}.csv"
        historial = leer_csv_existente(ruta_hist)

        proximos = []
        for ev_id, fila in nuevos.items():
            if fila["estado"] == "finalizado":
                # Conserva las cuotas previas si ya existían antes de finalizar el partido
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
        print(f"[OK] {sport_key}: {len(lista_prox)} próximos | {len(lista_hist)} finalizados")

    actualizar_sqlite("data/deportes.db", consolidadas)
    with open("data/resumen.json", "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
