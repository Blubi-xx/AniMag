"""Búsqueda de vídeo/audio de openings y endings.

1) AnimeThemes (API gratuita, vídeos limpios .webm y audio .ogg).
2) Si el anime es muy reciente o de nicho y no aparece, respaldo en YouTube para
   devolver un youtube_id que se reproduce embebido.

Todo es tolerante a fallos: cualquier error de red de una fuente pasa a la siguiente.
Opcional: define la variable de entorno YOUTUBE_API_KEY para usar la API oficial de YouTube
en lugar de leer la página de resultados (más estable).
"""
import asyncio
import difflib
import json
import os
import re
import threading
import time
import unicodedata

ANIMETHEMES = "https://api.animethemes.moe"
JIKAN = "https://api.jikan.moe/v4"
INCLUDE_ANIMETHEMES = (
    "animesynonyms,animethemes.song.artists,"
    "animethemes.animethemeentries.videos.audio"
)
# nombres de relaciones de las versiones más nuevas de la API (por si la anterior se rechaza con 400)
INCLUDE_ANIMETHEMES_NUEVO = (
    "synonyms,animethemes.song.performances.artist,"
    "animethemes.animethemeentries.videos.audio"
)
YOUTUBE_RESULTADOS = "https://www.youtube.com/results"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3/search"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AniMag/1.0", "Accept-Language": "es,en;q=0.8"}

_CACHE: dict = {}
_TTL = 6 * 3600


def cliente_http(timeout: float = 8.0, conexion: float = 15.0):
    """httpx.AsyncClient que conecta SOLO por IPv4 (en muchos VPS el IPv6 se cuelga hasta dar ConnectTimeout con Jikan/AniList)
    y que espera hasta `conexion` s a conectar."""
    import httpx
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=conexion), follow_redirects=True, headers=UA,
                             transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=1))


# ---------------------------------------------------------------- consulta a la API de AnimeThemes
# Los nombres de las relaciones cambian entre versiones de la API (song.artists ↔ song.performances.artist, animesynonyms ↔ synonyms):
# si una API rechaza un include con 400, se prueba el siguiente, de más a menos completo. El último es el mínimo y siempre vale.
_INCLUDES_AT = [
    INCLUDE_ANIMETHEMES,
    INCLUDE_ANIMETHEMES_NUEVO,
    "animethemes.song.artists,animethemes.animethemeentries.videos",
    "animethemes.song.performances.artist,animethemes.animethemeentries.videos",
    "animethemes.song,animethemes.animethemeentries.videos",
]
_VARIANTES_ANIME = [("/anime", inc) for inc in _INCLUDES_AT] + [("/api/anime", _INCLUDES_AT[0]), ("/api/anime", _INCLUDES_AT[-1])]
_VARIANTE_BUENA = None  # la combinación ruta+include que funcionó, para no volver a probar las demás
_FILTROS_NO: set = set()  # parámetros filter[...] que la API rechazó con un include ya conocido como bueno

MODO_MASIVO = False  # rellenar_temas.py lo activa: ante 429/503 espera y reintenta en vez de desactivar la fuente 2 minutos
DEPURAR = False      # rellenar_temas.py --diagnostico: imprime cada petición y su resultado
_FALLOS: dict = {}
_AVISADOS: set = set()


def _dbg(*a):
    if DEPURAR:
        print("[dbg]", *a)


def _fallo_api(clave: str) -> bool:
    """Anota un fallo de la API; True cuando son 3 seguidos y toca saltársela un rato (nunca en modo masivo)."""
    if MODO_MASIVO:
        return False
    _FALLOS[clave] = _FALLOS.get(clave, 0) + 1
    return _FALLOS[clave] >= 3


def _api_ok(clave: str):
    _FALLOS[clave] = 0


def _avisar_http(api: str, r, url: str, params: dict):
    """Imprime (una vez por tipo de error, o siempre en --diagnostico) el status y el cuerpo del error de una API."""
    params = params or {}
    clave = (api, r.status_code, url, tuple(sorted(k for k in params if k != "q")), params.get("include"))
    if clave in _AVISADOS and not DEPURAR:
        return
    _AVISADOS.add(clave)
    cuerpo = re.sub(r"\s+", " ", str(getattr(r, "text", "") or ""))[:300]
    print(f"[Música aviso] {api} HTTP {r.status_code} en {url} "
          f"{ {k: v for k, v in params.items() if k != 'include'} } include={params.get('include')}: {cuerpo}")


PAUSA_CONSULTAS = 0.0   # segundos mínimos entre consultas a AnimeThemes (rellenar_temas.py lo sube a 0.4)
_ULTIMA: dict = {}      # host -> instante de la última consulta
_SCRAPER = None
_BLOQUEO_SCRAPER = threading.Lock()  # una sesión de requests no es segura entre hilos: las peticiones se turnan
_AVISADO_CLOUDSCRAPER = False
_AT_CAIDO_HASTA = 0.0   # tras un fallo de AnimeThemes (503…) se salta durante un rato y se va directo al respaldo
_PAUSA_CAIDO = 120.0


class _SinRespuesta:
    """Respuesta vacía cuando ni siquiera hubo conexión (equivale a status 0)."""
    status_code = 0
    headers: dict = {}
    text = ""

    def json(self):
        raise ValueError("sin respuesta")


# peticiones máximas por minuto con margen bajo el límite de cada API (AnimeThemes 90/min, Jikan 60/min y 3/s, AniList 90/min)
_LIMITE_MINUTO = {"animethemes": 80, "jikan": 50, "anilist": 75}
_RECIENTES: dict = {}


async def _pausa(host: str, minimo: float = 0.0):
    """Espacia las peticiones a un host y garantiza que no se pasa de su límite por minuto (evita los 429)."""
    espera = _ULTIMA.get(host, 0.0) + max(minimo, PAUSA_CONSULTAS) - time.monotonic()
    if espera > 0:
        await asyncio.sleep(espera)
    tope = _LIMITE_MINUTO.get(host)
    if tope:
        cola = _RECIENTES.setdefault(host, [])
        while True:
            ahora = time.monotonic()
            while cola and ahora - cola[0] > 60.0:
                cola.pop(0)
            if len(cola) < tope:
                break
            await asyncio.sleep(cola[0] + 60.0 - ahora + 0.05)
        cola.append(time.monotonic())
    _ULTIMA[host] = time.monotonic()


UA_NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36")
HEADERS_AT = {
    "User-Agent": UA_NAVEGADOR,
    "Accept": "application/vnd.api+json, application/json;q=0.9, */*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Referer": "https://animethemes.moe/",
    "Origin": "https://animethemes.moe",
}
_AVISADOS_TRANSPORTE: set = set()


def _get_curl_cffi(url: str, params: dict):
    """Bloqueante: GET con curl_cffi, que imita la huella TLS de Chrome (Cloudflare rechaza la de Python/httpx)."""
    from curl_cffi import requests as cr  # pip install curl_cffi
    return cr.get(url, params=params, headers=HEADERS_AT, impersonate="chrome", timeout=20)


def _get_cloudscraper(url: str, params: dict):
    """Bloqueante: GET con cloudscraper, que resuelve el reto de Cloudflare que rechaza a httpx con 503."""
    global _SCRAPER
    with _BLOQUEO_SCRAPER:
        if _SCRAPER is None:
            import cloudscraper
            _SCRAPER = cloudscraper.create_scraper()
        return _SCRAPER.get(url, params=params, timeout=20,
                            headers={k: v for k, v in HEADERS_AT.items() if k != "User-Agent"})


def _es_reto_cloudflare(r) -> bool:
    """503/403 con la página de comprobación de Cloudflare (HTML con script), no un error de la API."""
    if getattr(r, "status_code", 0) not in (403, 503):
        return False
    cuerpo = str(getattr(r, "text", "") or "")[:3000].lower()
    return bool(re.search(r"<script|just a moment|cf-chl|cf_chl|challenge|cloudflare|attention required", cuerpo))


async def _peticion_at(client, url: str, params: dict):
    """GET a api.animethemes.moe. Prueba curl_cffi (si está instalado), después cloudscraper y por último httpx con cabeceras
    de navegador; pasa al siguiente transporte solo si el anterior recibe el reto de Cloudflare o falla."""
    await _pausa("animethemes")
    ultimo = None
    for nombre, fn in (("curl_cffi", _get_curl_cffi), ("cloudscraper", _get_cloudscraper)):
        try:
            r = await asyncio.to_thread(fn, url, params)
        except ImportError:
            if nombre not in _AVISADOS_TRANSPORTE:
                _AVISADOS_TRANSPORTE.add(nombre)
                extra = " (recomendado: Cloudflare bloquea la huella TLS de Python)" if nombre == "curl_cffi" else ""
                print(f"[Música aviso] {nombre} no está instalado (pip install {nombre}){extra}.")
            continue
        except Exception as e:  # timeout, DNS…
            print(f"[Música aviso] AnimeThemes ({nombre}): {type(e).__name__}: {str(e)[:120]}")
            ultimo = _SinRespuesta()
            continue
        _dbg(f"AnimeThemes vía {nombre}: HTTP {r.status_code}")
        if _es_reto_cloudflare(r):
            ultimo = r
            continue
        return r
    if ultimo is not None:
        return ultimo
    return await client.get(url, params=params, headers=HEADERS_AT)  # ningún transporte instalado


async def _get_json(client, url: str, params: dict):
    """GET a AnimeThemes. Ante 429 espera (Retry-After) y reintenta una vez; en modo masivo reintenta también 5xx / sin respuesta
    con esperas de 5, 15 y 30 s. Muestra el status y el cuerpo de cualquier error. Devuelve (status, json | None)."""
    reintentables = (0, 429, 500, 502, 503, 504) if MODO_MASIVO else (429,)
    esperas = [5.0, 15.0, 30.0] if MODO_MASIVO else [2.0]
    global _AT_CAIDO_HASTA
    for intento in range(len(esperas) + 1):
        r = await _peticion_at(client, url, params)
        if _es_reto_cloudflare(r):  # bloqueo por IP/huella: reintentar no sirve; AnimeThemes se salta y se usan Jikan y AnisongDB
            if time.time() >= _AT_CAIDO_HASTA:
                print("[Música aviso] Cloudflare bloquea AnimeThemes desde esta conexión (503 con reto de JavaScript): "
                      "se usan AnisongDB y Jikan. Con «pip install curl_cffi» suele pasar el bloqueo.")
            _AT_CAIDO_HASTA = time.time() + (1800.0 if MODO_MASIVO else _PAUSA_CAIDO)
            return r.status_code, None
        if r.status_code in reintentables and intento < len(esperas):
            espera = esperas[intento]
            if r.status_code == 429:
                try:
                    espera = max(1.0, min(float(r.headers.get("Retry-After", espera)), 30.0))
                except (TypeError, ValueError, AttributeError):
                    pass
            _dbg(f"AnimeThemes {r.status_code}: espero {espera:.0f} s y reintento")
            await asyncio.sleep(espera)
            continue
        break
    if r.status_code != 200:
        _avisar_http("AnimeThemes", r, url, params)
        return r.status_code, None
    try:
        return 200, r.json()
    except ValueError:
        print(f"[Música aviso] AnimeThemes devolvió un cuerpo que no es JSON: {str(getattr(r, 'text', ''))[:200]}")
        return 200, None


async def _pedir_anime(client, filtros: dict):
    """Una consulta de anime a AnimeThemes con los filtros dados, probando rutas/includes hasta que la API acepte alguno.
    → lista de anime (puede estar vacía) | None si la API está caída o bloqueada."""
    global _VARIANTE_BUENA, _AT_CAIDO_HASTA
    if time.time() < _AT_CAIDO_HASTA:
        return None
    for k in filtros:
        if k in _FILTROS_NO:
            return []
    candidatas = [_VARIANTE_BUENA] if _VARIANTE_BUENA else _VARIANTES_ANIME
    rutas_404, rechazos = set(), 0
    for ruta, include in candidatas:
        if ruta in rutas_404:
            continue
        status, datos = await _get_json(client, f"{ANIMETHEMES}{ruta}", {**filtros, "include": include, "page[size]": 15})
        if status in (0, 403, 429, 500, 502, 503, 504):
            if _fallo_api("at"):
                _AT_CAIDO_HASTA = time.time() + _PAUSA_CAIDO
                print(f"[Música aviso] AnimeThemes falló 3 veces seguidas (último {status}): uso otras fuentes durante {int(_PAUSA_CAIDO)} s")
            return None
        if status == 404:
            rutas_404.add(ruta)
            continue
        if status != 200 or datos is None:  # 400/422: include o filtro no válidos en esta versión de la API
            rechazos += 1
            continue
        _api_ok("at")
        _VARIANTE_BUENA = (ruta, include)
        animes = datos.get("anime") or datos.get("animes") or []
        _dbg(f"AnimeThemes OK {ruta} {filtros} → {len(animes)} anime")
        return animes
    if _VARIANTE_BUENA and rechazos:  # el include ya funcionaba con otros filtros: es este filtro el que la API no admite
        _FILTROS_NO.update(k for k in filtros if k.startswith("filter["))
        print(f"[Música aviso] AnimeThemes no admite {sorted(k for k in filtros if k.startswith('filter['))}: se deja de usar")
    return []


