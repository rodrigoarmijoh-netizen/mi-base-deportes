import csv
import json
import os
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Referer": "https://www.espn.com/",
}

# 2026 - 2 = descarga desde enero de 2024 (2024, 2025 y 2026)
ANIOS_ATRAS = 2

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


def crear_sesion():
    session = requests.Session()
    retries = Retry(total=3, backoff_factor=1.0, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(max_retries=retries, pool_connections=6, pool_maxsize=6)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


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


def procesar_competicion(session, comp, sport_key, sport_api, league_slug, liga_nombre, event_id, permitir_detalle_cuotas=True):
    competitors = comp.get("competitors", [])
    if len(competitors) < 2:
        return None

    home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    status_info = comp.get("status", {}).get("type", {})
    raw_state = status_info.get("state", "pre")
    estado = {"pre": "proximo", "in": "en_vivo", "post": "finalizado"}.get(raw_state, raw_state)

    comp_id = str(comp.get("id", event_id))
    consultar_detalle = permitir_detalle_cuotas and (estado in ("proximo", "en_vivo"))

    casas, m_loc, m_emp, m_vis, linea = extraer_cuotas(
        session,
        sport_api,
        league_slug,
        event_id,
        comp_id,
        comp.get("odds", []),
        consultar_detalle=consultar_detalle,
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


def extraer_eventos_json(session, data, sport_key, sport_api, slug, liga_nombre, permitir_detalle_cuotas=True):
    resultados = []
    for event in data.get("events", []):
        ev_id = str(event.get("id"))
        for comp in event.get("competitions", []):
            fila = procesar_competicion(
                session, comp, sport_key, sport_api, slug, liga_nombre, ev_id, permitir_detalle_cuotas
            )
            if fila:
                resultados.append(fila)

        for group in event.get("groupings", []):
            torneo = f"{liga_nombre} - {event.get('name', '')}"
            for comp in group.get("competitions", []):
                fila = procesar_competicion(
                    session, comp, sport_key, sport_api, slug, torneo, ev_id, permitir_detalle_cuotas
                )
                if fila:
                    resultados.append(fila)
    return resultados


def generar_bloques_mensuales(anio_inicio, fecha_limite):
    bloques = []
    actual = datetime(anio_inicio, 1, 1, tzinfo=timezone.utc)
    while actual <= fecha_limite:
        if actual.month == 12:
            siguiente_mes = datetime(actual.year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            siguiente_mes = datetime(actual.year, actual.month + 1, 1, tzinfo=timezone.utc)

        fin_bloque = min(siguiente_mes - timedelta(days=1), fecha_limite)
        clave = actual.strftime("%Y-%m")
        rango = f"{actual.strftime('%Y%m%d')}-{fin_bloque.strftime('%Y%m%d')}"
        bloques.append((clave, rango, actual, fin_bloque))
        actual = siguiente_mes
    return bloques


def consultar_rango_seguro(session, base_url, sport_key, sport_api, slug, liga_nombre, rango, inicio_dt, fin_dt, detalle_cuotas=False):
    """Consulta el rango completo; si devuelve error, lo divide día por día. Retorna (ok, lista_eventos)."""
    time.sleep(0.15)
    try:
        resp = session.get(base_url, params={"dates": rango, "limit": 1000}, timeout=15)
        if resp.status_code == 200:
            evs = extraer_eventos_json(
                session, resp.json(), sport_key, sport_api, slug, liga_nombre, permitir_detalle_cuotas=detalle_cuotas
            )
            return True, evs
    except Exception:
        pass

    # Respaldo día por día si el rango largo es rechazado
    eventos = []
    exitos = 0
    cursor = inicio_dt
    while cursor <= fin_dt:
        time.sleep(0.12)
        dia_str = cursor.strftime("%Y%m%d")
        try:
            r = session.get(base_url, params={"dates": dia_str, "limit": 200}, timeout=12)
            if r.status_code == 200:
                exitos += 1
                eventos.extend(
                    extraer_eventos_json(
                        session, r.json(), sport_key, sport_api, slug, liga_nombre, permitir_detalle_cuotas=detalle_cuotas
                    )
                )
        except Exception:
            pass
        cursor += timedelta(days=1)

    return (exitos > 0), eventos


def cargar_estado_historico(ruta):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def guardar_estado_historico(ruta, estado):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=2)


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
    anio_actual = ahora.year
    anio_inicio = anio_actual - ANIOS_ATRAS  # 2024, 2025, 2026

    # Meses históricos hasta hace 16 días
    corte_historico = ahora - timedelta(days=16)
    bloques_mensuales = generar_bloques_mensuales(anio_inicio, corte_historico)

    # Ventana móvil activa (-15 a +7 días) dividida en 3 bloques semanales rápidos
    tramos_activos = [
        (ahora - timedelta(days=15), ahora - timedelta(days=8)),
        (ahora - timedelta(days=7), ahora),
        (ahora + timedelta(days=1), ahora + timedelta(days=7)),
    ]

    ruta_estado = "data/.historial_completado.json"
    estado_hist = cargar_estado_historico(ruta_estado)
    session = crear_sesion()

    resumen = {
        "actualizado_utc": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ventana_activa_dias": "-15 a +7",
        "temporadas_cubiertas": [str(a) for a in range(anio_inicio, anio_actual + 1)],
        "deportes": {},
    }
    consolidadas = []

    for sport_key, ligas in CATALOGO.items():
        print(f"\n=== Procesando {sport_key.upper()} ===")
        nuevos_eventos = {}

        historial_por_anio = {}
        for a in range(anio_inicio, anio_actual + 1):
            historial_por_anio[str(a)] = leer_csv_existente(f"data/{sport_key}/resultados_{a}.csv")

        for sport_api, slug, liga_nombre in ligas:
            base_url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_api}/{slug}/scoreboard"
            clave_liga = f"{sport_key}:{slug}"
            meses_hechos = set(estado_hist.get(clave_liga, []))

            # 1. BACKFILL HISTÓRICO (solo meses aún no completados)
            tareas_hist = []
            for clave_mes, rango, ini_dt, fin_dt in bloques_mensuales:
                es_mes_actual = clave_mes == ahora.strftime("%Y-%m")
                if not es_mes_actual and clave_mes in meses_hechos:
                    continue
                tareas_hist.append((clave_mes, rango, ini_dt, fin_dt))

            if tareas_hist:
                print(f"  [HISTORIAL] {liga_nombre}: {len(tareas_hist)} bloques...")
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futuros = {
                        pool.submit(
                            consultar_rango_seguro,
                            session, base_url, sport_key, sport_api, slug, liga_nombre, rango_b, ini_dt, fin_dt, False
                        ): clave_b
                        for clave_b, rango_b, ini_dt, fin_dt in tareas_hist
                    }
                    for fut in as_completed(futuros):
                        clave_b = futuros[fut]
                        try:
                            ok, lista_ev = fut.result()
                            for ev in lista_ev:
                                nuevos_eventos[ev["event_id"]] = ev
                            if ok:
                                meses_hechos.add(clave_b)
                        except Exception as e:
                            print(f"    [AVISO] {liga_nombre} ({clave_b}): {e}")

                estado_hist[clave_liga] = sorted(meses_hechos)

            # 2. VENTANA ACTIVA (-15 a +7 días) + CARTELERA ACTUAL
            try:
                time.sleep(0.15)
                r_base = session.get(base_url, params={"limit": 150}, timeout=12)
                if r_base.status_code == 200:
                    for ev in extraer_eventos_json(session, r_base.json(), sport_key, sport_api, slug, liga_nombre, True):
                        nuevos_eventos[ev["event_id"]] = ev
            except Exception as e:
                print(f"  [AVISO] Base {liga_nombre}: {e}")

            for ini_t, fin_t in tramos_activos:
                rango_t = f"{ini_t.strftime('%Y%m%d')}-{fin_t.strftime('%Y%m%d')}"
                _, evs_t = consultar_rango_seguro(
                    session, base_url, sport_key, sport_api, slug, liga_nombre, rango_t, ini_t, fin_t, True
                )
                for ev in evs_t:
                    nuevos_eventos[ev["event_id"]] = ev

        # Clasificar eventos
        proximos = []
        for ev_id, fila in nuevos_eventos.items():
            if fila["estado"] == "finalizado":
                anio_ev = fila["fecha_utc"][:4] if len(fila["fecha_utc"]) >= 4 else str(anio_actual)
                if anio_ev not in historial_por_anio:
                    historial_por_anio[anio_ev] = leer_csv_existente(f"data/{sport_key}/resultados_{anio_ev}.csv")

                if ev_id in historial_por_anio[anio_ev] and fila["cuotas_casas"] == "[]":
                    for k in ("cuotas_casas", "mejor_cuota_local", "mejor_cuota_empate", "mejor_cuota_visitante", "linea_totales"):
                        fila[k] = historial_por_anio[anio_ev][ev_id][k]

                historial_por_anio[anio_ev][ev_id] = fila
            else:
                proximos.append(fila)

        total_hist_deporte = 0
        desglose_anios = {}
        for anio_str, dict_eventos in sorted(historial_por_anio.items()):
            lista_ordenada = sorted(dict_eventos.values(), key=lambda x: x["fecha_utc"], reverse=True)
            guardar_csv(f"data/{sport_key}/resultados_{anio_str}.csv", lista_ordenada)
            consolidadas.extend(lista_ordenada)
            total_hist_deporte += len(lista_ordenada)
            desglose_anios[anio_str] = len(lista_ordenada)

        lista_prox = sorted(proximos, key=lambda x: x["fecha_utc"])
        guardar_csv(f"data/{sport_key}/proximos.csv", lista_prox)
        guardar_json(f"data/{sport_key}/proximos.json", lista_prox)
        consolidadas.extend(lista_prox)

        resumen["deportes"][sport_key] = {
            "proximos_y_en_vivo": len(lista_prox),
            "resultados_guardados": total_hist_deporte,
            "por_temporada": desglose_anios,
        }
        print(f"[TOTAL {sport_key}] {len(lista_prox)} próximos | {total_hist_deporte} resultados {desglose_anios}")

    if not consolidadas:
        print("\n[ERROR CRÍTICO] No se obtuvieron eventos.")
        sys.exit(1)

    guardar_estado_historico(ruta_estado, estado_hist)
    actualizar_sqlite("data/deportes.db", consolidadas)
    with open("data/resumen.json", "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=2)
    print(f"\n[COMPLETADO] {len(consolidadas)} eventos totales en base de datos.")


if __name__ == "__main__":
    main()
