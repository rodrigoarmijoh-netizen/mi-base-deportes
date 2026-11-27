import concurrent.futures
import csv
import datetime
import io
import json
import os
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

DATA_DIR = "data"
DB_PATH = os.path.join(DATA_DIR, "deportes.db")
CACHE_HISTORIAL_PATH = os.path.join(DATA_DIR, ".historial_v2_multiserver.json")
ANIOS_HISTORICOS = [2024, 2025, 2026]

HEADERS_HTTP = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/csv, */*",
}

COLUMNAS = [
    "event_id",
    "deporte",
    "liga",
    "fecha_utc",
    "estado",
    "detalle_estado",
    "local",
    "visitante",
    "marcador_local",
    "marcador_visitante",
    "cuotas_casas",
    "mejor_cuota_local",
    "mejor_cuota_empate",
    "mejor_cuota_visitante",
    "linea_totales",
    "actualizado_utc",
]

# ==============================================================================
# SERVIDOR 1: FOOTBALL-DATA.CO.UK (Histórico 2024-2026 + Cuotas Bet365/Pinnacle)
# ==============================================================================
TEMPORADAS_FD = ["2324", "2425", "2526", "2627"]

LIGAS_FD_EUROPA = {
    "E0": "Premier League (Inglaterra)",
    "E1": "EFL Championship (Inglaterra)",
    "SP1": "LaLiga (España)",
    "SP2": "LaLiga 2 (España)",
    "I1": "Serie A (Italia)",
    "I2": "Serie B (Italia)",
    "D1": "Bundesliga (Alemania)",
    "D2": "2. Bundesliga (Alemania)",
    "F1": "Ligue 1 (Francia)",
    "F2": "Ligue 2 (Francia)",
    "N1": "Eredivisie (Países Bajos)",
    "B1": "Jupiler Pro League (Bélgica)",
    "P1": "Primeira Liga (Portugal)",
    "T1": "Süper Lig (Turquía)",
    "G1": "Super League (Grecia)",
    "SC0": "Scottish Premiership (Escocia)",
}

LIGAS_FD_EXTRA = {
    "ARG": "Liga Profesional (Argentina)",
    "BRA": "Brasileirao Serie A (Brasil)",
    "MEX": "Liga MX (México)",
    "USA": "MLS (EE. UU. / Canadá)",
    "JPN": "J1 League (Japón)",
    "AUT": "Bundesliga (Austria)",
    "DNK": "Superliga (Dinamarca)",
    "NOR": "Eliteserien (Noruega)",
    "SWE": "Allsvenskan (Suecia)",
    "SWZ": "Super League (Suiza)",
    "POL": "Ekstraklasa (Polonia)",
    "ROU": "Liga I (Rumanía)",
}

# ==============================================================================
# SERVIDOR 2: ESPN API (Top 25 Ligas + 19 Competencias Internacionales)
# ==============================================================================
LIGAS_FUTBOL_ESPN = {
    # --- Top 25 Ligas Nacionales ---
    "eng.1": "Premier League (Inglaterra)",
    "esp.1": "LaLiga (España)",
    "ita.1": "Serie A (Italia)",
    "ger.1": "Bundesliga (Alemania)",
    "fra.1": "Ligue 1 (Francia)",
    "bra.1": "Brasileirao Serie A (Brasil)",
    "arg.1": "Liga Profesional (Argentina)",
    "por.1": "Primeira Liga (Portugal)",
    "ned.1": "Eredivisie (Países Bajos)",
    "eng.2": "EFL Championship (Inglaterra)",
    "bel.1": "Jupiler Pro League (Bélgica)",
    "mex.1": "Liga MX (México)",
    "usa.1": "MLS (EE. UU. / Canadá)",
    "tur.1": "Süper Lig (Turquía)",
    "ksa.1": "Saudi Pro League (Arabia Saudita)",
    "chi.1": "Primera División (Chile)",
    "col.1": "Liga BetPlay (Colombia)",
    "sco.1": "Scottish Premiership (Escocia)",
    "aut.1": "Bundesliga (Austria)",
    "sui.1": "Super League (Suiza)",
    "den.1": "Superliga (Dinamarca)",
    "gre.1": "Super League (Grecia)",
    "jpn.1": "J1 League (Japón)",
    "nor.1": "Eliteserien (Noruega)",
    "pol.1": "Ekstraklasa (Polonia)",
    # --- Ligas Sudamericanas Adicionales ---
    "ecu.1": "LigaPro (Ecuador)",
    "per.1": "Liga 1 (Perú)",
    "uru.1": "Campeonato Uruguayo (Uruguay)",
    # --- Competencias Internacionales de Clubes ---
    "uefa.champions": "UEFA Champions League",
    "uefa.europa": "UEFA Europa League",
    "uefa.europa.conf": "UEFA Conference League",
    "uefa.super_cup": "Supercopa de Europa UEFA",
    "conmebol.libertadores": "CONMEBOL Copa Libertadores",
    "conmebol.sudamericana": "CONMEBOL Copa Sudamericana",
    "conmebol.recopa": "CONMEBOL Recopa Sudamericana",
    "fifa.cwc": "Mundial de Clubes FIFA",
    "fifa.intercontinental": "Copa Intercontinental FIFA",
    "concacaf.champions": "Concacaf Champions Cup",
    "concacaf.leagues.cup": "Leagues Cup",
    # --- Competencias Internacionales de Selecciones ---
    "fifa.world": "Copa Mundial de la FIFA",
    "fifa.worldq.conmebol": "Eliminatorias CONMEBOL",
    "fifa.worldq.uefa": "Eliminatorias UEFA",
    "fifa.worldq.concacaf": "Eliminatorias CONCACAF",
    "conmebol.america": "Copa América",
    "uefa.euro": "Eurocopa UEFA",
    "uefa.nations": "UEFA Nations League",
    "fifa.friendly": "Amistosos Internacionales FIFA",
}

# Subconjunto de ligas sin cobertura CSV en Football-Data + torneos internacionales
# para descargar histórico completo 2024-2026 desde ESPN sin redundancia innecesaria
SLUGS_HISTORICO_ESPN = [
    "chi.1",
    "col.1",
    "ksa.1",
    "ecu.1",
    "per.1",
    "uru.1",
    "uefa.champions",
    "uefa.europa",
    "uefa.europa.conf",
    "uefa.super_cup",
    "conmebol.libertadores",
    "conmebol.sudamericana",
    "conmebol.recopa",
    "fifa.cwc",
    "fifa.intercontinental",
    "concacaf.champions",
    "concacaf.leagues.cup",
    "fifa.world",
    "fifa.worldq.conmebol",
    "fifa.worldq.uefa",
    "fifa.worldq.concacaf",
    "conmebol.america",
    "uefa.euro",
    "uefa.nations",
    "fifa.friendly",
]

# ==============================================================================
# SERVIDOR 3: OPENLIGADB (Respaldo Europeo Gratuito sin API Key)
# ==============================================================================
LIGAS_OPENLIGADB = {
    "bl1": "Bundesliga (Alemania)",
    "bl2": "2. Bundesliga (Alemania)",
    "ucl": "UEFA Champions League",
}

# ==============================================================================
# OTROS DEPORTES (Básquetbol, Tenis, MMA)
# ==============================================================================
CONFIG_OTROS_DEPORTES = {
    "basquetbol": [
        ("basketball", "nba", "NBA"),
        ("basketball", "wnba", "WNBA"),
        ("basketball", "mens-college-basketball", "NCAA Básquetbol"),
        ("basketball", "eur.1", "Euroliga"),
    ],
    "tenis": [
        ("tennis", "atp", "ATP Tour"),
        ("tennis", "wta", "WTA Tour"),
    ],
    "mma": [
        ("mma", "ufc", "UFC"),
    ],
}

ALIAS_EQUIPOS = {
    "man united": "manchester united",
    "man city": "manchester city",
    "nottm forest": "nottingham forest",
    "ath madrid": "atletico madrid",
    "ath bilbao": "athletic club",
    "betis": "real betis",
    "sociedad": "real sociedad",
    "vallecano": "rayo vallecano",
    "espanol": "espanyol",
    "sp gijon": "sporting gijon",
    "paris sg": "paris saint germain",
    "ein frankfurt": "eintracht frankfurt",
    "mgladbach": "borussia monchengladbach",
    "leverkusen": "bayer leverkusen",
    "dortmund": "borussia dortmund",
    "wolves": "wolverhampton wanderers",
    "newcastle": "newcastle united",
    "west ham": "west ham united",
    "tottenham": "tottenham hotspur",
    "brighton": "brighton hove albion",
    "inter": "internazionale",
    "ac milan": "milan",
    "sp lisbon": "sporting cp",
}


def asegurar_directorios():
    for carpeta in [DATA_DIR, "futbol", "basquetbol", "tenis", "mma"]:
        ruta = DATA_DIR if carpeta == DATA_DIR else os.path.join(DATA_DIR, carpeta)
        os.makedirs(ruta, exist_ok=True)


def obtener_json(url, timeout=15, reintentos=3):
    for intento in range(reintentos):
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                time.sleep(2.0 * (intento + 1))
            elif intento < reintentos - 1:
                time.sleep(0.8 * (intento + 1))
        except Exception:
            if intento < reintentos - 1:
                time.sleep(0.8 * (intento + 1))
    return None


def obtener_texto(url, timeout=20, reintentos=3):
    for intento in range(reintentos):
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                try:
                    return raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    return raw.decode("latin-1")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if intento < reintentos - 1:
                time.sleep(1.0 * (intento + 1))
        except Exception:
            if intento < reintentos - 1:
                time.sleep(1.0 * (intento + 1))
    return None


def normalizar_texto(texto):
    if not texto:
        return ""
    s = unicodedata.normalize("NFD", str(texto)).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-zA-Z0-9\s]", "", s).lower().strip()
    s = re.sub(r"\s+", " ", s)
    return ALIAS_EQUIPOS.get(s, s)


def clave_deduplicacion(fila):
    fecha_dia = (fila.get("fecha_utc") or "")[:10]
    return (
        fila.get("deporte", ""),
        fila.get("liga", ""),
        fecha_dia,
        normalizar_texto(fila.get("local", "")),
        normalizar_texto(fila.get("visitante", "")),
    )


def a_float_seguro(val):
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return round(num, 2) if num > 1.0 else None
    except (ValueError, TypeError):
        return None


def americana_a_decimal(cuota):
    if cuota is None:
        return None
    try:
        c = float(cuota)
        if c == 0:
            return None
        if c > 0:
            return round(1.0 + (c / 100.0), 2)
        return round(1.0 + (100.0 / abs(c)), 2)
    except (ValueError, TypeError):
        return None


def calcular_mejores_cuotas(cuotas_casas, linea_totales=None):
    mejor_l, mejor_e, mejor_v = None, None, None
    for c in cuotas_casas:
        if c.get("local") and (mejor_l is None or c["local"] > mejor_l):
            mejor_l = c["local"]
        if c.get("empate") and (mejor_e is None or c["empate"] > mejor_e):
            mejor_e = c["empate"]
        if c.get("visitante") and (mejor_v is None or c["visitante"] > mejor_v):
            mejor_v = c["visitante"]
    return mejor_l, mejor_e, mejor_v, linea_totales


# ==============================================================================
# PARSER SERVIDOR 1: FOOTBALL-DATA.CO.UK
# ==============================================================================
def parsear_fecha_fd(fecha_str, hora_str=""):
    if not fecha_str:
        return None
    fecha_str = fecha_str.strip()
    hora_str = (hora_str or "15:00").strip()
    if not re.match(r"^\d{1,2}:\d{2}$", hora_str):
        hora_str = "15:00"
    if len(hora_str) == 4:
        hora_str = "0" + hora_str

    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            dt = datetime.datetime.strptime(fecha_str, fmt)
            return f"{dt.strftime('%Y-%m-%d')}T{hora_str}:00Z"
        except ValueError:
            continue
    return None


def descargar_football_data():
    resultados = []
    ahora_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    urls = []

    for temp in TEMPORADAS_FD:
        for div, nombre_liga in LIGAS_FD_EUROPA.items():
            urls.append((f"https://www.football-data.co.uk/mmz4281/{temp}/{div}.csv", div, nombre_liga))

    for code, nombre_liga in LIGAS_FD_EXTRA.items():
        urls.append((f"https://www.football-data.co.uk/new/{code}.csv", code, nombre_liga))

    def procesar_csv_url(item):
        url, code, nombre_liga = item
        contenido = obtener_texto(url)
        if not contenido:
            return []
        filas_local = []
        lector = csv.DictReader(io.StringIO(contenido))
        for row in lector:
            local = (row.get("HomeTeam") or row.get("Home") or "").strip()
            visitante = (row.get("AwayTeam") or row.get("Away") or "").strip()
            if not local or not visitante:
                continue

            fecha_utc = parsear_fecha_fd(row.get("Date"), row.get("Time"))
            if not fecha_utc:
                continue
            anio = int(fecha_utc[:4])
            if anio not in ANIOS_HISTORICOS:
                continue

            goles_l = row.get("FTHG") if row.get("FTHG") not in (None, "") else row.get("HG")
            goles_v = row.get("FTAG") if row.get("FTAG") not in (None, "") else row.get("AG")
            try:
                ml = int(float(goles_l))
                mv = int(float(goles_v))
            except (ValueError, TypeError):
                continue

            cuotas_casas = []
            b365_h = a_float_seguro(row.get("B365H"))
            b365_d = a_float_seguro(row.get("B365D"))
            b365_a = a_float_seguro(row.get("B365A"))
            b365_over = a_float_seguro(row.get("B365>2.5"))
            linea_totales = 2.5 if b365_over else None

            if any([b365_h, b365_d, b365_a]):
                cuotas_casas.append(
                    {
                        "casa": "Bet365",
                        "local": b365_h,
                        "empate": b365_d,
                        "visitante": b365_a,
                        "totales": f"O/U 2.5 (Over {b365_over})" if b365_over else None,
                    }
                )

            ps_h = a_float_seguro(row.get("PSH") or row.get("PSCH"))
            ps_d = a_float_seguro(row.get("PSD") or row.get("PSCD"))
            ps_a = a_float_seguro(row.get("PSA") or row.get("PSCA"))
            if any([ps_h, ps_d, ps_a]):
                cuotas_casas.append(
                    {
                        "casa": "Pinnacle",
                        "local": ps_h,
                        "empate": ps_d,
                        "visitante": ps_a,
                        "totales": None,
                    }
                )

            wh_h = a_float_seguro(row.get("WHH"))
            wh_d = a_float_seguro(row.get("WHD"))
            wh_a = a_float_seguro(row.get("WHA"))
            if any([wh_h, wh_d, wh_a]):
                cuotas_casas.append(
                    {
                        "casa": "William Hill",
                        "local": wh_h,
                        "empate": wh_d,
                        "visitante": wh_a,
                        "totales": None,
                    }
                )

            if not cuotas_casas:
                avg_h = a_float_seguro(row.get("AvgH"))
                avg_d = a_float_seguro(row.get("AvgD"))
                avg_a = a_float_seguro(row.get("AvgA"))
                if any([avg_h, avg_d, avg_a]):
                    cuotas_casas.append(
                        {
                            "casa": "Promedio Mercado",
                            "local": avg_h,
                            "empate": avg_d,
                            "visitante": avg_a,
                            "totales": None,
                        }
                    )

            mejor_l, mejor_e, mejor_v, linea = calcular_mejores_cuotas(cuotas_casas, linea_totales)
            eid = f"fd_{code}_{fecha_utc[:10].replace('-', '')}_{normalizar_texto(local)[:10]}_{normalizar_texto(visitante)[:10]}"

            filas_local.append(
                {
                    "event_id": eid,
                    "deporte": "futbol",
                    "liga": nombre_liga,
                    "fecha_utc": fecha_utc,
                    "estado": "finalizado",
                    "detalle_estado": "Finalizado (Football-Data)",
                    "local": local,
                    "visitante": visitante,
                    "marcador_local": ml,
                    "marcador_visitante": mv,
                    "cuotas_casas": json.dumps(cuotas_casas, ensure_ascii=False),
                    "mejor_cuota_local": mejor_l,
                    "mejor_cuota_empate": mejor_e,
                    "mejor_cuota_visitante": mejor_v,
                    "linea_totales": linea,
                    "actualizado_utc": ahora_iso,
                }
            )
        return filas_local

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        for bloque in executor.map(procesar_csv_url, urls):
            resultados.extend(bloque)

    return resultados


# ==============================================================================
# PARSER SERVIDOR 3: OPENLIGADB (Bundesliga 1, Bundesliga 2, Champions League)
# ==============================================================================
def descargar_openligadb():
    resultados = []
    ahora_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    temporadas = ["2023", "2024", "2025", "2026"]

    for slug, nombre_liga in LIGAS_OPENLIGADB.items():
        for temp in temporadas:
            url = f"https://api.openligadb.de/getmatchdata/{slug}/{temp}"
            data = obtener_json(url, timeout=15)
            if not isinstance(data, list):
                continue
            for m in data:
                fecha_raw = m.get("matchDateTimeUTC") or ""
                if not fecha_raw or len(fecha_raw) < 10:
                    continue
                anio = int(fecha_raw[:4])
                if anio not in ANIOS_HISTORICOS:
                    continue
                fecha_utc = fecha_raw if fecha_raw.endswith("Z") else fecha_raw + "Z"

                t1 = m.get("team1") or {}
                t2 = m.get("team2") or {}
                local = (t1.get("teamName") or "").strip()
                visitante = (t2.get("teamName") or "").strip()
                if not local or not visitante:
                    continue

                finalizado = bool(m.get("matchIsFinished"))
                ml, mv = None, None
                for res in m.get("matchResults") or []:
                    if res.get("resultTypeID") == 2:
                        ml = res.get("pointsTeam1")
                        mv = res.get("pointsTeam2")
                        break
                if ml is None and (m.get("matchResults") or []):
                    ultimo = m["matchResults"][-1]
                    ml = ultimo.get("pointsTeam1")
                    mv = ultimo.get("pointsTeam2")

                estado = "finalizado" if (finalizado and ml is not None) else "proximo"
                resultados.append(
                    {
                        "event_id": f"oldb_{m.get('matchID')}",
                        "deporte": "futbol",
                        "liga": nombre_liga,
                        "fecha_utc": fecha_utc,
                        "estado": estado,
                        "detalle_estado": "Finalizado (OpenLigaDB)" if estado == "finalizado" else "Programado",
                        "local": local,
                        "visitante": visitante,
                        "marcador_local": ml,
                        "marcador_visitante": mv,
                        "cuotas_casas": "[]",
                        "mejor_cuota_local": None,
                        "mejor_cuota_empate": None,
                        "mejor_cuota_visitante": None,
                        "linea_totales": None,
                        "actualizado_utc": ahora_iso,
                    }
                )
    return resultados


# ==============================================================================
# PARSER SERVIDOR 2: ESPN API (Rango de fechas para evitar saturación)
# ==============================================================================
def extraer_cuotas_espn(deporte_api, liga_api, event_id, comp):
    cuotas_casas = []
    linea_totales = None

    odds_list = comp.get("odds") or []
    if not odds_list:
        url_odds = (
            f"https://sports.core.api.espn.com/v2/sports/{deporte_api}/leagues/{liga_api}"
            f"/events/{event_id}/competitions/{event_id}/odds"
        )
        data_odds = obtener_json(url_odds, timeout=10, reintentos=2)
        if data_odds and isinstance(data_odds.get("items"), list):
            odds_list = data_odds["items"]

    for item in odds_list:
        if not isinstance(item, dict):
            continue
        prov = item.get("provider") or {}
        nombre_casa = prov.get("name") or prov.get("displayName") or "Casa ESPN"

        home_odds = item.get("homeTeamOdds") or {}
        away_odds = item.get("awayTeamOdds") or {}
        draw_odds = item.get("drawOdds") or {}

        c_local = americana_a_decimal(home_odds.get("moneyLine"))
        c_visit = americana_a_decimal(away_odds.get("moneyLine"))
        c_empate = americana_a_decimal(draw_odds.get("moneyLine"))

        over_under = item.get("overUnder")
        if over_under is not None and linea_totales is None:
            try:
                linea_totales = float(over_under)
            except (ValueError, TypeError):
                pass

        if any([c_local, c_empate, c_visit, over_under]):
            cuotas_casas.append(
                {
                    "casa": nombre_casa,
                    "local": c_local,
                    "empate": c_empate,
                    "visitante": c_visit,
                    "totales": f"O/U {over_under}" if over_under is not None else None,
                }
            )

    mejor_l, mejor_e, mejor_v, linea = calcular_mejores_cuotas(cuotas_casas, linea_totales)
    return cuotas_casas, mejor_l, mejor_e, mejor_v, linea


def parsear_evento_espn(evento, deporte_es, deporte_api, liga_api, nombre_liga, buscar_cuotas=False):
    ahora_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    event_id = str(evento.get("id", ""))
    fecha_utc = evento.get("date", "")
    if not event_id or not fecha_utc:
        return None

    comps = evento.get("competitions") or []
    if not comps:
        return None
    comp = comps[0]

    status_obj = (comp.get("status") or evento.get("status") or {}).get("type") or {}
    state = status_obj.get("state", "pre")
    detalle_estado = status_obj.get("shortDetail") or status_obj.get("description") or ""

    if state == "post":
        estado = "finalizado"
    elif state == "in":
        estado = "en_vivo"
    else:
        estado = "proximo"

    competitors = comp.get("competitors") or []
    local, visitante = "", ""
    marcador_local, marcador_visitante = None, None

    if len(competitors) >= 2:
        home_comp = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away_comp = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

        local = (home_comp.get("team") or home_comp.get("athlete") or {}).get("displayName", "").strip()
        visitante = (away_comp.get("team") or away_comp.get("athlete") or {}).get("displayName", "").strip()

        if estado in ("finalizado", "en_vivo"):
            try:
                marcador_local = int(float(home_comp.get("score")))
            except (ValueError, TypeError):
                marcador_local = None
            try:
                marcador_visitante = int(float(away_comp.get("score")))
            except (ValueError, TypeError):
                marcador_visitante = None

    if not local or not visitante:
        nombre_ev = evento.get("name", "")
        if " vs " in nombre_ev:
            partes = nombre_ev.split(" vs ", 1)
            local, visitante = partes[0].strip(), partes[1].strip()
        elif " at " in nombre_ev:
            partes = nombre_ev.split(" at ", 1)
            visitante, local = partes[0].strip(), partes[1].strip()

    if not local or not visitante:
        return None

    cuotas_casas = []
    mejor_l, mejor_e, mejor_v, linea_totales = None, None, None, None
    if buscar_cuotas and estado in ("proximo", "en_vivo"):
        cuotas_casas, mejor_l, mejor_e, mejor_v, linea_totales = extraer_cuotas_espn(
            deporte_api, liga_api, event_id, comp
        )

    return {
        "event_id": f"espn_{event_id}",
        "deporte": deporte_es,
        "liga": nombre_liga,
        "fecha_utc": fecha_utc,
        "estado": estado,
        "detalle_estado": detalle_estado,
        "local": local,
        "visitante": visitante,
        "marcador_local": marcador_local,
        "marcador_visitante": marcador_visitante,
        "cuotas_casas": json.dumps(cuotas_casas, ensure_ascii=False),
        "mejor_cuota_local": mejor_l,
        "mejor_cuota_empate": mejor_e,
        "mejor_cuota_visitante": mejor_v,
        "linea_totales": linea_totales,
        "actualizado_utc": ahora_iso,
    }


def consultar_rango_espn(deporte_es, deporte_api, liga_api, nombre_liga, fecha_ini, fecha_fin, buscar_cuotas=False):
    rango = f"{fecha_ini.strftime('%Y%m%d')}-{fecha_fin.strftime('%Y%m%d')}"
    url = (
        f"https://site.api.espn.com/apis/site/v2/sports/{deporte_api}/{liga_api}"
        f"/scoreboard?dates={rango}&limit=500"
    )
    data = obtener_json(url, timeout=15)
    if not data:
        return []

    filas = []
    # Tenis agrupa eventos dentro de groupings -> competitions
    if deporte_es == "tenis":
        for ev in data.get("events") or []:
            torneo = ev.get("name") or nombre_liga
            for grp in ev.get("groupings") or []:
                for comp in grp.get("competitions") or []:
                    pseudo_ev = {
                        "id": comp.get("id"),
                        "date": comp.get("date") or ev.get("date"),
                        "status": comp.get("status"),
                        "competitions": [comp],
                    }
                    fila = parsear_evento_espn(
                        pseudo_ev, deporte_es, deporte_api, liga_api, torneo, buscar_cuotas=buscar_cuotas
                    )
                    if fila:
                        filas.append(fila)
    else:
        for ev in data.get("events") or []:
            fila = parsear_evento_espn(
                ev, deporte_es, deporte_api, liga_api, nombre_liga, buscar_cuotas=buscar_cuotas
            )
            if fila:
                filas.append(fila)
    return filas


def descargar_ventana_activa_espn():
    ahora = datetime.datetime.now(datetime.timezone.utc).date()
    f_ini = ahora - datetime.timedelta(days=15)
    f_fin = ahora + datetime.timedelta(days=10)

    tareas = []
    for slug, nombre_liga in LIGAS_FUTBOL_ESPN.items():
        tareas.append(("futbol", "soccer", slug, nombre_liga))

    for deporte_es, lista_ligas in CONFIG_OTROS_DEPORTES.items():
        for dep_api, slug, nombre_liga in lista_ligas:
            tareas.append((deporte_es, dep_api, slug, nombre_liga))

    resultados = []

    def ejecutar_tarea(t):
        dep_es, dep_api, slug, n_liga = t
        return consultar_rango_espn(dep_es, dep_api, slug, n_liga, f_ini, f_fin, buscar_cuotas=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        for bloque in executor.map(ejecutar_tarea, tareas):
            resultados.extend(bloque)

    return resultados


def descargar_historico_espn(cache_completado):
    ahora = datetime.datetime.now(datetime.timezone.utc).date()
    resultados = []

    # 1. Fútbol (ligas sin CSV en Football-Data + 19 torneos internacionales)
    tareas_hist = []
    for slug in SLUGS_HISTORICO_ESPN:
        nombre_liga = LIGAS_FUTBOL_ESPN[slug]
        for anio in ANIOS_HISTORICOS:
            clave_cache = f"futbol_{slug}_{anio}"
            if anio < ahora.year and cache_completado.get(clave_cache):
                continue
            tareas_hist.append(("futbol", "soccer", slug, nombre_liga, anio, clave_cache))

    # 2. Básquetbol, Tenis y MMA
    for deporte_es, lista_ligas in CONFIG_OTROS_DEPORTES.items():
        for dep_api, slug, nombre_liga in lista_ligas:
            for anio in ANIOS_HISTORICOS:
                clave_cache = f"{deporte_es}_{slug}_{anio}"
                if anio < ahora.year and cache_completado.get(clave_cache):
                    continue
                tareas_hist.append((deporte_es, dep_api, slug, nombre_liga, anio, clave_cache))

    def procesar_anio(tarea):
        dep_es, dep_api, slug, nombre_liga, anio, clave_cache = tarea
        filas_anio = []
        f_inicio = datetime.date(anio, 1, 1)
        f_limite = min(datetime.date(anio, 12, 31), ahora)
        cursor = f_inicio
        while cursor <= f_limite:
            fin_bloque = min(cursor + datetime.timedelta(days=45), f_limite)
            filas_anio.extend(
                consultar_rango_espn(dep_es, dep_api, slug, nombre_liga, cursor, fin_bloque, buscar_cuotas=False)
            )
            cursor = fin_bloque + datetime.timedelta(days=1)
        return clave_cache, anio, filas_anio

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        for clave_cache, anio, filas_anio in executor.map(procesar_anio, tareas_hist):
            resultados.extend(filas_anio)
            if anio < ahora.year and len(filas_anio) > 0:
                cache_completado[clave_cache] = True

    return resultados


# ==============================================================================
# BASE DE DATOS SQLITE, DEDUPLICACIÓN Y EXPORTACIÓN CSV/JSON
# ==============================================================================
def inicializar_sqlite():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS partidos (
            event_id TEXT PRIMARY KEY,
            deporte TEXT,
            liga TEXT,
            fecha_utc TEXT,
            estado TEXT,
            detalle_estado TEXT,
            local TEXT,
            visitante TEXT,
            marcador_local INTEGER,
            marcador_visitante INTEGER,
            cuotas_casas TEXT,
            mejor_cuota_local REAL,
            mejor_cuota_empate REAL,
            mejor_cuota_visitante REAL,
            linea_totales REAL,
            actualizado_utc TEXT
        )
        """
    )
    conn.commit()
    return conn


def cargar_existentes_sqlite(conn):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNAS)} FROM partidos")
    filas = []
    for row in cur.fetchall():
        filas.append(dict(zip(COLUMNAS, row)))
    return filas


def fusionar_registros(existente, nuevo):
    # Priorizar el registro con marcador finalizado o más casas de apuestas
    res = dict(existente)
    if nuevo.get("estado") == "finalizado" and existente.get("estado") != "finalizado":
        res["estado"] = "finalizado"
        res["detalle_estado"] = nuevo.get("detalle_estado") or res["detalle_estado"]
        res["marcador_local"] = nuevo.get("marcador_local")
        res["marcador_visitante"] = nuevo.get("marcador_visitante")
    elif nuevo.get("estado") == "en_vivo" and existente.get("estado") == "proximo":
        res["estado"] = "en_vivo"
        res["detalle_estado"] = nuevo.get("detalle_estado") or res["detalle_estado"]
        res["marcador_local"] = nuevo.get("marcador_local")
        res["marcador_visitante"] = nuevo.get("marcador_visitante")

    if res.get("marcador_local") is None and nuevo.get("marcador_local") is not None:
        res["marcador_local"] = nuevo["marcador_local"]
    if res.get("marcador_visitante") is None and nuevo.get("marcador_visitante") is not None:
        res["marcador_visitante"] = nuevo["marcador_visitante"]

    try:
        cuotas_act = json.loads(res.get("cuotas_casas") or "[]")
    except Exception:
        cuotas_act = []
    try:
        cuotas_nva = json.loads(nuevo.get("cuotas_casas") or "[]")
    except Exception:
        cuotas_nva = []

    if len(cuotas_nva) > len(cuotas_act):
        res["cuotas_casas"] = nuevo["cuotas_casas"]
        res["mejor_cuota_local"] = nuevo.get("mejor_cuota_local")
        res["mejor_cuota_empate"] = nuevo.get("mejor_cuota_empate")
        res["mejor_cuota_visitante"] = nuevo.get("mejor_cuota_visitante")
        res["linea_totales"] = nuevo.get("linea_totales") or res.get("linea_totales")

    res["actualizado_utc"] = nuevo.get("actualizado_utc") or res.get("actualizado_utc")
    return res


def guardar_sqlite_y_archivos(todos_los_partidos):
    conn = inicializar_sqlite()
    cur = conn.cursor()

    cur.execute("DELETE FROM partidos")
    placeholders = ", ".join(["?"] * len(COLUMNAS))
    sql_insert = f"INSERT OR REPLACE INTO partidos ({', '.join(COLUMNAS)}) VALUES ({placeholders})"

    valores = [tuple(p.get(col) for col in COLUMNAS) for p in todos_los_partidos]
    cur.executemany(sql_insert, valores)
    conn.commit()
    conn.close()

    resumen = {
        "actualizado_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_partidos": len(todos_los_partidos),
        "deportes": {},
    }

    for deporte in ["futbol", "basquetbol", "tenis", "mma"]:
        carpeta_dep = os.path.join(DATA_DIR, deporte)
        partidos_dep = [p for p in todos_los_partidos if p.get("deporte") == deporte]
        partidos_dep.sort(key=lambda x: x.get("fecha_utc") or "")

        proximos = [p for p in partidos_dep if p.get("estado") in ("proximo", "en_vivo")]
        finalizados = [p for p in partidos_dep if p.get("estado") == "finalizado"]

        with open(os.path.join(carpeta_dep, "proximos.json"), "w", encoding="utf-8") as f:
            json.dump(proximos, f, ensure_ascii=False, indent=2)

        escribir_csv(os.path.join(carpeta_dep, "proximos.csv"), proximos)

        conteo_anios = {}
        for anio in ANIOS_HISTORICOS:
            prefijo = f"{anio}-"
            del_anio = [p for p in finalizados if (p.get("fecha_utc") or "").startswith(prefijo)]
            escribir_csv(os.path.join(carpeta_dep, f"resultados_{anio}.csv"), del_anio)
            conteo_anios[str(anio)] = len(del_anio)

        ligas_unicas = sorted(list({p.get("liga") for p in partidos_dep if p.get("liga")}))
        resumen["deportes"][deporte] = {
            "proximos": len(proximos),
            "finalizados_por_anio": conteo_anios,
            "total_ligas": len(ligas_unicas),
            "ligas": ligas_unicas,
        }

    with open(os.path.join(DATA_DIR, "resumen.json"), "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=2)

    return resumen


def escribir_csv(ruta, filas):
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNAS)
        writer.writeheader()
        for fila in filas:
            writer.writerow({col: fila.get(col) for col in COLUMNAS})


def main():
    inicio = time.time()
    asegurar_directorios()

    cache_completado = {}
    if os.path.exists(CACHE_HISTORIAL_PATH):
        try:
            with open(CACHE_HISTORIAL_PATH, "r", encoding="utf-8") as f:
                cache_completado = json.load(f)
        except Exception:
            cache_completado = {}

    conn = inicializar_sqlite()
    existentes = cargar_existentes_sqlite(conn)
    conn.close()

    indice_maestro = {}
    for fila in existentes:
        indice_maestro[clave_deduplicacion(fila)] = fila

    print("1/4 Descargando histórico y cuotas multi-casa desde Football-Data.co.uk...")
    datos_fd = descargar_football_data()
    print(f"    -> {len(datos_fd)} partidos obtenidos desde Football-Data.co.uk")

    print("2/4 Descargando respaldo europeo desde OpenLigaDB...")
    datos_oldb = descargar_openligadb()
    print(f"    -> {len(datos_oldb)} partidos obtenidos desde OpenLigaDB")

    print("3/4 Descargando cartelera activa y cuotas en vivo desde ESPN (Top 25 Ligas + Internacionales)...")
    datos_espn_activos = descargar_ventana_activa_espn()
    print(f"    -> {len(datos_espn_activos)} partidos activos obtenidos desde ESPN")

    print("4/4 Descargando histórico incremental (2024-2026) de torneos internacionales y ligas extra...")
    datos_espn_hist = descargar_historico_espn(cache_completado)
    print(f"    -> {len(datos_espn_hist)} partidos históricos obtenidos desde ESPN")

    # Fusionar respetando prioridad: Football-Data (cuotas históricas) -> OpenLigaDB -> ESPN
    for lote in [datos_fd, datos_oldb, datos_espn_hist, datos_espn_activos]:
        for fila in lote:
            clave = clave_deduplicacion(fila)
            if clave in indice_maestro:
                indice_maestro[clave] = fusionar_registros(indice_maestro[clave], fila)
            else:
                indice_maestro[clave] = fila

    todos = list(indice_maestro.values())
    resumen = guardar_sqlite_y_archivos(todos)

    with open(CACHE_HISTORIAL_PATH, "w", encoding="utf-8") as f:
        json.dump(cache_completado, f, ensure_ascii=False, indent=2)

    duracion = round(time.time() - inicio, 1)
    print(f"\nActualización completada en {duracion}s. Resumen:")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