async def consultar_anime(client, nombre: str) -> list:
    """Anime de AnimeThemes que encajan con el nombre, con temas, cantantes y vídeos incluidos.
    GET /anime?q=<nombre>&include=…; si q no da nada, filter[slug] y filter[name]. [] si la API no responde."""
    if time.time() < _AT_CAIDO_HASTA or not (nombre or "").strip():
        return []
    clave_cache = ("at", nombre.strip().lower())
    c = _CACHE.get(clave_cache)
    if c and c[0] > time.time():
        return c[1]
    slug = slug_animethemes(nombre)
    filtros = [{"q": nombre}] + ([{"filter[slug]": slug}] if slug else []) + [{"filter[name]": nombre}]
    for f in filtros:
        animes = await _pedir_anime(client, f)
        if animes is None:
            return []
        if animes:
            _CACHE[clave_cache] = (time.time() + 3600, animes)
            return animes
    if _VARIANTE_BUENA:  # la API respondió bien pero no conoce ese nombre: no se repite durante un rato
        _CACHE[clave_cache] = (time.time() + 600, [])
    return []


async def consultar_anime_mal(client, mal_id) -> list:
    """Anime de AnimeThemes con ese id de MyAnimeList (recurso externo): coincidencia exacta, sin depender del nombre.
    GET /anime?filter[has]=resources&filter[site]=MyAnimeList&filter[external_id]=<id>&include=…"""
    try:
        mal_id = int(mal_id)
    except (TypeError, ValueError):
        return []
    clave_cache = ("at_mal", mal_id)
    c = _CACHE.get(clave_cache)
    if c and c[0] > time.time():
        return c[1]
    animes = await _pedir_anime(client, {"filter[has]": "resources", "filter[site]": "MyAnimeList", "filter[external_id]": str(mal_id)})
    if animes is None:
        return []
    _CACHE[clave_cache] = (time.time() + (3600 if animes else 600), animes)
    return animes


async def _lotes_animethemes(client, anime: str, info: dict):
    """Resultados de AnimeThemes por orden de fiabilidad: primero el id de MyAnimeList (confiable=True, prioridad máxima),
    después la búsqueda por texto con los títulos oficiales / normalizados / limpios (confiable=False)."""
    if info.get("mal_id"):
        animes = await consultar_anime_mal(client, info["mal_id"])
        if animes:
            yield animes, True
    for q in variantes_busqueda(anime, info):
        animes = await consultar_anime(client, q)
        if animes:
            yield animes, False


def _anio_ok(a: dict, info: dict) -> bool:
    """Con el año de la temporada resuelta, descarta resultados de texto de otra temporada de la franquicia (±1 año)."""
    if not info.get("mal_id") or not info.get("anio") or not a.get("year"):
        return True
    try:
        return abs(int(a["year"]) - int(info["anio"])) <= 1
    except (TypeError, ValueError):
        return True


# ---------------------------------------------------------------- texto
def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def _sim(a, b) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    ta, tb = set(a.split()), set(b.split())
    contenido = 0.9 if (ta <= tb or tb <= ta) and min(len(ta), len(tb)) >= 1 else 0.0
    p = max(difflib.SequenceMatcher(None, a, b).ratio(), contenido)
    if p < 0.99:  # romaji con otra grafía: «Ookami» / «Ōkami», «Shukufuku wo» / «Shukufuku o»
        ra, rb = _romaji(a), _romaji(b)
        if (ra, rb) != (a, b):
            p = max(p, difflib.SequenceMatcher(None, ra, rb).ratio())
    return p


def _romaji(s: str) -> str:
    s = re.sub(r"\bwo\b", "o", s)
    return re.sub(r"uu", "u", re.sub(r"ou|oo", "o", s))


def slug_animethemes(texto: str) -> str:
    """Slug de AnimeThemes: «Sword Art Online II» → sword_art_online_ii; «Fairy Tail (2014)» → fairy_tail_2014."""
    s = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def variantes_busqueda(nombre: str, info=None) -> list:
    """Nombres a probar, de más a menos específico: títulos oficiales de AniList/MAL, el nombre normalizado («T-2» → «Season 2»),
    las formas de la temporada («2nd Season», «II», «Part 2»…), tal cual, sin sufijo de película/subtítulo y sin símbolos (☆ ’ : —)."""
    info = info or {}
    n = info["n"] if "n" in info else numero_temporada(nombre)
    parte = info["parte"] if "parte" in info else numero_parte(nombre)
    base = anime_base(nombre)
    candidatos = list(info.get("oficiales") or [])[:3] + [normalizar_nombre(nombre)]
    if n:  # con «T-2» ni el nombre sin temporada ni el crudo valen (darían la 1ª o nada)
        candidatos += variantes_temporada(base, n, parte)[:6 if parte else 4]
    elif parte:  # «Parte 2» a secas: temporada 1, parte 2 (el nombre sin parte daría la parte 1)
        candidatos += variantes_parte(base, parte)
    else:
        candidatos += [nombre, base, re.split(r"\s*[:\-–—]\s+", base, maxsplit=1)[0]] + _variantes_pelicula(nombre)
    salida, vistos = [], set()
    for x in candidatos:
        for v in (x, sin_puntuacion(x), re.sub(r"['’]", "", x or "")):
            v = (v or "").strip()
            if v and v.lower() not in vistos:
                vistos.add(v.lower())
                salida.append(v)
    return salida[:12]


_RE_TEMPORADA = re.compile(
    r"(?:\b(?:T|S)[-\s]?\d{1,2}|\b(?:temporada|season|parte|part|cour)\s*\d{1,2}|\b\d(?:st|nd|rd|th)\s+(?:season|cour))\b", re.I)


def anime_base(nombre: str) -> str:
    """Nombre sin paréntesis ni marcas de temporada («Kimetsu no Yaiba T2» → «Kimetsu no Yaiba»)."""
    s = re.sub(r"\([^)]*\)", " ", nombre or "")
    s = _RE_TEMPORADA.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip() or (nombre or "").strip()


_RE_NUM_TEMA = re.compile(r"\b(?:op|ed|opening|ending)\s*#?\s*(\d{1,2})\b", re.I)
_RE_PREFIJO = re.compile(r"^\s*(?:(?:op|ed|opening|ending)\s*#?\s*\d{0,2}|\d{1,2})\s*[:.\-–—)]\s*", re.I)


def partes_tema(tema: str):
    """(número indicado o None, [textos candidatos a ser el título de la canción])"""
    m = _RE_NUM_TEMA.search(tema or "")
    numero = int(m.group(1)) if m else None
    limpio = _RE_PREFIJO.sub("", tema or "")
    limpio = _RE_NUM_TEMA.sub(" ", limpio)
    trozos = [limpio] + re.split(r"\s+[-–—]\s+|\s+by\s+|[()\[\]「」『』]|\s*/\s*", limpio)
    vistos, salida = set(), []
    for t in trozos:
        t = t.strip(" \"'“”:")
        if t and _norm(t) not in vistos:
            vistos.add(_norm(t))
            salida.append(t)
    return numero, salida


# ---------------------------------------------------------------- AnisongDB (fuente principal)
ANISONGDB = "https://anisongdb.com/api/search_request"
AMQ_WEB = "https://animemusicquiz.com"
AMQ_CDN = "https://naedist.animemusicquiz.com"   # host de los .webm cuando AnisongDB devuelve solo el nombre del archivo
_ANISONGDB_CAIDO_HASTA = 0.0
_RE_TIPO_ANISONG = re.compile(r"^\s*(opening|ending|insert|op|ed)\b\s*#?\s*(\d{1,3})?", re.I)
_RE_AUDIO = re.compile(r"\.(mp3|ogg|m4a|opus|aac|flac)(?:[?#].*)?$", re.I)


def _cuerpo_anisongdb(nombre: str, parcial: bool) -> dict:
    return {"anime_search_filter": {"search": nombre, "partial_match": parcial},
            "and_logic": False, "ignore_duplicate": False,
            "opening_filter": True, "ending_filter": True, "insert_filter": False}


def _post_cloudscraper(url: str, cuerpo: dict):
    """Bloqueante: POST JSON con cloudscraper (pasa el reto de Cloudflare que da 503 a httpx)."""
    global _SCRAPER
    with _BLOQUEO_SCRAPER:
        if _SCRAPER is None:
            import cloudscraper
            _SCRAPER = cloudscraper.create_scraper()
        return _SCRAPER.post(url, json=cuerpo, timeout=25,
                             headers={"Origin": "https://anisongdb.com", "Referer": "https://anisongdb.com/",
                                      "Content-Type": "application/json"})


async def _peticion_anisongdb(client, cuerpo: dict):
    global _AVISADO_CLOUDSCRAPER
    await _pausa("anisongdb")
    try:
        return await asyncio.to_thread(_post_cloudscraper, ANISONGDB, cuerpo)
    except ImportError:
        if not _AVISADO_CLOUDSCRAPER:
            _AVISADO_CLOUDSCRAPER = True
            print("[Música aviso] cloudscraper no está instalado (pip install cloudscraper): Cloudflare puede bloquear las consultas.")
        return await client.post(ANISONGDB, json=cuerpo, headers={"Origin": "https://anisongdb.com", "Referer": "https://anisongdb.com/"})
    except Exception as e:
        print(f"[Música aviso] AnisongDB: {type(e).__name__}: {str(e)[:120]}")
        return _SinRespuesta()


def _lista_de_respuesta(datos) -> list:
    if isinstance(datos, dict):
        for k in ("data", "songs", "results", "items"):
            if isinstance(datos.get(k), list):
                return datos[k]
        return []
    return datos if isinstance(datos, list) else []


async def consultar_anisongdb(client, nombre: str) -> list:
    """Canciones (openings y endings) de los anime que AnisongDB encuentra con ese nombre.
    Primero búsqueda exacta (partial_match false) y, si no hay coincidencia, parcial (true). [] si no responde."""
    global _ANISONGDB_CAIDO_HASTA
    if time.time() < _ANISONGDB_CAIDO_HASTA or not (nombre or "").strip():
        return []
    reintentables = (0, 429, 500, 502, 503, 504) if MODO_MASIVO else (429,)
    esperas = [5.0, 15.0, 30.0] if MODO_MASIVO else [2.0]
    for parcial in (False, True):
        r = await _peticion_anisongdb(client, _cuerpo_anisongdb(nombre, parcial))
        for espera in esperas:
            if r.status_code not in reintentables:
                break
            _dbg(f"AnisongDB {r.status_code}: espero {espera:.0f} s y reintento")
            await asyncio.sleep(espera)
            r = await _peticion_anisongdb(client, _cuerpo_anisongdb(nombre, parcial))
        if r.status_code in (0, 403, 429, 500, 502, 503, 504):
            _avisar_http("AnisongDB", r, ANISONGDB, {})
            if _fallo_api("asdb"):
                _ANISONGDB_CAIDO_HASTA = time.time() + _PAUSA_CAIDO
                print(f"[Música aviso] AnisongDB falló 3 veces seguidas (último {r.status_code}): se usan las fuentes de respaldo durante {int(_PAUSA_CAIDO)} s")
            return []
        if r.status_code != 200:
            _avisar_http("AnisongDB", r, ANISONGDB, {})
            continue
        _api_ok("asdb")
        try:
            canciones = _lista_de_respuesta(r.json())
        except ValueError:
            continue
        _dbg(f"AnisongDB «{nombre}» parcial={parcial} → {len(canciones)} canciones")
        if canciones:
            return canciones
    return []


def url_video_amq(valor) -> str:
    """URL completa del vídeo a partir de lo que devuelva AnisongDB (URL, ruta «/archivo.webm» o solo el nombre)."""
    v = str(valor or "").strip()
    if not v or _RE_AUDIO.search(v):
        return ""
    if v.startswith("//"):
        return "https:" + v
    if re.match(r"https?://", v, re.I):
        return v
    if v.startswith("/"):
        return AMQ_WEB + v
    return f"{AMQ_CDN}/{v}"


def _video_anisong(c: dict) -> str:
    """Vídeo TV animado: HQ si existe y, si no, MQ (nunca el audio)."""
    for clave in ("HQ", "MQ", "hq", "mq", "linkHQ", "linkMQ"):
        u = url_video_amq(c.get(clave))
        if u:
            return u
    return ""


def _tipo_anisong(c: dict):
    """('OP'|'ED'|None, número) a partir de songType («Opening 1», «Ending 2», «Insert Song»)."""
    m = _RE_TIPO_ANISONG.match(str(c.get("songType") or ""))
    if not m:
        return None, None
    tipo = {"opening": "OP", "op": "OP", "ending": "ED", "ed": "ED"}.get(m.group(1).lower())
    return tipo, (int(m.group(2)) if m.group(2) else None)


_PALABRAS_VACIAS = {"the", "a", "an", "of", "and", "no", "to", "wa", "ga", "na", "ni", "wo", "de", "la", "el", "los", "las", "x", "in", "on"}


def _tokens_clave(texto: str) -> list:
    """Palabras principales de un título (sin artículos ni partículas): «Fate/Zero» → [fate, zero]."""
    return [t for t in _norm(texto).split() if t not in _PALABRAS_VACIAS]


def _comparte_franquicia(nombres: list, bases: list) -> bool:
    """¿Alguno de los nombres contiene TODAS las palabras principales de alguno de los títulos base? Una sola palabra suelta
    («Zero» en «The Familiar of Zero F») no basta. Una palabra cuenta si aparece entera o pegada («Kessen-hen» ≈ «kessenhen»)."""
    pegados = [_norm(x).replace(" ", "") for x in nombres if x]
    palabras = [set(_norm(x).split()) for x in nombres if x]
    for b in bases:
        toks = _tokens_clave(b)
        if not toks:
            continue
        for w, pg in zip(palabras, pegados):
            if all(t in w or (len(t) >= 4 and t in pg) for t in toks):
                return True
    return False


def _anio_vintage(c: dict):
    """Año de emisión de una canción de AnisongDB según animeVintage («Winter 2026» → 2026); None si no lo trae."""
    m = re.search(r"\b(19|20)\d{2}\b", str(c.get("animeVintage") or ""))
    return int(m.group(0)) if m else None


def _nombres_anisong(c: dict) -> list:
    nombres = [c.get("animeENName"), c.get("animeJPName")]
    alt = c.get("animeAltName") or []
    nombres += alt if isinstance(alt, list) else [alt]
    return [str(x) for x in nombres if x]


# ---- temporadas: nombres normalizados, AniList y guardia contra la Temporada 1
ANILIST = "https://graphql.anilist.co"
_ANILIST_Q = ("query($s:String){Page(perPage:15){media(search:$s,type:ANIME,sort:SEARCH_MATCH){"
              "id idMal status format episodes popularity seasonYear startDate{year month day} title{romaji english native} synonyms}}}")
_ANILIST_Q_MIN = ("query($s:String){Page(perPage:15){media(search:$s,type:ANIME,sort:SEARCH_MATCH){"
                  "id idMal status format episodes startDate{year month day} title{romaji english native} synonyms}}}")
_ROMANOS = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8}
_RE_T = re.compile(r"\b(?:T|S)[-\s]?(\d{1,2})\b", re.I)
_RE_SEASON = re.compile(r"\b(?:season|temporada|saison)\s*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th)\s+season\b", re.I)
_RE_PART = re.compile(r"\b(?:part|parte|cour)\s*(\d{1,2})\b", re.I)
_RE_ROMANO = re.compile(r"\s(II|III|IV|V|VI|VII|VIII)$")
_RE_NUM_FINAL = re.compile(r"[^\d\s]\s*(\d)$")
_RE_PUNTUACION = re.compile(r"[:：;!！?？・.,'’\"“”~〜\-–—_/]+")


def normalizar_nombre(nombre: str) -> str:
    """«Naruto T-2» → «Naruto Season 2»; «Parte 3» → «Part 3»; «Temporada 2» → «Season 2»."""
    s = re.sub(r"\bT[-\s]?(\d{1,2})\b", r"Season \1", nombre or "")
    s = re.sub(r"\b(?:temporada|saison)\s*(\d{1,2})\b", r"Season \1", s, flags=re.I)
    s = re.sub(r"\bparte\s*(\d{1,2})\b", r"Part \1", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def sin_puntuacion(s: str) -> str:
    """«Naruto: Shippuden» → «Naruto Shippuden»."""
    return re.sub(r"\s+", " ", re.sub(r"[\W_]+", " ", s or "")).strip()  # también ☆ ★ ♪ ’ — y demás símbolos


def marcas_temporada(texto: str, ultimo_numero: bool = False, partes: bool = True) -> set:
    """Números de temporada/parte que declara un título («Season 2», «2nd Season», «II», «T-2», «Part 2»…).
    ultimo_numero: cuenta también un dígito final («Kono Subarashii Sekai ni Shukufuku wo! 2»)."""
    t = texto or ""
    marcas = set()
    for m in _RE_SEASON.finditer(t):
        marcas.add(int(m.group(1) or m.group(2)))
    for m in _RE_T.finditer(t):
        marcas.add(int(m.group(1)))
    for m in (_RE_PART.finditer(t) if partes else ()):
        marcas.add(int(m.group(1)))
    m = _RE_ROMANO.search(t.strip())
    if m:
        marcas.add(_ROMANOS[m.group(1).lower()])
    if ultimo_numero:
        m = _RE_NUM_FINAL.search(t.strip())
        if m:
            marcas.add(int(m.group(1)))
    return marcas


def numero_temporada(nombre: str):
    """Temporada que pide el usuario (2, 3…) o None si no indica ninguna / es la 1. «Parte N» sin «T-N» NO cambia de temporada."""
    t = nombre or ""
    for patron in (_RE_SEASON, _RE_T):
        m = patron.search(t)
        if m:
            n = int(next(g for g in m.groups() if g))
            return n if n > 1 else None
    m = _RE_ROMANO.search(t.strip())
    if m:
        return _ROMANOS[m.group(1).lower()]
    return None  # «X Parte 2» sin «T-2» es la temporada 1, parte 2 (ver numero_parte)


def _marcas_parte(texto: str) -> set:
    t = texto or ""
    marcas = {int(m.group(1)) for m in _RE_PART.finditer(t)}
    marcas |= {int(m.group(1)) for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)\s+cour\b", t, re.I)}
    return marcas


def numero_parte(nombre: str):
    """«Re:Zero T-2 Parte 2» → 2 (la parte/cour dentro de la temporada); None si no indica ninguna (o es la 1)."""
    posteriores = {x for x in _marcas_parte(nombre) if x > 1}
    return min(posteriores) if posteriores else None


_ROMANO_DE = {v: k.upper() for k, v in _ROMANOS.items()}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def variantes_temporada(base: str, n: int, parte=None) -> list:
    """Cómo se escribe «T-n» (y «Parte p») en MyAnimeList / AnimeThemes: «2nd Season», «Season 2», «II», «2», «Part 2», «2nd Cour»."""
    v = [f"{base} {_ordinal(n)} Season", f"{base} Season {n}"]
    if n in _ROMANO_DE:
        v.append(f"{base} {_ROMANO_DE[n]}")
    v.append(f"{base} {n}")
    if parte:  # AniList/MAL escriben a veces «2nd Season - Part 2» (con guion)
        v = [f"{base} {_ordinal(n)} Season - Part {parte}", f"{base} {_ordinal(n)} Season Part {parte}",
             f"{base} Season {n} - Part {parte}", f"{base} Season {n} Part {parte}", f"{base} Part {parte}",
             f"{base} {_ordinal(parte)} Cour"] + v
    return v


def variantes_parte(base: str, parte: int) -> list:
    """«Spy x Family Parte 2» (sin T-n) = temporada 1, parte 2: «Part 2», «Season 1 Part 2», «2nd Cour»."""
    return [f"{base} Part {parte}", f"{base} Season 1 Part {parte}", f"{base} - Part {parte}", f"{base} {_ordinal(parte)} Cour"]


def _variantes_pelicula(x: str) -> list:
    """«One Piece Movie 8: Episode of Alabasta…» → sin «Movie 8», solo el subtítulo y solo el título de la serie."""
    if not re.search(r"\b(?:movie|film|pel[ií]cula)\b", x or "", re.I):
        return []
    sin = re.sub(r"\b(?:the\s+)?(?:movie|film|pel[ií]cula)\s*\d*\s*[:\-–—]?\s*", " ", x, flags=re.I)
    sin = re.sub(r"\s+", " ", sin).strip()
    salida = [sin]
    if ":" in x:
        salida.append(x.split(":", 1)[1].strip())
    salida.append(re.split(r"\s*[:\-–—]\s*", sin, maxsplit=1)[0])
    return [y for y in salida if y]


_RE_DERIVADO = re.compile(r"\b(?:alternative|spin[\s\-]?off|sd|chibi|mini|recap|recaps|break[\s\-]?time|kyuukei[\s\-]?jikan|puchi)\b", re.I)


def palabras_derivado(texto: str) -> set:
    return {m.group(0).lower().replace(" ", "").replace("-", "") for m in _RE_DERIVADO.finditer(texto or "")}


def es_derivado(nombres: list, pedido: str = "", oficiales=()) -> bool:
    """Spin-off o versión alternativa («Sword Art Online Alternative: Gun Gale Online II», «… SD», «… Recap») que el usuario
    no pidió: ni su nombre ni el título oficial resuelto llevan esas palabras."""
    pedidas = palabras_derivado(" ".join([pedido or ""] + list(oficiales or ())))
    return any(palabras_derivado(x) - pedidas for x in nombres if x)


def temporada_ok(nombres: list, n, oficiales=(), pedido: str = "", compartida: bool = False) -> bool:
    """¿Estos nombres de un anime corresponden a la temporada pedida? Con n>1 nunca vale la Temporada 1,
    y nunca valen los spin-offs / versiones alternativas que no se pidieron."""
    nombres = [x for x in nombres if x]
    if es_derivado(nombres, pedido, oficiales):
        return False
    coincide_oficial = any(_sim(o, x) >= 0.9 for o in oficiales for x in nombres)
    if n and n > 1:  # coincidencia exacta con un título oficial (la «contenida» valdría la Temporada 1: «Frieren» ⊂ «Frieren 2nd Season»)
        exacta = any(_norm(o) == _norm(x) for o in oficiales for x in nombres)
        return exacta or any(n in marcas_temporada(x, True) for x in nombres)
    parte = numero_parte(pedido)
    if parte:  # «X Parte 2» = temporada 1, parte 2: vale «Part 2» / «2nd Cour», no la parte 1 ni una temporada posterior
        solo = lambda x: marcas_temporada(x, False, partes=False)
        if any(_norm(o) == _norm(x) for o in oficiales for x in nombres):  # coincidencia exacta (la contenida no basta: «Spy × Family» ⊂ «… Part 2»)
            return True
        if nombres and all(solo(x) and 1 not in solo(x) for x in nombres):
            return False
        if any(parte in _marcas_parte(x) for x in nombres):
            return True
        # compartida (AnisongDB): ficha que agrupa la temporada entera sin «Part N»; luego se queda con la segunda mitad
        return compartida and any(not _marcas_parte(x) for x in nombres)
    if coincide_oficial:
        return True
    # temporada 1: se descarta el anime cuyos nombres declaran todos una temporada posterior
    if nombres and all(marcas_temporada(x) and 1 not in marcas_temporada(x) for x in nombres):
        return False
    # un dígito final («KonoSuba 2») tampoco vale para la 1ª, salvo que el propio nombre pedido lo lleve («Persona 5»)
    propios = marcas_temporada(pedido, True)
    return not (nombres and all((marcas_temporada(x, True) - propios) and 1 not in marcas_temporada(x, True) for x in nombres))


_ANILIST_CAIDO_HASTA = 0.0


async def _anilist(client, texto: str, pedido: str = "") -> list:
    """Búsqueda en AniList. Si el título pedido no habla de cortos / OVA / especiales / ONA se descartan en Python los medios que no
    sean TV o película (los cortos «Break Time» llenan la lista y desplazan a la serie); si no queda ninguno, se devuelve todo."""
    medios = await _anilist_una(client, texto)
    if not _RE_FORMATO_ESPECIAL.search(pedido or ""):
        utiles = [m for m in medios if m.get("format") in (None, "TV", "MOVIE")]
        if utiles:
            return utiles
    return medios


async def _anilist_una(client, texto: str) -> list:
    global _ANILIST_CAIDO_HASTA
    if time.time() < _ANILIST_CAIDO_HASTA:
        return []
    consulta = _ANILIST_Q
    for intento in range(3):
        await _pausa("anilist", 0.8)
        try:
            r = await client.post(ANILIST, json={"query": consulta, "variables": {"s": texto}})
        except Exception as e:
            print(f"[Música aviso] AniList: {type(e).__name__}: {str(e)[:100]}")
            _ANILIST_CAIDO_HASTA = time.time() + (600 if MODO_MASIVO else 60)
            return []
        if r.status_code == 429 and intento < 2:
            try:
                espera = min(float(r.headers.get("Retry-After", 2.0)), 10.0)
            except (TypeError, ValueError, AttributeError):
                espera = 2.0
            await asyncio.sleep(espera)
            continue
        if r.status_code >= 500 and intento < 2:  # error interno de AniList: reintento y, después, consulta mínima
            _avisar_http("AniList", r, ANILIST, {})
            await asyncio.sleep(2.0)
            consulta = _ANILIST_Q_MIN
            continue
        if r.status_code != 200:
            _avisar_http("AniList", r, ANILIST, {})
            return []
        try:
            datos = r.json() or {}
        except ValueError:
            return []
        medios = ((datos.get("data") or {}).get("Page") or {}).get("media") or []
        _dbg(f"AniList «{texto}» → {len(medios)} resultados")
        return medios
    return []


def _titulos_anilist(m: dict) -> list:
    t = m.get("title") or {}
    return [x for x in [t.get("romaji"), t.get("english"), t.get("native")] + list(m.get("synonyms") or []) if x]


def _fecha_anilist(m: dict):
    d = m.get("startDate") or {}
    return (d.get("year") or 9999, d.get("month") or 0, d.get("day") or 0)


_RE_FORMATO_ESPECIAL = re.compile(r"\b(?:ova|oav|special|especial|mini|short|corto|break[\s\-]?time|chibi|ona|movie|film|pel[ií]cula)\b", re.I)


def _bonus_formato(m: dict, nombre: str) -> float:
    """A igualdad de nombre gana la serie de TV más popular; cortos, ONA, OVA y especiales solo si el título los pide."""
    pide = bool(_RE_FORMATO_ESPECIAL.search(nombre or ""))
    f = m.get("format")
    b = 0.0
    if not pide:
        b += {"TV": 0.2, None: 0.0, "MOVIE": -0.15}.get(f, -0.3)
    b += min(int(m.get("popularity") or 0), 200000) / 200000 * 0.1
    return b


def _candidatos_tv(medios: list, nombre: str) -> list:
    """Medios de tipo TV (con ONA / TV_SHORT solo si el título lo pide o no hay otra cosa), sin spin-offs ni cortos que no se pidieron."""
    ok = [m for m in medios if not es_derivado(_titulos_anilist(m), nombre)]
    estrictos = [m for m in ok if m.get("format") in (None, "TV")]
    if estrictos and not _RE_FORMATO_ESPECIAL.search(nombre or ""):
        return estrictos
    return [m for m in ok if m.get("format") in (None, "TV", "TV_SHORT", "ONA")]


def _puntuar_parte(m: dict, parte) -> float:
    """+ si el título declara la «Part N» pedida; − si declara una parte posterior y no se pidió ninguna."""
    partes = set()
    for x in _titulos_anilist(m):
        partes |= _marcas_parte(x)
    posteriores = {p for p in partes if p > 1}
    if parte:
        return 0.3 if parte in partes else (-0.1 if posteriores else 0.0)
    return -0.3 if posteriores else 0.0


def elegir_anilist_parte(medios: list, nombre: str, parte: int):
    """«X Parte 2» sin T-n: la entrada «X Part 2» / «2nd Cour» de la temporada 1 (nunca la Temporada 2 ni la parte 1)."""
    base = anime_base(nombre)
    tokens_base = set(_norm(base).split())
    solo = lambda x: marcas_temporada(x, False, partes=False)
    cand = []
    for m in _candidatos_tv(medios, nombre):
        ts = _titulos_anilist(m)
        if not any(parte in _marcas_parte(x) for x in ts):
            continue
        if all(solo(x) and 1 not in solo(x) for x in ts if solo(x)) and any(solo(x) for x in ts):
            continue  # «… Season 2 Part 2»: otra temporada
        if not any(tokens_base and tokens_base <= set(_norm(x).split()) for x in ts):
            continue
        cand.append(m)
    if not cand:
        return None
    ref = f"{base} Part {parte}"
    return max(cand, key=lambda m: max(_sim(ref, x) for x in _titulos_anilist(m)) + _bonus_formato(m, nombre))


def elegir_anilist(medios: list, nombre: str, n: int, parte=None):
    """Entrada de AniList que es la temporada n de «nombre»: primero la que declara «Season n» / «2nd Season» / «II»…;
    si ninguna, la n-ésima serie de TV de la franquicia por fecha de estreno («Fairy Tail (2014)»). Nunca devuelve la 1ª
    ni un spin-off que no se pidió. Con «Parte p» prefiere la entrada «Part p» / «2nd Cour»."""
    base = anime_base(nombre)
    tokens_base = set(_norm(base).split())
    tv = _candidatos_tv(medios, nombre)
    es_primera = lambda m: any(_norm(x) == _norm(base) for x in _titulos_anilist(m))
    posibles = [m for m in tv if not es_primera(m)]
    con_marca = [m for m in posibles if any(n in marcas_temporada(x, True) for x in _titulos_anilist(m))]
    if con_marca:
        pedidos = [normalizar_nombre(nombre)] + variantes_temporada(base, n)[:2]  # «Season 2» y «2nd Season»
        return max(con_marca, key=lambda m: max(_sim(pd, x) for pd in pedidos for x in _titulos_anilist(m)) + _puntuar_parte(m, parte)
                   + _bonus_formato(m, nombre))
    subtitulo = set(_norm(re.split(r"\s*[:\-–—]\s+", base, maxsplit=1)[1]).split()) if re.search(r"\s[:\-–—]\s|:\s", base) else set()
    if subtitulo:  # la temporada se identifica por su subtítulo, sin marca de número en el título
        por_subtitulo = [m for m in tv if any(subtitulo <= set(_norm(x).split()) for x in _titulos_anilist(m))]
        if por_subtitulo:
            return min(por_subtitulo, key=_fecha_anilist)
    franquicia = sorted([m for m in tv if any(tokens_base and tokens_base <= set(_norm(x).split()) for x in _titulos_anilist(m))],
                        key=_fecha_anilist)
    if len(franquicia) >= n:
        return franquicia[n - 1]
    return None


def elegir_anilist_generico(medios: list, nombre: str):
    """Para nombres sin temporada (o en español / abreviados / películas con subtítulo largo): (entrada, parecido) de la que
    más se parece por título o sinónimo, comparando también sin «Movie N:», sin símbolos y sin el sufijo «(2002)»."""
    refs = [x for x in dict.fromkeys([nombre, anime_base(nombre), sin_puntuacion(nombre)] + _variantes_pelicula(nombre)) if x]
    mejor = (0.0, None, 0.0)
    for m in medios:
        if es_derivado(_titulos_anilist(m), nombre):
            continue
        p = max((_sim(r, x) for r in refs for x in _titulos_anilist(m)), default=0.0)
        clave = p + _bonus_formato(m, nombre)
        if p >= 0.6 and (mejor[1] is None or clave > mejor[2]):
            mejor = (p, m, clave)
    return (mejor[1], mejor[0]) if mejor[1] else (None, 0.0)


def variantes_anilist(nombre: str, n, parte=None) -> list:
    """Nombres limpios para AniList: «X T-2» → «X 2nd Season», «X Season 2»; «Parte 2» → «Part 2»; películas sin «Movie N:»…"""
    base = re.sub(r"\s*\bPart \d{1,2}\b", "", anime_base(normalizar_nombre(nombre))).strip() or anime_base(nombre)
    if n:
        v = [normalizar_nombre(nombre)] + variantes_temporada(base, n, parte)[:4 if parte else 3] + [f"{base} Part {n}"]
    elif parte:
        v = variantes_parte(base, parte) + [normalizar_nombre(nombre)]
    else:
        v = [nombre, normalizar_nombre(nombre), sin_puntuacion(nombre)] + _variantes_pelicula(nombre) + [base]
    return list(dict.fromkeys(x for x in v if x))


def _jikan_a_medio(a: dict) -> dict:
    """Anime de Jikan con la forma de un medio de AniList (para reutilizar elegir_*)."""
    desde = ((a.get("aired") or {}).get("prop") or {}).get("from") or {}
    propios = {a.get("title"), a.get("title_english"), a.get("title_japanese")}
    sinonimos = list(a.get("title_synonyms") or []) + [t.get("title") for t in (a.get("titles") or [])
                                                      if t.get("type") == "Synonym" and t.get("title") not in propios]
    return {
        "id": None, "idMal": a.get("mal_id"), "origen": "jikan",
        "status": {"Not yet aired": "NOT_YET_RELEASED", "Currently Airing": "RELEASING", "Finished Airing": "FINISHED"}.get(a.get("status")),
        "format": {"TV": "TV", "Movie": "MOVIE", "OVA": "OVA", "ONA": "ONA", "Special": "SPECIAL", "Music": "MUSIC"}.get(a.get("type")),
        "seasonYear": a.get("year") or desde.get("year"), "popularity": a.get("members") or 0,
        "startDate": {"year": desde.get("year"), "month": desde.get("month"), "day": desde.get("day")},
        "title": {"romaji": a.get("title"), "english": a.get("title_english"), "native": a.get("title_japanese")},
        "synonyms": [x for x in dict.fromkeys(sinonimos) if x],
    }


_JIKAN_CAIDO_HASTA = 0.0


async def _jikan_medios(client, texto: str) -> list:
    """Búsqueda en Jikan (MyAnimeList) con forma de medios de AniList. [] si no responde."""
    global _JIKAN_CAIDO_HASTA
    if time.time() < _JIKAN_CAIDO_HASTA:
        return []
    try:
        datos = await _get_jikan(client, "/anime", {"q": texto, "limit": 8, "sfw": "true"})
    except Exception as e:
        print(f"[Música aviso] Jikan: {type(e).__name__}: {str(e)[:100]}")
        _JIKAN_CAIDO_HASTA = time.time() + 60
        return []
    return [_jikan_a_medio(a) for a in (datos or {}).get("data") or []]


def _acumular(medios: list, nuevos: list):
    vistos = {(m.get("idMal") or m.get("id"), (m.get("title") or {}).get("romaji")) for m in medios}
    for m in nuevos:
        clave = (m.get("idMal") or m.get("id"), (m.get("title") or {}).get("romaji"))
        if clave not in vistos:
            vistos.add(clave)
            medios.append(m)


async def _resolver_medio(client, nombre: str, n, parte, jikan: bool = True):
    """Resuelve el anime concreto (esa temporada / película / OVA) en AniList y, si no sale, en Jikan.
    → (medio | None, parecido, hubo_respuesta). Se detiene en cuanto una variante da una coincidencia segura."""
    medios, mejor, respondio = [], (None, 0.0), False

    def elegir():
        if n:
            m = elegir_anilist(medios, nombre, n, parte)
            return (m, 1.0) if m else (None, 0.0)
        if parte:
            m = elegir_anilist_parte(medios, nombre, parte)
            return (m, 1.0) if m else (None, 0.0)
        return elegir_anilist_generico(medios, nombre)

    for fuente in ("anilist", "jikan"):
        if fuente == "jikan" and not jikan:
            break
        textos = variantes_anilist(nombre, n, parte)[:4 if (n or parte) else 3]
        if fuente == "jikan":
            textos = textos[:2]
        for t in textos:
            nuevos = await (_anilist(client, t, nombre) if fuente == "anilist" else _jikan_medios(client, t))
            respondio = respondio or bool(nuevos)
            _acumular(medios, nuevos)
            m, p = elegir()
            if m and p > mejor[1]:
                mejor = (m, p)
            if m and p >= 0.9:
                return mejor[0], mejor[1], respondio
        if mejor[0] and mejor[1] >= 0.6:
            break
    return mejor[0], mejor[1], respondio


def _oficiales_de(m: dict, nombre: str, n) -> list:
    t = m.get("title") or {}
    sinonimos = [x for x in (m.get("synonyms") or []) if x and re.search(r"[A-Za-z]", x)]
    if n:  # un sinónimo que sea el nombre de la 1ª temporada no puede servir para la 2ª
        sinonimos = [x for x in sinonimos if _norm(x) != _norm(anime_base(nombre))]
    return list(dict.fromkeys([x for x in (t.get("romaji"), t.get("english")) if x] + sinonimos[:3]))


def _armar_consultas(oficiales: list, nombre: str, n, parte=None) -> list:
    """Nombres a probar en AnisongDB. Primero los títulos oficiales exactos (el romaji de AniList/MAL: AnisongDB indexa con ellos),
    después las formas normalizadas; si el oficial lleva «Part N» también sin ella, porque a veces ambas partes comparten ficha."""
    sin_parte = [re.sub(r"\s*\bPart\s*\d+\s*$", "", o, flags=re.I).strip() for o in oficiales]
    if n:
        directos = [normalizar_nombre(nombre)] + variantes_temporada(anime_base(nombre), n, parte)[:2]
        orden = oficiales + [x for x in sin_parte if x not in oficiales] + directos
    elif parte:
        orden = oficiales + variantes_parte(anime_base(nombre), parte) + [x for x in sin_parte if x not in oficiales]
    else:
        directos = [nombre, normalizar_nombre(nombre), anime_base(nombre)] + _variantes_pelicula(nombre)
        orden = directos + oficiales
    if n or parte:  # último recurso: la franquicia entera (AMQ a veces llama a la 2ª temporada igual que a la 1ª); luego se filtra por año
        orden = orden + [anime_base(nombre)] + [anime_base(o) for o in oficiales[:2]]
    consultas, vistos = [], set()
    for x in orden:
        for v in (x, sin_puntuacion(x)):
            if v and v.lower() not in vistos:
                vistos.add(v.lower())
                consultas.append(v)
    return consultas[:16]


async def info_anime(client, nombre: str, jikan: bool = True) -> dict:
    """Resuelve «nombre» (con «T-2», «Parte 2», acrónimos, español…) contra AniList y, si no sale, Jikan (MyAnimeList):
    {'n': temporada | None, 'parte': parte | None, 'oficiales': títulos oficiales (romaji, english, sinónimos),
     'mal_id' / 'anilist_id': solo si la coincidencia es segura, 'estado': NOT_YET_RELEASED | RELEASING | FINISHED | None,
     'anio', 'formato', 'consultas': nombres a probar en AnisongDB, 'resuelto': True}."""
    clave = ("info", _norm(nombre), bool(jikan))
    c = _CACHE.get(clave)
    if c and c[0] > time.time():
        return c[1]
    n, parte = numero_temporada(nombre), numero_parte(nombre)
    info = {"n": n, "parte": parte, "oficiales": [], "mal_id": None, "anilist_id": None, "estado": None,
            "anio": None, "formato": None, "resuelto": True, "respondio": False}
    try:
        m, p, respondio = await _resolver_medio(client, nombre, n, parte, jikan)
        info["respondio"] = respondio
        if m:
            info["oficiales"] = _oficiales_de(m, nombre, n)
            info["estado"] = m.get("status")
            info["formato"] = m.get("format")
            info["episodios"] = m.get("episodes")
            info["anio"] = m.get("seasonYear") or (m.get("startDate") or {}).get("year")
            info["anilist_id"] = m.get("id")
            # el id solo se usa si la coincidencia es firme: con temporada pedida, la elegida por marca/franquicia;
            # sin ella, un título casi idéntico que no sea de una temporada posterior
            if n or parte or (p >= 0.9 and temporada_ok(_titulos_anilist(m), None, (), nombre)):
                info["mal_id"] = m.get("idMal")
    except Exception as e:
        print(f"[Música aviso] resolución «{nombre}»: {type(e).__name__}: {e}")
    info["consultas"] = _armar_consultas(info["oficiales"], nombre, n, parte)
    _dbg(f"«{nombre}» → n={n} parte={parte} mal_id={info['mal_id']} anilist_id={info['anilist_id']} estado={info['estado']} "
         f"año={info['anio']} oficiales={info['oficiales'][:3]} consultas={info['consultas'][:6]}")
    _CACHE[clave] = (time.time() + (_TTL if (info["oficiales"] or info["respondio"]) else 300), info)
    return info


async def resolver_oficiales(client, nombre: str, info: dict) -> list:
    """Compatibilidad: si una info llegó sin resolver, la resuelve ahora y devuelve las consultas NUEVAS."""
    info["resuelto"] = True
    try:
        m, p, _ = await _resolver_medio(client, nombre, info.get("n"), info.get("parte"))
    except Exception as e:
        print(f"[Música aviso] resolución «{nombre}»: {type(e).__name__}: {e}")
        return []
    if not m:
        return []
    info["oficiales"] = _oficiales_de(m, nombre, info.get("n"))
    nuevas = [q for q in _armar_consultas(info["oficiales"], nombre, info.get("n"), info.get("parte")) if q not in info["consultas"]]
    info["consultas"] = info["consultas"] + nuevas
    return nuevas


# ---- versiones internacionales y duplicados
_RE_INTERNACIONAL = re.compile(
    r"\bdub(?:bed)?\b|jetix|international|"
    r"\b(?:english|korean|spanish|latin|german|french|italian|portuguese|russian|mandarin|cantonese|chinese|hindi|tagalog|thai|arabic|polish|dutch|turkish)\s+"
    r"(?:ver\w*|dub\w*|cover|op\w*|ed\w*|theme|lang\w*|broadcast)|\((?:eng|kor|spa|ger|fre|ita|por|rus|chi|hin)\b[^)]*\)|"
    r"\b(?:korea|korean)\s+(?:tv|broadcast)", re.I)
_RE_OTRO_ALFABETO = re.compile(r"[\u1100-\u11ff\uac00-\ud7af\u0400-\u04ff\u0e00-\u0e7f\u0600-\u06ff]")


def es_version_internacional(c: dict) -> bool:
    """Doblajes y openings propios de emisiones extranjeras (Jetix, Corea…): se detectan por el nombre/artista de la canción."""
    texto = f"{c.get('songName') or ''} | {c.get('songArtist') or ''}"
    return bool(_RE_INTERNACIONAL.search(texto) or _RE_OTRO_ALFABETO.search(texto))


def _id_cancion(c: dict) -> int:
    for k in ("annSongId", "songId", "amqSongId"):
        try:
            return int(c.get(k))
        except (TypeError, ValueError):
            continue
    return 10 ** 9


def temas_de_anisongdb(canciones: list, anime: str, info=None):
    """Elige el anime que mejor encaja con el nombre (y con la temporada pedida) y devuelve
    {'anime', 'parecido', 'openings': [{titulo, artista, url, limpio, numero}], 'endings': [...]} (None si ninguno sirve).
    Se omiten inserts, canciones sin vídeo HQ/MQ y versiones internacionales; queda UNA versión por «Opening 1», «Ending 2»…"""
    info = info or {"n": numero_temporada(anime), "oficiales": []}
    n, oficiales = info.get("n"), info.get("oficiales") or []
    base = anime_base(anime)
    grupos: dict = {}
    for c in canciones or []:
        if not isinstance(c, dict):
            continue
        nombres = _nombres_anisong(c)
        clave = c.get("annId") or ((nombres[0], _anio_vintage(c)) if nombres else None)
        if clave is None:
            continue
        g = grupos.setdefault(clave, {"nombres": nombres, "canciones": []})
        g["canciones"].append(c)
    anio = info.get("anio")
    mejor = None
    for g in grupos.values():
        anios = [y for y in (_anio_vintage(c) for c in g["canciones"]) if y]
        g["anio"] = max(set(anios), key=anios.count) if anios else None
        por_anio = False
        if not temporada_ok(g["nombres"], n, oficiales, anime, compartida=True):
            # Ficha de AMQ sin número de temporada en el nombre: vale si su año (animeVintage) es el de la temporada que dio AniList
            sin_marca = not any(marcas_temporada(x, True) for x in g["nombres"])
            if (n and n > 1 and anio and g["anio"] and g["anio"] == anio and sin_marca
                    and not es_derivado(g["nombres"], anime, oficiales)):
                por_anio = True
            else:
                continue  # p. ej. «T-2» nunca recibe los temas de la Temporada 1
        g["por_anio"] = por_anio
        # la ficha debe ser de la franquicia pedida (o llamarse exactamente como un título oficial): evita que una ficha del
        # mismo año con una palabra en común («Zero») o un parecido flojo se cuele
        exacta = any(_norm(o) == _norm(x) for o in oficiales for x in g["nombres"])
        if not exacta and not _comparte_franquicia(g["nombres"], [base, normalizar_nombre(anime)] + [anime_base(o) for o in oficiales[:3]]):
            continue
        if anio and n and n > 1 and len(set(anios)) > 1:  # ficha que mezcla años: solo las canciones de esa temporada
            propias = [c for c in g["canciones"] if _anio_vintage(c) == anio]
            if propias:
                g = dict(g, canciones=propias)
        # el nombre completo manda (distingue temporadas); el nombre sin marca de temporada vale algo menos
        p = max((max(_sim(anime, x), _sim(normalizar_nombre(anime), x), *(_sim(o, x) for o in oficiales),
                     0.0 if (n and not g["por_anio"]) else 0.85 * _sim(base, x)) for x in g["nombres"]), default=0.0)
        if anio and g["anio"] and abs(g["anio"] - anio) <= 1:
            p += 0.15  # misma época que la temporada resuelta: desempata entre fichas parecidas
        if p >= 0.55 and any(_video_anisong(c) for c in g["canciones"]) and (mejor is None or p > mejor[0]):
            mejor = (p, g)
    if not mejor:
        return None
    p, g = mejor
    elegidas: dict = {}
    parte = numero_parte(anime)
    segunda_mitad = None
    if parte and not any(parte in _marcas_parte(x) for x in g["nombres"]):
        # la ficha agrupa la temporada entera («Spy × Family» con OP1/OP2, ED1/ED2): para «Parte 2» solo valen los temas de la
        # segunda mitad (numero >= parte; si no hay tantos, la mitad superior)
        numeros: dict = {}
        for c in g["canciones"]:
            tipo, num = _tipo_anisong(c)
            if tipo and num and _video_anisong(c) and not es_version_internacional(c):
                numeros.setdefault(tipo, set()).add(num)
        segunda_mitad = {}
        for tipo, nums in numeros.items():
            orden = sorted(nums)
            if len(orden) >= 2:
                segunda_mitad[tipo] = {x for x in orden if x >= parte} or set(orden[len(orden) // 2:])
    for c in g["canciones"]:
        tipo, num = _tipo_anisong(c)
        titulo = str(c.get("songName") or "").strip()
        if not tipo or not titulo or not _video_anisong(c) or es_version_internacional(c):
            continue
        if segunda_mitad and tipo in segunda_mitad and num not in segunda_mitad[tipo]:
            continue
        rango = (0 if c.get("HQ") else 1, _id_cancion(c))  # mejor HQ; a igualdad, la más antigua (la original)
        actual = elegidas.get((tipo, num))
        if actual is None or rango < actual[0]:
            elegidas[(tipo, num)] = (rango, c, titulo)
    salida = {"anime": g["nombres"][0] if g["nombres"] else anime, "parecido": min(p, 1.0), "openings": [], "endings": []}
    for (tipo, num), (_, c, titulo) in elegidas.items():
        salida["openings" if tipo == "OP" else "endings"].append(
            {"titulo": titulo, "artista": str(c.get("songArtist") or "").strip(), "url": _video_anisong(c), "limpio": True, "numero": num})
    for k in ("openings", "endings"):
        salida[k].sort(key=lambda t: (t["numero"] is None, t["numero"] or 0))
    return salida if (salida["openings"] or salida["endings"]) else None


async def temas_anisongdb(client, nombre: str, info=None):
    """Temas TV de un anime según AnisongDB (None si no lo tiene o no responde). Prueba el título oficial de AniList
    (temporadas), el nombre normalizado («T-2» → «Season 2») y la variante sin puntuación; si la búsqueda directa no
    encuentra nada, resuelve el título oficial en AniList (títulos en español, «Fairy Tail (2014)»…) y vuelve a buscar."""
    info = info or await info_anime(client, nombre)
    for q in list(info["consultas"]):
        t = temas_de_anisongdb(await consultar_anisongdb(client, q), nombre, info)
        if t:
            return t
    if not info.get("resuelto"):
        for q in await resolver_oficiales(client, nombre, info):
            t = temas_de_anisongdb(await consultar_anisongdb(client, q), nombre, info)
            if t:
                return t
    return None


async def buscar_anisongdb(client, anime: str, tema: str, tipo: str, n=None, contexto=None):
    t = await temas_anisongdb(client, anime, (contexto or {}).get("info"))
    if not t:
        return None
    candidatos = t["openings" if tipo == "OP" else "endings"]
    if not candidatos:
        return None
    numero, textos = partes_tema(tema)
    numero = numero or n
    mejor, mejor_p = None, 0.0
    for c in candidatos:
        p = max((_sim(x, c["titulo"]) for x in textos), default=0.0)
        if numero and c["numero"] == numero:
            p += 0.3 if p >= 0.45 else 0.6
        if p > mejor_p:
            mejor, mejor_p = c, p
    if mejor is None or mejor_p < 0.6:  # ni el título ni el número encajan: mejor otra fuente que un vídeo equivocado
        return None
    return {
        "fuente": "anisongdb", "video_url": mejor["url"], "audio_url": "", "youtube_id": "", "alternativas": [],
        "titulo": mejor["titulo"], "artista": mejor["artista"], "slug": f"{tipo}{mejor['numero'] or ''}",
        "anime": t["anime"], "limpio": True, "resolucion": 0, "pagina": "", "puntuacion": round(mejor_p, 3),
    }


# ---------------------------------------------------------------- AnimeThemes
def _puntuar_video(v: dict) -> float:
    pts = 0.0
    if v.get("nc"):
        pts += 4  # sin créditos: el vídeo «limpio»
    pts += min(int(v.get("resolution") or 0), 1080) / 1080 * 2
    pts += {"BD": 1.5, "WEB": 1.0, "DVD": 0.5}.get(str(v.get("source") or "").upper(), 0)
    if str(v.get("overlap") or "None").lower() == "none":
        pts += 2  # sin imágenes del episodio por encima
    if not v.get("subbed") and not v.get("lyrics"):
        pts += 1
    return pts


def elegir_video(theme: dict):
    videos = [v for e in theme.get("animethemeentries") or [] for v in e.get("videos") or [] if v.get("link")]
    return max(videos, key=_puntuar_video) if videos else None


def _secuencia(theme: dict) -> int:
    return int(theme.get("sequence") or 1)


def mejor_tema(themes: list, tema: str, n):
    """Tema que mejor encaja con lo que escribió el usuario → (tema, puntuación)."""
    numero, textos = partes_tema(tema)
    numero = numero or n
    mejor, mejor_p = None, -1.0
    for th in themes:
        song = th.get("song") or {}
        titulos = [song.get("title"), song.get("title_native")]
        artistas = _lista_artistas(song)
        p = max((_sim(t, x) for t in textos for x in titulos if x), default=0.0)
        p += 0.15 * max((_sim(t, a) for t in textos for a in artistas if a), default=0.0)
        if numero and _secuencia(th) == numero:
            p += 0.3 if p >= 0.45 else 0.6  # sin texto fiable, manda el número
        if p > mejor_p:
            mejor, mejor_p = th, p
    return mejor, mejor_p


def _sinonimos(a: dict) -> list:
    return a.get("animesynonyms") or a.get("synonyms") or []


def _es_japones(s) -> bool:
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", s or ""))


def nombres_japoneses(a: dict) -> list:
    return [x for x in [a.get("name")] + [s.get("text") for s in _sinonimos(a)] if x and _es_japones(x)]


async def buscar_animethemes(client, anime: str, tema: str, tipo: str, n=None, contexto=None):
    base = anime_base(anime)
    inf = (contexto or {}).get("info")
    if inf is None:
        try:
            inf = await info_anime(client, anime)
        except Exception:
            inf = {}
    referencias = [base, normalizar_nombre(anime)] + list(inf.get("oficiales") or [])
    async for animes, confiable in _lotes_animethemes(client, anime, inf):
        mejor = None
        for a in animes:
            nombres = [a.get("name")] + [s.get("text") for s in _sinonimos(a)]
            if confiable:  # id de MyAnimeList: sin comprobar nombre ni temporada
                sim_anime = 1.0
            else:
                sim_anime = max((_sim(r, x) for r in referencias for x in nombres if x), default=0.0)
                if sim_anime < 0.55:
                    continue
                if not temporada_ok(nombres, inf.get("n"), inf.get("oficiales") or (), anime) or not _anio_ok(a, inf):
                    continue  # otra temporada
            themes = [t for t in a.get("animethemes") or [] if str(t.get("type")).upper() == tipo]
            if not themes:
                continue
            th, p = mejor_tema(themes, tema, n)
            if th is None:
                continue
            total = sim_anime * 2 + p
            if mejor is None or total > mejor[0]:
                mejor = (total, a, th, p)
            if contexto is not None and sim_anime >= 0.7:
                contexto.setdefault("nativos", [])
                contexto["nativos"] += [x for x in nombres_japoneses(a) if x not in contexto["nativos"]]
        if not mejor:
            continue
        _, a, th, punt = mejor
        video = elegir_video(th)
        if not video:
            continue
        song = th.get("song") or {}
        return {
            "fuente": "animethemes",
            "video_url": video["link"],
            "audio_url": (video.get("audio") or {}).get("link") or "",
            "youtube_id": "",
            "alternativas": [],
            "titulo": song.get("title") or tema,
            "artista": _artistas(song),
            "slug": th.get("slug") or tipo,
            "anime": a.get("name") or anime,
            "limpio": bool(video.get("nc")),
            "resolucion": int(video.get("resolution") or 0),
            "pagina": f"https://animethemes.moe/anime/{a.get('slug')}/{th.get('slug')}" if a.get("slug") else "",
            "puntuacion": round(punt, 3),
        }
    return None


# ---------------------------------------------------------------- YouTube
_RE_YT_RENDERER = re.compile(
    r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})".{0,1500}?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', re.S)
_RE_YT_ID = re.compile(r'"videoId":"([A-Za-z0-9_-]{11})"')


def consultas_youtube(anime: str, tema: str, tipo: str, n=None, nativos=()):
    """Búsquedas «<Anime> OP1 TV Size official» con el título romaji/inglés y con el japonés."""
    _, textos = partes_tema(tema)
    numero = n or partes_tema(tema)[0] or ""
    nombres = [anime_base(anime)] + [x for x in nativos if x][:1]
    consultas = []
    for nombre in nombres:
        consultas.append(f"{nombre} {tipo}{numero} TV Size official")
        consultas.append(f"{nombre} {tipo}{numero} creditless")
        if textos:
            consultas.append(f"{nombre} {textos[0]} {tipo} TV Size official")
    vistas, salida = set(), []
    for c in consultas:
        if c not in vistas:
            vistas.add(c)
            salida.append(c)
    return salida


_MALOS_YT = re.compile(r"react|remix|piano|guitar|amv|karaoke|8d|nightcore|letra", re.I)
# filtro estricto: se descarta SIEMPRE lo que contenga estas palabras y se EXIGE una marca de versión TV / sin créditos
_PROHIBIDO_YT = re.compile(r"full(?![\s\-]*metal)|audio|lyric|cover|topic", re.I)  # «Fullmetal Alchemist» no es una versión Full
_EXIGIDO_YT = re.compile(r"tv[\s\-_.]*(?:size|ver)|creditless|\bnc[\s\-_.]*(?:op|ed)\b|\bncop|\bnced", re.I)


def titulo_yt_valido(titulo: str) -> bool:
    """Solo versiones TV («TV size») o sin créditos (creditless / NCOP / NCED); nunca Full, audio, lyric, cover ni Topic."""
    t = titulo or ""
    return bool(_EXIGIDO_YT.search(t)) and not _PROHIBIDO_YT.search(t)


def puntuar_titulo_yt(titulo: str, tema: str, tipo: str) -> float:
    """Más puntos a vídeos «oficiales» con imagen animada; menos a reacciones, covers y lyric videos."""
    if not titulo:
        return 0.0
    t = titulo.lower()
    pts = 0.0
    _, textos = partes_tema(tema)
    if any(_norm(x) and _norm(x) in _norm(titulo) for x in textos):
        pts += 3
    if re.search(r"\btv\b|tv size|tv ver", t):
        pts += 1.5
    if "official" in t or "crunchyroll" in t or "oficial" in t:
        pts += 1
    if re.search(r"\b(op|opening)\b" if tipo == "OP" else r"\b(ed|ending)\b", t):
        pts += 0.5
    if _MALOS_YT.search(t):
        pts -= 3
    return pts


def ids_de_resultados_youtube(html: str):
    """[(id, título)] en orden, sin repetir."""
    vistos, salida = set(), []
    for vid, titulo in _RE_YT_RENDERER.findall(html or ""):
        if vid not in vistos:
            vistos.add(vid)
            salida.append((vid, titulo.encode().decode("unicode_escape", "ignore") if "\\u" in titulo else titulo))
    if not salida:  # estructura distinta: al menos los identificadores
        for vid in _RE_YT_ID.findall(html or ""):
            if vid not in vistos:
                vistos.add(vid)
                salida.append((vid, ""))
    return salida


async def _resultados_youtube(client, consulta: str):
    clave = os.environ.get("YOUTUBE_API_KEY")
    if clave:
        r = await client.get(YOUTUBE_API, params={
            "part": "snippet", "q": consulta, "type": "video", "videoEmbeddable": "true",
            "maxResults": 5, "key": clave})
        r.raise_for_status()
        return [(i["id"]["videoId"], i["snippet"]["title"]) for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]
    r = await client.get(YOUTUBE_RESULTADOS, params={"search_query": consulta},
                         cookies={"CONSENT": "YES+1", "SOCS": "CAI"}, headers=UA)
    r.raise_for_status()
    return ids_de_resultados_youtube(r.text)[:5]


async def buscar_youtube(client, anime: str, tema: str, tipo: str, n=None, nativos=()):
    encontrados, vistos = [], set()
    for consulta in consultas_youtube(anime, tema, tipo, n, nativos)[:3]:
        try:
            lote = await _resultados_youtube(client, consulta)
        except Exception as e:  # una consulta fallida no impide probar la siguiente
            print(f"[Música aviso] YouTube «{consulta}»: {type(e).__name__}: {e}")
            continue
        for vid, titulo in lote:
            if vid not in vistos:
                vistos.add(vid)
                encontrados.append((vid, titulo))
        if len(encontrados) >= 3 and any(puntuar_titulo_yt(t, tema, tipo) >= 2.5 for _, t in encontrados):
            break  # ya hay un resultado claramente bueno
    encontrados = [e for e in encontrados if titulo_yt_valido(e[1])]  # filtro estricto: sin Full/audio/lyric/cover/topic
    if not encontrados:
        return None
    # estable: a igual puntuación se respeta el orden de YouTube
    encontrados = [e for _, e in sorted(enumerate(encontrados), key=lambda x: (-puntuar_titulo_yt(x[1][1], tema, tipo), x[0]))]
    # los vídeos que no se pueden incrustar («Este vídeo no está disponible») se descartan antes de devolverlos
    ok = await asyncio.gather(*[embebible(client, vid) for vid, _ in encontrados[:5]])
    buenos = [e for e, v in zip(encontrados[:5], ok) if v]
    if buenos:
        encontrados = buenos
    return {
        "fuente": "youtube",
        "video_url": "",
        "audio_url": "",
        "youtube_id": encontrados[0][0],
        "alternativas": [i for i, _ in encontrados[1:4]],  # por si el primero no se deja incrustar
        "titulo": encontrados[0][1] or tema,
        "artista": "",
        "slug": tipo,
        "anime": anime,
        "limpio": False,
        "resolucion": 0,
        "pagina": f"https://www.youtube.com/watch?v={encontrados[0][0]}",
    }


# ---------------------------------------------------------------- URL manual
_RE_YT_URL = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/))([A-Za-z0-9_-]{11})")
_RE_DIRECTO = re.compile(r"\.(webm|mp4|m4v|ogv|mp3|ogg|m4a|opus)(?:[?#].*)?$", re.I)


def clasificar_url(url: str):
    """('youtube', id) | ('directo', url) | None"""
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return None
    m = _RE_YT_URL.search(url)
    if m:
        return "youtube", m.group(1)
    if _RE_DIRECTO.search(url):
        return "directo", url
    return None


def limpiar_canal(nombre: str) -> str:
    return re.sub(r"\s*-\s*Topic$|VEVO$", "", nombre or "", flags=re.I).strip()


async def _oembed(client, vid: str):
    """Datos oEmbed del vídeo, o None. status 401/403 = el propietario no permite incrustarlo; 404 = no existe."""
    r = await client.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})
    return r


async def embebible(client, vid: str) -> bool:
    try:
        return (await _oembed(client, vid)).status_code not in (401, 403, 404)
    except Exception:
        return True  # sin poder comprobarlo se da por bueno


async def resolver_url(client, url: str, tema: str, tipo: str, anime: str):
    """Reproducción a partir de la URL pegada a mano; el artista sale del canal del vídeo (oEmbed).
    Devuelve {'no_incrustable': True} si YouTube no deja incrustar ese vídeo."""
    clase = clasificar_url(url)
    if not clase:
        return None
    base = {"audio_url": "", "alternativas": [], "titulo": tema, "artista": "", "slug": tipo, "anime": anime,
            "limpio": False, "resolucion": 0, "pagina": url, "manual": True}
    if clase[0] == "directo":
        return {**base, "fuente": "animethemes", "video_url": clase[1], "youtube_id": ""}
    resultado = {**base, "fuente": "youtube", "video_url": "", "youtube_id": clase[1]}
    try:
        r = await _oembed(client, clase[1])
        if r.status_code in (401, 403, 404):
            return {"no_incrustable": True}
        if r.status_code == 200:
            datos = r.json()
            resultado["artista"] = limpiar_canal(datos.get("author_name"))
            resultado["titulo"] = datos.get("title") or tema
    except Exception as e:
        print(f"[Música aviso] oEmbed: {type(e).__name__}: {e}")
    return resultado


# ---------------------------------------------------------------- sugerencias de YouTube al escribir
def _deshacer(texto: str) -> str:
    try:
        return json.loads(f'"{texto}"')
    except Exception:
        return texto


def videos_detallados_youtube(html: str) -> list:
    """[{id, titulo, canal, duracion}] de la página de resultados, sin repetir."""
    salida, vistos = [], set()
    for trozo in re.split(r'"videoRenderer":\{"videoId":"', html or "")[1:]:
        vid, resto = trozo[:11], trozo[11:4000]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or vid in vistos:
            continue
        t = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', resto)
        c = re.search(r'"(?:ownerText|longBylineText)":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', resto)
        d = re.search(r'"lengthText":\{.{0,200}?"simpleText":"([\d:]+)"', resto, re.S)
        vistos.add(vid)
        salida.append({"id": vid, "titulo": _deshacer(t.group(1)) if t else "", "canal": _deshacer(c.group(1)) if c else "",
                       "duracion": d.group(1) if d else ""})
    return salida


_RUIDO_TITULO = re.compile(
    r"\b(official|oficial|tv[\s-]?size|tv ver\w*|full ver\w*|opening|ending|op|ed|nc|ncop|nced|creditless|hd|4k|mv|music video|"
    r"crunchyroll|anime|theme|song)\b|\b\d{1,2}\b|[\(\)]", re.I)


def titulo_y_artista(video: str, canal: str, anime: str, q: str):
    """Del título «ruidoso» del vídeo saca (título de la canción, artista si se detecta)."""
    artista = limpiar_canal(canal) if re.search(r"-\s*Topic$|VEVO$", canal or "", re.I) else ""
    base = anime_base(anime)
    for seg in re.split(r"\s*[|｜]\s*|\s*[【】\[\]]\s*", video or ""):
        seg = re.sub(re.escape(base), " ", seg, flags=re.I) if base else seg  # el nombre del anime no es la canción
        seg = re.sub(r"\s+", " ", _RUIDO_TITULO.sub(" ", seg.strip(" -–—\"“”『』「」"))).strip(" -–—")
        if not seg:
            continue
        partes = [p.strip() for p in re.split(r"\s+[-–—]\s+", seg) if p.strip()]
        if len(partes) == 2:  # «Canción - Artista» (o al revés: gana la parte más parecida a lo escrito)
            if _sim(partes[0], q) >= _sim(partes[1], q):
                return partes[0], artista or partes[1]
            return partes[1], artista or partes[0]
        return seg, artista
    return q, artista


async def sugerencias_youtube(anime: str, q: str, tipo: str) -> list:
    clave = ("yt", _norm(anime), _norm(q), tipo)
    c = _CACHE.get(clave)
    if c and c[0] > time.time():
        return c[1]
    import httpx
    palabra = "opening" if tipo == "OP" else "ending"
    consulta = f"{q} {anime_base(anime)} {palabra} TV size".strip()
    try:
        async with cliente_http(8.0) as client:
            if os.environ.get("YOUTUBE_API_KEY"):
                crudos = [{"id": i, "titulo": t, "canal": "", "duracion": ""} for i, t in await _resultados_youtube(client, consulta)]
            else:
                r = await client.get(YOUTUBE_RESULTADOS, params={"search_query": consulta},
                                     cookies={"CONSENT": "YES+1", "SOCS": "CAI"}, headers=UA)
                r.raise_for_status()
                crudos = videos_detallados_youtube(r.text)
    except Exception as e:
        print(f"[Música aviso] sugerencias_youtube: {type(e).__name__}: {e}")
        return []
    # solo se ofrecen vídeos que YouTube deja incrustar (oEmbed devuelve 401/403 si el propietario lo bloquea)
    crudos = crudos[:12]
    try:
        async with cliente_http(6.0) as client:
            permitidos = await asyncio.gather(*[embebible(client, v["id"]) for v in crudos])
        crudos = [v for v, ok in zip(crudos, permitidos) if ok]
    except Exception as e:
        print(f"[Música aviso] comprobar incrustación: {type(e).__name__}: {e}")
    salida = []
    for v in crudos[:8]:
        titulo, artista = titulo_y_artista(v["titulo"], v["canal"], anime, q)
        salida.append({**v, "titulo_video": v["titulo"], "titulo": titulo, "artista": artista,
                       "url": f"https://www.youtube.com/watch?v={v['id']}", "miniatura": f"https://i.ytimg.com/vi/{v['id']}/mqdefault.jpg"})
    if salida:
        _CACHE[clave] = (time.time() + 600, salida)
    return salida


# ---------------------------------------------------------------- stream directo con yt-dlp
class YtDlpNoDisponible(RuntimeError):
    """yt-dlp no está instalado en este Python."""


_STREAMS: dict = {}            # id de YouTube -> (caduca, datos | None)
_TTL_STREAM = 3600             # las URL de googlevideo caducan: se reutilizan una hora como máximo
_TTL_STREAM_FALLO = 600        # un vídeo que falló no se vuelve a intentar durante 10 min
_SEMAFORO_YTDLP = None


def _extraer_con_ytdlp(vid: str) -> dict:
    """Bloqueante: pide a yt-dlp la URL directa del mejor mp4 progresivo (vídeo+audio), sin descargar nada."""
    try:
        import yt_dlp
    except ImportError as e:
        raise YtDlpNoDisponible("yt-dlp no está instalado (pip install yt-dlp).") from e
    opciones = {"format": "best[ext=mp4]/best", "quiet": True, "no_warnings": True, "noplaylist": True,
                "skip_download": True, "socket_timeout": 10, "extract_flat": False}
    with yt_dlp.YoutubeDL(opciones) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    url = (info or {}).get("url")
    if not url:  # algunos formatos vienen como lista de partes (vídeo y audio por separado): no sirven para un <video>
        partes = (info or {}).get("requested_formats") or []
        if len(partes) == 1:
            url = partes[0].get("url")
    if not url:
        raise ValueError("yt-dlp no devolvió una URL reproducible")
    return {"url": url, "titulo": info.get("title") or "", "canal": limpiar_canal(info.get("uploader") or info.get("channel") or ""),
            "duracion": info.get("duration") or 0, "ext": info.get("ext") or ""}


async def stream_youtube(vid: str):
    """URL directa del vídeo de YouTube para el <video> nativo (None si yt-dlp no puede). Caché en memoria de 1 hora."""
    global _SEMAFORO_YTDLP
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid or ""):
        return None
    c = _STREAMS.get(vid)
    if c and c[0] > time.time():
        return c[1]
    if _SEMAFORO_YTDLP is None:
        _SEMAFORO_YTDLP = asyncio.Semaphore(2)  # yt-dlp es pesado: como mucho dos extracciones a la vez
    async with _SEMAFORO_YTDLP:
        c = _STREAMS.get(vid)  # otra petición pudo resolverlo mientras esperaba
        if c and c[0] > time.time():
            return c[1]
        try:
            datos = await asyncio.wait_for(asyncio.to_thread(_extraer_con_ytdlp, vid), timeout=25)
        except YtDlpNoDisponible:
            raise
        except Exception as e:  # vídeo bloqueado por región, cambio de YouTube, timeout…: se usará el iframe
            print(f"[Música aviso] yt-dlp {vid}: {type(e).__name__}: {str(e)[:160]}")
            _STREAMS[vid] = (time.time() + _TTL_STREAM_FALLO, None)
            return None
    _STREAMS[vid] = (time.time() + _TTL_STREAM, datos)
    return datos


# ---------------------------------------------------------------- sugerencias y validación
def _lista_artistas(song: dict) -> list:
    """Nombres de cantantes/grupos: song.artists (API clásica) o song.performances[].artist (versiones nuevas)."""
    song = song or {}
    nombres = [x.get("name") for x in song.get("artists") or [] if x.get("name")]
    for pf in song.get("performances") or []:
        n = (pf.get("artist") or {}).get("name")
        if n and n not in nombres:
            nombres.append(n)
    return nombres


def _artistas(song: dict) -> str:
    return ", ".join(_lista_artistas(song))


def temas_de_anime(a: dict) -> dict:
    """{'openings': [{titulo, artista, url, limpio}], 'endings': [...]} en orden de aparición (url = .webm directo)."""
    salida = {"openings": [], "endings": []}
    ordenados = sorted(a.get("animethemes") or [], key=_secuencia)
    for th in ordenados:
        clave = {"OP": "openings", "ED": "endings"}.get(str(th.get("type")).upper())
        song = th.get("song") or {}
        if clave and song.get("title") and song["title"] not in [x["titulo"] for x in salida[clave]]:
            video = elegir_video(th)  # el mejor: sin créditos, mayor resolución…
            salida[clave].append({"titulo": song["title"], "artista": _artistas(song),
                                  "url": video["link"] if video else "", "limpio": bool(video and video.get("nc"))})
    return salida


def _mejor_anime(resultados: list, anime: str, info=None, confiable: bool = False):
    base = anime_base(anime)
    info = info or {}
    mejor = None
    for a in resultados:
        if not a.get("animethemes"):  # un anime sin temas no sirve
            continue
        if confiable:  # id de MyAnimeList: es esa temporada / película, sin más comprobaciones
            return (1.0, a)
        nombres = [a.get("name")] + [s.get("text") for s in _sinonimos(a)]
        if not temporada_ok(nombres, info.get("n"), info.get("oficiales") or (), anime) or not _anio_ok(a, info):
            continue
        p = max((_sim(r, x) for r in [base, normalizar_nombre(anime)] + list(info.get("oficiales") or []) for x in nombres if x), default=0.0)
        if p >= 0.55 and (mejor is None or p > mejor[0]):  # a igualdad gana el nombre más parecido
            mejor = (p, a)
    return mejor


async def _anime_en_animethemes(client, anime: str, info=None):
    info = info or await info_anime(client, anime)
    async for animes, confiable in _lotes_animethemes(client, anime, info):
        m = _mejor_anime(animes, anime, info, confiable)
        if m:
            return m[1]
    return None


def evaluar_canciones(songs: list, anime: str, tema: str) -> dict:
    """¿A qué anime(s) pertenece una canción con ese título? (función pura, sin red)"""
    _, textos = partes_tema(tema)
    base = anime_base(anime)
    coincidentes, otros = [], []
    for song in songs:
        if max((_sim(t, song.get("title")) for t in textos if song.get("title")), default=0) < 0.95 and \
           max((_sim(t, song.get("title_native")) for t in textos if song.get("title_native")), default=0) < 0.95:
            continue
        for th in song.get("animethemes") or []:
            a = th.get("anime") or {}
            nombres = [a.get("name")] + [s.get("text") for s in _sinonimos(a)]
            if max((_sim(base, x) for x in nombres if x), default=0.0) >= 0.55:
                coincidentes.append(song)
            elif a.get("name") and a["name"] not in otros:
                otros.append(a["name"])
    if coincidentes:
        s = coincidentes[0]
        return {"estado": "ok", "titulo": s.get("title") or tema, "artista": _artistas(s), "otros": []}
    if otros:
        s = next((x for x in songs if x.get("animethemes")), {})
        return {"estado": "otro_anime", "titulo": s.get("title") or tema, "artista": _artistas(s), "otros": otros[:3]}
    return {"estado": "desconocido", "titulo": tema, "artista": "", "otros": []}


# ---------------------------------------------------------------- respaldo: Jikan (MyAnimeList)
_RE_TEMA_JIKAN = re.compile(
    r'^\s*(?:#?\d+\s*:\s*)?["“«](?P<titulo>.+?)["”»]\s+by\s+(?P<artista>.+?)\s*(?:\((?:eps?\.?|episodes?)\s*[^)]*\))?\s*$', re.I)


def parsear_tema_jikan(texto: str):
    """'1: "Haruka Kanata (遥か彼方)" by ASIAN KUNG-FU GENERATION (eps 1-25)' → (título, artista) | None"""
    t = re.sub(r"\s+", " ", str(texto or "")).strip()
    if not t:
        return None
    m = _RE_TEMA_JIKAN.match(t)
    if m:
        titulo, artista = m.group("titulo").strip(), m.group("artista").strip()
    else:  # sin comillas: «Título by Artista»
        m = re.match(r"^\s*(?:#?\d+\s*:\s*)?(.+?)\s+by\s+(.+?)\s*(?:\((?:eps?\.?|episodes?)\s*[^)]*\))?\s*$", t, re.I)
        if not m:
            titulo, artista = re.sub(r"^\s*#?\d+\s*:\s*", "", t).strip(' "“”'), ""
        else:
            titulo, artista = m.group(1).strip(' "“”'), m.group(2).strip()
    # el título en japonés entre paréntesis al final sobra: «Haruka Kanata (遥か彼方)» → «Haruka Kanata»
    sin_jp = re.sub(r"\s*\([^)]*[\u3040-\u30ff\u3400-\u9fff][^)]*\)\s*$", "", titulo).strip()
    titulo = sin_jp or titulo
    artista = re.sub(r"\s*\([^)]*[\u3040-\u30ff\u3400-\u9fff][^)]*\)\s*$", "", artista).strip()
    return (titulo, artista) if titulo else None


def temas_de_jikan(datos: dict) -> dict:
    """Respuesta de /anime/{id}/themes (o el objeto «theme» antiguo) → misma forma que temas_de_anime, con url vacía."""
    datos = (datos or {}).get("data") if isinstance((datos or {}).get("data"), dict) else (datos or {})
    datos = datos.get("theme") or datos
    salida = {"openings": [], "endings": []}
    for clave, destino in (("openings", "openings"), ("endings", "endings")):
        for crudo in datos.get(clave) or []:
            p = parsear_tema_jikan(crudo)
            if p and p[0] not in [x["titulo"] for x in salida[destino]]:
                salida[destino].append({"titulo": p[0], "artista": p[1], "url": "", "limpio": False})
    return salida


def _timeout_jikan():
    """Timeout de Jikan: 4 s para conectar (si no conecta a la primera, el servidor no llega a Jikan) y 10 s para leer."""
    try:
        import httpx
        return httpx.Timeout(10.0, connect=4.0)
    except ImportError:
        return None


async def _get_jikan(client, ruta: str, params=None):
    """GET a Jikan respetando su límite (3 consultas/s y 60/min: ver _pausa) y un reintento solo si responde 429.
    Un único intento de conexión: si falla (ConnectTimeout, DNS…) Jikan se da por inaccesible el resto de la ejecución
    (en el script masivo) o 60 s (en la web). None si no hay respuesta válida (nunca lanza)."""
    global _JIKAN_CAIDO_HASTA
    if time.time() < _JIKAN_CAIDO_HASTA:
        return None
    extra = {"timeout": _timeout_jikan()} if _timeout_jikan() is not None else {}
    r = None
    for intento in range(2):
        await _pausa("jikan", 0.45)
        try:
            r = await client.get(f"{JIKAN}{ruta}", params=params, **extra)
        except Exception as e:  # ConnectTimeout, DNS, IPv6 colgado…
            _JIKAN_CAIDO_HASTA = time.time() + (86400.0 if MODO_MASIVO else 60.0)
            print(f"[Música aviso] Jikan inaccesible ({type(e).__name__}): se omite " +
                  ("durante el resto de la ejecución." if MODO_MASIVO else "durante 60 s."))
            return None
        if r.status_code == 429 and intento == 0:
            try:
                espera = min(float(r.headers.get("Retry-After", 1.5)), 8.0)
            except (TypeError, ValueError, AttributeError):
                espera = 1.5
            await asyncio.sleep(espera)
            continue
        break
    if r is None or r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None


_RE_CABECERA_TEMAS = re.compile(r"<h2[^>]*>\s*(Opening|Ending)\s+Themes?\s*</h2>|>\s*(Opening|Ending)\s+Theme\s*<", re.I)


def extraer_temas_ficha_mal(html: str) -> dict:
    """Líneas crudas de «Opening Theme» y «Ending Theme» de la ficha web de MyAnimeList (p. ej. «1: "Inori no Uta" by Yuiko Oohara (eps 1-12)»).
    Sirve con el marcado antiguo (una celda de texto) y con el nuevo (un <span> por título, artista y episodios)."""
    import html as _html
    salida = {"openings": [], "endings": []}
    cabeceras = [(m.start(), m.end(), (m.group(1) or m.group(2)).lower()) for m in _RE_CABECERA_TEMAS.finditer(html or "")]
    for i, (ini, fin, clase) in enumerate(cabeceras):
        destino = "openings" if clase == "opening" else "endings"
        if salida[destino]:
            continue
        cierre = html.find("</table>", fin)
        limite = min([x for x in (cierre if cierre > 0 else len(html), cabeceras[i + 1][0] if i + 1 < len(cabeceras) else len(html)) if x > fin] or [len(html)])
        trozo = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html[fin:limite])
        trozo = re.sub(r"(?i)</tr>|<br\s*/?>|</td>|</div>|</li>|</p>", "\n", trozo)
        trozo = _html.unescape(re.sub(r"<[^>]+>", " ", trozo))
        for linea in trozo.split("\n"):
            linea = re.sub(r"\s+", " ", linea).strip()
            if re.search(r"\sby\s", linea) and 3 < len(linea) < 300 and linea not in salida[destino]:
                salida[destino].append(linea)
    return salida


async def temas_ficha_mal(client, mal_id, nombre: str = ""):
    """Respaldo cuando AnisongDB y AnimeThemes no dan temas: GET ligero a https://myanimelist.net/anime/{mal_id} (IPv4 con cliente_http) y
    lectura de sus secciones Opening/Ending Theme. Se guardan como texto limpio (título y artista), sin vídeo. → {anime, parecido, fuente, openings, endings} | None"""
    r = await client.get(f"https://myanimelist.net/anime/{int(mal_id)}", follow_redirects=True)
    if r.status_code != 200:
        _dbg(f"ficha MAL {mal_id}: HTTP {r.status_code}")
        return None
    crudos = extraer_temas_ficha_mal(getattr(r, "text", "") or "")
    t = temas_de_jikan({"openings": crudos["openings"], "endings": crudos["endings"]})  # misma limpieza que los temas de Jikan
    _dbg(f"ficha MAL {mal_id} → {len(t['openings'])} OP, {len(t['endings'])} ED")
    if not t["openings"] and not t["endings"]:
        return None
    return {"anime": nombre, "parecido": 1.0, "fuente": "mal_web", **t}


async def temas_jikan(client, nombre: str, info=None):
    """Openings y endings oficiales de MyAnimeList vía Jikan (título y artista, sin vídeo). Con el mal_id ya resuelto va directo
    a GET /anime/{mal_id}/themes; si no, busca el anime por nombre. → {anime, parecido, openings, endings} | None"""
    inf = info or {}
    if inf.get("mal_id"):
        temas = await _get_jikan(client, f"/anime/{inf['mal_id']}/themes")
        t = temas_de_jikan(temas)
        _dbg(f"Jikan /anime/{inf['mal_id']}/themes → {len(t['openings'])} OP, {len(t['endings'])} ED")
        if t["openings"] or t["endings"]:
            return {"anime": (inf.get("oficiales") or [nombre])[0], "parecido": 1.0, "fuente": "jikan", **t}
        return None
    base = anime_base(nombre)
    datos = await _get_jikan(client, "/anime", {"q": base, "limit": 5, "sfw": "true"})
    mejor = None
    for a in (datos or {}).get("data") or []:
        nombres = [a.get("title"), a.get("title_english"), a.get("title_japanese")] + [x.get("title") for x in a.get("titles") or []]
        p = max((_sim(base, x) for x in nombres if x), default=0.0)
        if not temporada_ok(nombres, inf.get("n"), inf.get("oficiales") or (), nombre):
            continue
        if mejor is None or p > mejor[0]:
            mejor = (p, a)
    if not mejor or mejor[0] < 0.55:
        return None
    p, a = mejor
    temas = await _get_jikan(client, f"/anime/{a.get('mal_id')}/themes")
    t = temas_de_jikan(temas)
    if not t["openings"] and not t["endings"]:
        return None
    return {"anime": a.get("title") or nombre, "parecido": p, "fuente": "jikan", **t}


SIN_EMITIR = "Sin emitir / Sin temas aún"


def _sin_emitir(nombre: str, info: dict) -> dict:
    return {"fuente": "sin_emitir", "anime": (info.get("oficiales") or [nombre])[0], "parecido": 0.0,
            "openings": [], "endings": [], "estado": SIN_EMITIR}


async def temas_anime(client, nombre: str, jikan: bool = True, mal_id=None):
    """Temas oficiales de un anime. Pipeline: normaliza «T-2»/«Parte 2» → resuelve el id de MyAnimeList y los títulos oficiales
    (AniList / Jikan) → AnisongDB (vídeo TV .webm) → AnimeThemes por id de MyAnimeList y, si no, por texto limpio con fuzzy →
    (jikan=True) temas de Jikan sin url. Si el anime aún no se emite devuelve {'fuente': 'sin_emitir', 'estado': SIN_EMITIR}
    sin consultar las fuentes de temas."""
    try:
        info = await info_anime(client, nombre)
    except Exception as e:
        print(f"[Música aviso] info_anime «{nombre}»: {type(e).__name__}: {e}")
        info = {"n": numero_temporada(nombre), "parte": numero_parte(nombre), "oficiales": [], "consultas": [nombre], "resuelto": True}
    if mal_id and not info.get("mal_id"):
        info["mal_id"] = int(mal_id)  # ya conocido (vinculado o venido de MAL): no hace falta resolverlo
    if info.get("estado") == "NOT_YET_RELEASED":
        return _sin_emitir(nombre, info)
    try:
        t = await temas_anisongdb(client, nombre, info)
    except Exception as e:
        print(f"[Música aviso] AnisongDB «{nombre}»: {type(e).__name__}: {e}")
        t = None
    if t:
        return {"fuente": "anisongdb", **t}
    try:
        a = await _anime_en_animethemes(client, nombre, info)
    except Exception as e:
        print(f"[Música aviso] AnimeThemes «{nombre}»: {type(e).__name__}: {e}")
        a = None
    if a:
        nombres = [a.get("name")] + [x.get("text") for x in _sinonimos(a)]
        parecido = max((_sim(anime_base(nombre), x) for x in nombres if x), default=0.0)
        resultado = {"anime": a.get("name") or nombre, "parecido": parecido, "fuente": "animethemes", **temas_de_anime(a)}
        if resultado["openings"] or resultado["endings"]:
            return resultado
    if info.get("mal_id"):  # AnisongDB y AnimeThemes sin temas: la propia ficha web de MyAnimeList (texto, sin vídeo; no depende de Jikan)
        try:
            r = await temas_ficha_mal(client, info["mal_id"], (info.get("oficiales") or [nombre])[0])
            if r:
                return r
        except Exception as e:
            print(f"[Música aviso] ficha de MAL {info['mal_id']}: {type(e).__name__}: {e}")
    if jikan:  # sin Cloudflare y con el mal_id ya resuelto: título y artista de los OP/ED (sin vídeo)
        try:
            r = await temas_jikan(client, nombre, info)
            if r:
                return r
        except Exception as e:
            print(f"[Música aviso] Jikan «{nombre}»: {type(e).__name__}: {e}")
    # nada en ninguna fuente: emitiéndose aún, o una temporada posterior que AniList/MAL ni siquiera listan → aún sin temas
    if info.get("estado") == "RELEASING" or (info.get("n") and info.get("respondio") and not info.get("oficiales")):
        return _sin_emitir(nombre, info)
    return None


async def sugerencias(anime: str) -> dict:
    clave = ("sug", _norm(anime))
    c = _CACHE.get(clave)
    if c and c[0] > time.time():
        return c[1]
    import httpx
    vacio = {"anime": "", "openings": [], "endings": []}
    try:
        async with cliente_http(8.0) as client:
            t = await temas_anime(client, anime)
    except Exception as e:
        print(f"[Música aviso] sugerencias: {type(e).__name__}: {e}")
        return vacio
    if not t:
        return vacio
    res = {k: t[k] for k in ("anime", "fuente", "openings", "endings")}
    _CACHE[clave] = (time.time() + (_TTL if res["fuente"] in ("anisongdb", "animethemes") else 600), res)  # lo de Jikan caduca antes: AnimeThemes puede volver
    return res


async def validar(anime: str, tema: str, tipo: str) -> dict:
    """Si AnimeThemes sabe que el tema es de OTRO anime, estado «otro_anime»; si no puede saberlo, «desconocido»."""
    import httpx
    try:
        async with cliente_http(8.0) as client:
            a = await _anime_en_animethemes(client, anime)
            if a:
                th, p = mejor_tema([t for t in a.get("animethemes") or [] if str(t.get("type")).upper() == tipo], tema, None)
                if th is not None and p >= 0.75:
                    song = th.get("song") or {}
                    return {"estado": "ok", "titulo": song.get("title") or tema, "artista": _artistas(song), "otros": []}
            if time.time() < _AT_CAIDO_HASTA:
                return {"estado": "desconocido", "titulo": tema, "artista": "", "otros": []}
            status, datos = await _get_json(client, f"{ANIMETHEMES}/song", {
                "q": partes_tema(tema)[1][0] if partes_tema(tema)[1] else tema,
                "include": "artists,animethemes.anime.animesynonyms", "page[size]": 10})
            if status != 200 or datos is None:
                return {"estado": "desconocido", "titulo": tema, "artista": "", "otros": []}
            return evaluar_canciones(datos.get("songs") or [], anime, tema)
    except Exception as e:
        print(f"[Música aviso] validar: {type(e).__name__}: {e}")
        return {"estado": "desconocido", "titulo": tema, "artista": "", "otros": []}


# ---------------------------------------------------------------- entrada pública
async def buscar(anime: str, tema: str, tipo: str, n=None, url=None, solo=None) -> dict:
    clave = (_norm(anime), _norm(tema), tipo, n, url or "", solo or "")
    en_cache = _CACHE.get(clave)
    if en_cache and en_cache[0] > time.time():
        return en_cache[1]
    import httpx  # aquí y no arriba: así el resto del módulo se prueba sin red

    resultado = None
    contexto = {}
    aviso_url = ""
    async with cliente_http(8.0) as client:
        if url and not solo:  # URL pegada a mano en el formulario: manda sobre cualquier búsqueda
            try:
                resultado = await resolver_url(client, url, tema, tipo, anime)
            except Exception as e:
                print(f"[Música aviso] resolver_url: {type(e).__name__}: {e}")
            if resultado and resultado.get("no_incrustable"):  # la URL no se puede reproducir aquí: se busca el tema
                resultado = None
                aviso_url = "La URL manual no se puede incrustar (YouTube lo bloquea); se ha usado una búsqueda."
        if not resultado:
            try:  # temporada pedida y título oficial (AniList) para no mezclar temporadas
                contexto["info"] = await info_anime(client, anime)
            except Exception as e:
                print(f"[Música aviso] info_anime: {type(e).__name__}: {e}")
        if not resultado:  # fuente principal: AnisongDB (vídeo TV limpio .webm)
            try:
                resultado = await buscar_anisongdb(client, anime, tema, tipo, n, contexto)
            except Exception as e:
                print(f"[Música aviso] buscar_anisongdb: {type(e).__name__}: {e}")
        if not resultado:
            try:
                resultado = await buscar_animethemes(client, anime, tema, tipo, n, contexto)
            except Exception as e:  # red caída, JSON raro…: se prueba la siguiente fuente
                print(f"[Música aviso] buscar_animethemes: {type(e).__name__}: {e}")
        if not resultado and solo != "animethemes":  # «solo animethemes»: sin respaldo de YouTube
            try:
                resultado = await buscar_youtube(client, anime, tema, tipo, n, contexto.get("nativos") or ())
            except Exception as e:
                print(f"[Música aviso] buscar_youtube: {type(e).__name__}: {e}")
    if resultado and aviso_url:
        resultado = {**resultado, "aviso": aviso_url}
    if resultado:
        _CACHE[clave] = (time.time() + _TTL, resultado)
    return resultado or {"fuente": None}


async def sondear_animethemes(client, mal_id: int = 52991, texto: str = "Sousou no Frieren"):
    """Diagnóstico: lanza peticiones reales a AnimeThemes (búsqueda por texto y por id de MyAnimeList con cada include) y muestra
    el status y el principio del cuerpo, para ver qué sintaxis acepta la API de verdad."""
    casos = [("q", {"q": texto}), ("MAL id", {"filter[has]": "resources", "filter[site]": "MyAnimeList", "filter[external_id]": str(mal_id)}),
             ("slug", {"filter[slug]": slug_animethemes(texto)}), ("name", {"filter[name]": texto})]
    for etiqueta, filtros in casos:
        for ruta, include in _VARIANTES_ANIME:
            r = await _peticion_at(client, f"{ANIMETHEMES}{ruta}", {**filtros, "include": include, "page[size]": 3})
            cuerpo = re.sub(r"\s+", " ", str(getattr(r, "text", "") or ""))[:160]
            animes = []
            try:
                animes = (r.json() or {}).get("anime") or []
            except Exception:
                pass
            print(f"[{etiqueta}] {ruta} include={include}\n    → HTTP {r.status_code}, {len(animes)} anime. {cuerpo}")
            if r.status_code == 200:
                break  # con un include válido basta
