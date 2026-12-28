"""Sincronización de AniMag con MyAnimeList (API v2 oficial, OAuth 2.0 con PKCE).

MAL es solo un escaparate público del ESTADO y el PROGRESO. Lo que sube a MAL se limita a `status` y
`num_watched_episodes` (anime) / `num_volumes_read` (manga): puntuaciones, notas, reseñas, porcentajes, personajes
favoritos y plataformas son privados y NUNCA se envían (ver `_cuerpo_push`: lista blanca de campos).
"""
import asyncio
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import database as db

AUTH_URL = "https://myanimelist.net/v1/oauth2/authorize"
TOKEN_URL = "https://myanimelist.net/v1/oauth2/token"
API = "https://api.myanimelist.net/v2"
ENV_PATH = Path(__file__).resolve().parent / ".env"

# Estado de visualización de AniMag ↔ estado de la lista de MAL
_PROGRESO_A_MAL = {
    "anime": {"Viendo": "watching", "Completado": "completed", "En pausa": "on_hold", "Dropeado": "dropped", "Pendiente": "plan_to_watch"},
    "manga": {"Viendo": "reading", "Completado": "completed", "En pausa": "on_hold", "Dropeado": "dropped", "Pendiente": "plan_to_read"},
}
_MAL_A_PROGRESO = {tipo: {v: k for k, v in m.items()} for tipo, m in _PROGRESO_A_MAL.items()}
_EMISION_MAL = {"finished_airing": "Finalizado", "currently_airing": "En emisión", "not_yet_aired": "Próximamente",
                "finished": "Finalizado", "currently_publishing": "En emisión", "not_yet_published": "Próximamente"}
_TIPO_MAL = {"tv": "Anime", "movie": "Película", "ova": "OVA", "ona": "ONA", "special": "Especial", "tv_special": "Especial",
             "manga": "Manga", "manhwa": "Manhwa", "manhua": "Manhua", "one_shot": "One-shot", "light_novel": "Novela ligera",
             "novel": "Novela ligera"}
_CAMPOS_LISTA = {
    "anime": "list_status,status,num_episodes,title,main_picture,media_type,start_date,alternative_titles",
    "manga": "list_status,status,num_chapters,num_volumes,title,main_picture,media_type,start_date,alternative_titles",
}


class MalError(Exception):
    pass


class MalNoConectado(MalError):
    pass


# ---------------------------------------------------------------- configuración (backend/.env)
def _leer_env() -> dict:
    datos = {}
    try:
        for linea in ENV_PATH.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            k, v = linea.split("=", 1)
            datos[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return datos


def cargar_config(redirect_por_defecto: str = "") -> dict:
    """MAL_CLIENT_ID, MAL_CLIENT_SECRET (solo si la app de MAL es de tipo «web») y MAL_REDIRECT_URI: variables de entorno o backend/.env."""
    env = _leer_env()
    pick = lambda k: (os.environ.get(k) or env.get(k) or "").strip()
    return {"client_id": pick("MAL_CLIENT_ID"), "client_secret": pick("MAL_CLIENT_SECRET"),
            "redirect_uri": pick("MAL_REDIRECT_URI") or redirect_por_defecto}


# ---------------------------------------------------------------- OAuth 2.0 (PKCE)
def url_autorizacion(redirect_por_defecto: str = "") -> str:
    """Prepara el enlace para vincular la cuenta. MAL solo admite PKCE con método «plain»: code_challenge = code_verifier."""
    cfg = cargar_config(redirect_por_defecto)
    if not cfg["client_id"]:
        raise MalError("Falta MAL_CLIENT_ID en backend/.env (créalo en myanimelist.net/apiconfig).")
    verificador = secrets.token_urlsafe(72)[:96]  # 43-128 caracteres
    estado = secrets.token_urlsafe(16)
    db.guardar_ajuste("mal_pkce", {"verificador": verificador, "estado": estado, "redirect_uri": cfg["redirect_uri"], "creado": time.time()})
    params = {"response_type": "code", "client_id": cfg["client_id"], "state": estado,
              "code_challenge": verificador, "code_challenge_method": "plain"}
    if cfg["redirect_uri"]:
        params["redirect_uri"] = cfg["redirect_uri"]
    return f"{AUTH_URL}?{urlencode(params)}"


def _guardar_tokens(r_json: dict, usuario=None):
    previo = db.obtener_ajuste("mal_auth", {}) or {}
    db.guardar_ajuste("mal_auth", {
        "access_token": r_json["access_token"],
        "refresh_token": r_json.get("refresh_token") or previo.get("refresh_token", ""),
        "expires_at": time.time() + float(r_json.get("expires_in") or 3600),
        "usuario": usuario if usuario is not None else previo.get("usuario", ""),
    })


async def _pedir_token(client, datos: dict):
    cfg = cargar_config()
    cuerpo = {"client_id": cfg["client_id"], **datos}
    if cfg["client_secret"]:
        cuerpo["client_secret"] = cfg["client_secret"]
    try:
        r = await client.request("POST", TOKEN_URL, data=cuerpo, headers={"Content-Type": "application/x-www-form-urlencoded"})
    except Exception as e:  # noqa: BLE001
        raise MalError(f"No se pudo contactar con MyAnimeList ({type(e).__name__}).") from e
    if r.status_code != 200:
        detalle = ""
        try:
            j = r.json()
            detalle = j.get("hint") or j.get("message") or j.get("error") or ""
        except Exception:  # noqa: BLE001
            pass
        raise MalError(f"MyAnimeList rechazó la autorización ({r.status_code}). {detalle}".strip())
    return r.json()


async def intercambiar_codigo(client, codigo: str, estado=None) -> str:
    """Cambia el `code` del callback por access_token + refresh_token y los guarda. → nombre de usuario de MAL."""
    pkce = db.obtener_ajuste("mal_pkce")
    if not pkce:
        raise MalError("No hay una vinculación en curso: pulsa de nuevo «Conectar cuenta MAL».")
    if estado and estado != pkce.get("estado"):
        raise MalError("La respuesta de MyAnimeList no corresponde a esta vinculación (state distinto).")
    if time.time() - float(pkce.get("creado") or 0) > 3600:
        raise MalError("La vinculación caducó: vuelve a pulsar «Conectar cuenta MAL».")
    datos = {"grant_type": "authorization_code", "code": codigo.strip(), "code_verifier": pkce["verificador"]}
    if pkce.get("redirect_uri"):
        datos["redirect_uri"] = pkce["redirect_uri"]
    tokens = await _pedir_token(client, datos)
    _guardar_tokens(tokens, "")
    db.borrar_ajuste("mal_pkce")
    try:
        usuario = (await _api(client, "GET", f"{API}/users/@me")).json().get("name", "")
    except Exception:  # noqa: BLE001
        usuario = ""
    _guardar_tokens(tokens, usuario)
    return usuario


_BLOQUEO_TOKEN = None


async def token_valido(client, forzar: bool = False) -> str:
    """Access token vigente; si caduca en menos de 5 minutos (o `forzar`) se renueva con el refresh_token."""
    global _BLOQUEO_TOKEN
    if _BLOQUEO_TOKEN is None:
        _BLOQUEO_TOKEN = asyncio.Lock()
    async with _BLOQUEO_TOKEN:
        auth = db.obtener_ajuste("mal_auth")
        if not auth or not auth.get("access_token"):
            raise MalNoConectado("Aún no has vinculado tu cuenta de MyAnimeList.")
        if forzar or time.time() > float(auth.get("expires_at") or 0) - 300:
            if not auth.get("refresh_token"):
                raise MalNoConectado("La sesión de MyAnimeList caducó: vuelve a conectar la cuenta.")
            try:
                tokens = await _pedir_token(client, {"grant_type": "refresh_token", "refresh_token": auth["refresh_token"]})
            except MalError as e:
                raise MalNoConectado(f"No se pudo renovar la sesión de MyAnimeList: vuelve a conectar la cuenta. ({e})") from e
            _guardar_tokens(tokens)
            auth = db.obtener_ajuste("mal_auth")
        return auth["access_token"]


def estado_conexion(redirect_por_defecto: str = "") -> dict:
    cfg = cargar_config(redirect_por_defecto)
    auth = db.obtener_ajuste("mal_auth") or {}
    ultima = db.obtener_ajuste("mal_ultima_sync") or {}
    return {"configurado": bool(cfg["client_id"]), "conectado": bool(auth.get("access_token")), "usuario": auth.get("usuario", ""),
            "redirect_uri": cfg["redirect_uri"], "ultima_sync": ultima}


def desconectar():
    db.borrar_ajuste("mal_auth")
    db.borrar_ajuste("mal_pkce")


# ---------------------------------------------------------------- cliente de la API (ritmo, renovación y reintentos)
_ULTIMA_PETICION = [0.0]
PAUSA_API = 0.4  # s entre peticiones: MAL no publica un límite, pero devuelve 429/403 si se le aprieta


async def _ritmo():
    espera = _ULTIMA_PETICION[0] + PAUSA_API - time.monotonic()
    if espera > 0:
        await asyncio.sleep(espera)
    _ULTIMA_PETICION[0] = time.monotonic()


async def _api(client, metodo: str, url: str, *, params=None, datos=None, reintentos: int = 3):
    """Petición autenticada: renueva el token si responde 401 y reintenta 429/5xx con espera creciente."""
    refrescado = False
    ultimo_error = None
    for intento in range(reintentos + 1):
        token = await token_valido(client)
        await _ritmo()
        try:
            r = await client.request(metodo, url, params=params, data=datos, headers={"Authorization": f"Bearer {token}"})
        except Exception as e:  # noqa: BLE001  (timeouts, DNS…)
            ultimo_error = e
            if intento < reintentos:
                await asyncio.sleep(min(2 ** intento * 2, 15))
                continue
            raise MalError(f"No se pudo contactar con MyAnimeList ({type(e).__name__}).") from e
        if r.status_code == 401 and not refrescado:
            refrescado = True
            await token_valido(client, forzar=True)
            continue
        if r.status_code in (429, 500, 502, 503, 504) and intento < reintentos:
            try:
                espera = float(r.headers.get("Retry-After", 0)) or min(2 ** intento * 2, 20)
            except (TypeError, ValueError, AttributeError):
                espera = min(2 ** intento * 2, 20)
            await asyncio.sleep(min(espera, 30))
            continue
        return r
    raise MalError(f"No se pudo contactar con MyAnimeList ({type(ultimo_error).__name__ if ultimo_error else 'sin respuesta'}).")


async def lista_mal(client, tipo: str, progreso=None):
    """Toda la lista del usuario (`animelist` o `mangalist`): páginas de 100 recorriendo paging.next, la más reciente primero."""
    url = f"{API}/users/@me/{'animelist' if tipo == 'anime' else 'mangalist'}"
    params = {"fields": _CAMPOS_LISTA[tipo], "sort": "list_updated_at", "limit": 100}
    entradas = []
    while url:
        r = await _api(client, "GET", url, params=params)
        if r.status_code != 200:
            raise MalError(f"MyAnimeList devolvió {r.status_code} al leer tu lista de {tipo}.")
        j = r.json()
        entradas.extend(j.get("data") or [])
        if progreso:
            progreso(len(entradas))
        url, params = (j.get("paging") or {}).get("next"), None  # next ya trae todos los parámetros
    return entradas


def _entero(x) -> int:
    """Total guardado como texto («12», «?», «») → número; 0 si no hay."""
    m = re.search(r"\d+", str(x or ""))
    return int(m.group()) if m else 0


def _contadores(tipo: str, item: dict, nodo=None) -> dict:
    """Progreso REAL de una temporada de AniMag, listo para MAL: {'num_watched_episodes'} (anime) o {'num_chapters_read', 'num_volumes_read'}
    (manga). Una entrada «Completado» con el contador vacío (AniMag a veces guarda el total pero no los vistos) cuenta como terminada:
    vistos si hay; si no, el total de AniMag y, en su defecto, el total de MAL. Un contador a 0 NO aparece: así nunca se baja a 0 lo que MAL ya tiene."""
    nodo = nodo or {}
    if item.get("clase") != "temporada":
        return {}
    completado = item.get("progreso") == "Completado"
    if tipo == "anime":
        n = int(item.get("episodios_vistos") or 0)
        if n <= 0 and completado:
            n = _entero(item.get("episodios")) or int(nodo.get("num_episodes") or 0)
        return {"num_watched_episodes": n} if n > 0 else {}
    cap, vol = int(item.get("episodios_vistos") or 0), int(item.get("tomos_leidos") or 0)
    if cap <= 0 and completado:
        cap = _entero(item.get("episodios")) or int(nodo.get("num_chapters") or 0)
    if vol <= 0 and completado:
        vol = _entero(item.get("tomos")) or int(nodo.get("num_volumes") or 0)
    out = {}
    if cap > 0:
        out["num_chapters_read"] = cap
    if vol > 0:
        out["num_volumes_read"] = vol
    return out


def _cuerpo_push(tipo: str, item: dict, nodo=None) -> dict:
    """Lo ÚNICO que AniMag envía a MAL: estado y progreso. Lista blanca: ningún dato privado puede colarse (nunca `score`)."""
    cuerpo = {"status": _PROGRESO_A_MAL[tipo].get(item.get("progreso"), _PROGRESO_A_MAL[tipo]["Pendiente"])}
    cuerpo.update(_contadores(tipo, item, nodo))
    assert set(cuerpo) <= {"status", "num_watched_episodes", "num_chapters_read", "num_volumes_read"}
    return cuerpo


async def actualizar_en_mal(client, tipo: str, mal_id: int, cuerpo: dict):
    ruta = f"{API}/{'anime' if tipo == 'anime' else 'manga'}/{int(mal_id)}/my_list_status"
    r = await _api(client, "PATCH", ruta, datos=cuerpo)  # application/x-www-form-urlencoded
    if r.status_code != 200:
        raise MalError(f"MAL devolvió {r.status_code} al actualizar {mal_id}")
    return r.json()


# ---------------------------------------------------------------- fechas y nombres
def _fecha(s):
    """ISO con o sin zona → datetime UTC con zona; None si no vale (AniMag guarda UTC sin zona, MAL con «+00:00»)."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def _iso_utc(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(tzinfo=None).isoformat()


def _clave(texto: str) -> str:
    return re.sub(r"[\W_]+", "", str(texto or "").casefold())


def _nombres_mal(nodo: dict) -> list:
    alt = nodo.get("alternative_titles") or {}
    return [x for x in [nodo.get("title"), alt.get("en"), alt.get("ja")] + list(alt.get("synonyms") or []) if x]


# ---------------------------------------------------------------- decisión por entrada
def decidir(tipo: str, item: dict, ls: dict, nodo=None):
    """Compara una entrada de AniMag con su list_status de MAL. → ('igual'|'push'|'pull', datos).
    Gana el lado actualizado más recientemente (actualizado_en de AniMag vs updated_at de MAL) y solo cambia estado y progreso."""
    mal_prog = _MAL_A_PROGRESO[tipo].get(ls.get("status"), "Pendiente")
    n_mal = int(ls.get("num_episodes_watched" if tipo == "anime" else "num_volumes_read") or 0)
    cap_mal = int(ls.get("num_chapters_read") or 0)
    cuerpo = _cuerpo_push(tipo, item, nodo)
    valores_mal = {"status": ls.get("status"), "num_watched_episodes": int(ls.get("num_episodes_watched") or 0),
                   "num_chapters_read": cap_mal, "num_volumes_read": int(ls.get("num_volumes_read") or 0)}
    push_dif = any(valores_mal.get(k) != v for k, v in cuerpo.items())
    # Reparación: terminado en ambos lados pero MAL con el contador a 0 (quedó así tras una sincronización antigua) y AniMag sabe el total:
    # se corrige en MAL sin mirar fechas (la subida errónea hizo que MAL pareciera «más reciente»).
    claves = ["num_watched_episodes"] if tipo == "anime" else ["num_chapters_read", "num_volumes_read"]
    if (item.get("progreso") == "Completado" and ls.get("status") == "completed"
            and any(k in cuerpo and valores_mal[k] == 0 for k in claves)):
        return "push", cuerpo

    pull = {"progreso": mal_prog}
    if item.get("clase") == "temporada":
        if tipo == "anime":
            pull["vistos"] = n_mal
        else:  # manga: tomos en `tomos_leidos`, capítulos en `episodios_vistos`; un 0 de MAL no borra lo anotado en AniMag
            if n_mal > 0 or int(item.get("tomos_leidos") or 0) == 0:
                pull["tomos_leidos"] = n_mal
            if cap_mal > 0 or int(item.get("episodios_vistos") or 0) == 0:
                pull["vistos"] = cap_mal
    efectivo = _contadores(tipo, item, nodo)  # lo que AniMag realmente lleva (un «Completado» con contador vacío vale el total)
    ev = efectivo.get("num_watched_episodes" if tipo == "anime" else "num_chapters_read", 0)
    tv = efectivo.get("num_volumes_read", 0)
    pull_dif = (mal_prog != item.get("progreso")
                or (pull.get("vistos") is not None and pull["vistos"] != ev)
                or (pull.get("tomos_leidos") is not None and pull["tomos_leidos"] != tv))

    f_mal, f_loc = _fecha(ls.get("updated_at")), _fecha(item.get("actualizado_en"))
    if f_loc and (not f_mal or f_loc > f_mal):
        return ("push", cuerpo) if push_dif else ("igual", None)
    if pull_dif:
        if mal_prog == "Completado" and tipo == "anime":  # completado en MAL: todos los episodios vistos
            total = int(ls.get("_total") or 0)
            if total:
                pull["vistos"] = max(pull.get("vistos") or 0, total)
        return "pull", {**pull, "fecha": _iso_utc(f_mal) if f_mal else None}
    return "igual", None


# ---------------------------------------------------------------- resolver mal_id de entradas nuevas / antiguas
_Q_MANGA = ("query($s:String){Page(perPage:10){media(search:$s,type:MANGA,sort:SEARCH_MATCH){"
            "id idMal format title{romaji english native} synonyms}}}")


async def _buscar_manga_anilist(client, nombre: str):
    import musica_service as ms
    try:
        await ms._pausa("anilist", 0.8)
        r = await client.post(ms.ANILIST, json={"query": _Q_MANGA, "variables": {"s": nombre}})
        if r.status_code != 200:
            return None
        medios = (((r.json() or {}).get("data") or {}).get("Page") or {}).get("media") or []
    except Exception:  # noqa: BLE001
        return None
    mejor, p_mejor = None, 0.0
    for m in medios:
        if not m.get("idMal") or m.get("format") == "NOVEL":
            continue
        p = max((ms._sim(nombre, t) for t in ms._titulos_anilist(m)), default=0.0)
        if p > p_mejor:
            mejor, p_mejor = m, p
    return mejor["idMal"] if mejor and p_mejor >= 0.9 else None


async def _buscar_en_mal(client, tipo: str, nombre: str):
    """Plan B (solo con sesión): /anime?q= o /manga?q= de MAL; se acepta un título casi idéntico."""
    import musica_service as ms
    try:
        r = await _api(client, "GET", f"{API}/{tipo}", params={"q": nombre[:64], "limit": 8, "fields": "alternative_titles"})
        if r.status_code != 200:
            return None
        datos = r.json().get("data") or []
    except MalError:
        return None
    mejor, p_mejor = None, 0.0
    for d in datos:
        nodo = d.get("node") or {}
        p = max((ms._sim(nombre, t) for t in _nombres_mal(nodo)), default=0.0)
        if p > p_mejor:
            mejor, p_mejor = nodo, p
    return mejor.get("id") if mejor and p_mejor >= 0.9 else None


async def resolver_mal_id(client, tipo_obra: str, nombre: str, con_sesion: bool = True):
    """mal_id de un título de AniMag: AniList (`idMal`) y, si no hay coincidencia firme, búsqueda directa en MAL."""
    import musica_service as ms
    nombre = (nombre or "").strip()
    if not nombre:
        return None
    mid = None
    if str(tipo_obra).lower() == "anime":
        info = await ms.info_anime(client, nombre, jikan=False)
        mid = info.get("mal_id")
    else:
        mid = await _buscar_manga_anilist(client, nombre)
    if not mid and con_sesion and db.obtener_ajuste("mal_auth"):
        mid = await _buscar_en_mal(client, "anime" if str(tipo_obra).lower() == "anime" else "manga", nombre)
    return int(mid) if mid else None


async def vincular_temporada_nueva(temporada_id: str):
    """Tarea en segundo plano tras crear una temporada: busca su mal_id y lo guarda (sin sobrescribir uno existente)."""
    import musica_service as ms
    try:
        with db.get_connection() as conn:
            f = conn.execute("SELECT t.nombre, t.mal_id, o.nombre AS obra, o.tipo_obra FROM temporadas t JOIN obras o ON o.id = t.obra_id "
                             "WHERE t.id = ?", (temporada_id,)).fetchone()
        if not f or f["mal_id"]:
            return
        nombre = f["nombre"] or f["obra"]
        async with ms.cliente_http(10.0, 8.0) as client:
            mid = await resolver_mal_id(client, f["tipo_obra"], nombre)
        if mid:
            db.fijar_mal_id("temporada", temporada_id, mid)
    except Exception as e:  # noqa: BLE001
        print(f"[MAL aviso] mal_id de «{temporada_id}»: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- análisis de títulos y emparejamiento
# En AniMag una Obra agrupa la franquicia («Re:Zero») y cada temporada/película es una entrada («Re:Zero T-4»); MAL devuelve cada
# temporada suelta con su título oficial. Para unirlas se reduce cada título a (palabras de la franquicia, temporada, parte).
_RE_ROMANO_SUELTO = re.compile(r"(?<![\w'])(II|III|IV|V|VI|VII|VIII)(?![\w'])")
_RE_FINAL = re.compile(r"\bfinal\s+season\b|\btemporada\s+final\b", re.I)
_RE_DIGITO_FINAL = re.compile(r"[^\d\s]\s*([2-9])\s*$")
_ROMANO_N = {"II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8}


def analizar(titulo: str) -> dict:
    """«Mushoku Tensei III: Isekai Ittara Honki Dasu Part 2» → {'tokens': [mushoku, tensei], 'n': 3, 'parte': 2, 'marcado': True}.
    «Re:Zero T-4» y «Re:Zero kara Hajimeru Isekai Seikatsu 4th Season» dan los dos n=4 y comparten las palabras «re zero»."""
    import musica_service as ms
    t = re.sub(r"\([^)]*\)", " ", str(titulo or ""))
    cortes, n = [], None
    for patron in (ms._RE_SEASON, ms._RE_T):
        for m in patron.finditer(t):
            v = int(next(g for g in m.groups() if g))
            if v > 1:
                cortes.append(m.start())
                n = n or v
    for m in _RE_ROMANO_SUELTO.finditer(t):
        if m.start() > 0:  # «V» o «II» al principio son parte del título
            cortes.append(m.start())
            n = n or _ROMANO_N[m.group(1)]
    for m in ms._RE_PART.finditer(t):
        cortes.append(m.start())
    for m in re.finditer(r"\b\d(?:st|nd|rd|th)\s+cour\b", t, re.I):
        cortes.append(m.start())
    final = bool(_RE_FINAL.search(t))
    if final:
        cortes.append(_RE_FINAL.search(t).start())
    m = _RE_DIGITO_FINAL.search(t.strip())
    if m and n is None and not final and not cortes:  # «Part 2» o «Cour 2» al final no son una temporada
        n = int(m.group(1))
        cortes.append(m.start(1))
    corte = min([c for c in cortes if c > 0], default=None)
    base = t[:corte] if corte else ms._RE_TEMPORADA.sub(" ", t)
    return {"base_txt": re.sub(r"\s+", " ", base).strip(), "full": _clave(t), "tokens": ms._tokens_clave(base), "n": n or 1, "parte": ms.numero_parte(t),
            "marcado": bool(n) or bool(ms.numero_parte(t)), "final": final}


def _anio(x):
    m = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", str(x or ""))
    return int(m.group()) if m else None


def _subconjunto(a: list, b: list) -> bool:
    return bool(a) and set(a) <= set(b)


def _puntuar(analisis_item: list, analisis_mal: list, anio_item, anio_mal, permitir_amplio: bool) -> int:
    """0 = no coincide; 4 título idéntico; 3 misma franquicia, temporada y parte; 2 / 1 la franquicia de uno contiene la del otro
    (con marca de temporada explícita = 2; sin ella = 1, y entonces el año de estreno tiene que cuadrar)."""
    mejor = 0
    for a in analisis_item:
        for b in analisis_mal:
            if a["full"] and a["full"] == b["full"]:
                return 4
            if not permitir_amplio or a["final"] or b["final"] or (a["n"], a["parte"]) != (b["n"], b["parte"]):
                continue
            if a["tokens"] and a["tokens"] == b["tokens"]:
                mejor = max(mejor, 3)
            elif _subconjunto(a["tokens"], b["tokens"]) or _subconjunto(b["tokens"], a["tokens"]):
                if anio_item and anio_mal and abs(anio_item - anio_mal) > 1:
                    continue
                if a["marcado"] or b["marcado"]:
                    mejor = max(mejor, 2)
                elif anio_item and anio_mal:
                    mejor = max(mejor, 1)
    return mejor


def _analisis_item(it: dict) -> list:
    nombres = [it.get("nombre")]
    if it["clase"] == "temporada" and it.get("obra_nombre") and not analizar(it.get("nombre"))["tokens"]:
        nombres.append(f"{it['obra_nombre']} {it.get('nombre') or ''}")  # «Temporada 2» suelta: se le antepone la franquicia
    return [analizar(x) for x in nombres if x]


def _tipo_ancho(tipo: str, nodo: dict) -> bool:
    """El emparejamiento «aproximado» solo vale para series (en anime: TV/ONA); películas, OVAs y especiales solo por título idéntico."""
    return tipo == "manga" or nodo.get("media_type") in (None, "tv", "ona")


def emparejar(tipo: str, entradas: list, items: list) -> dict:
    """{mal_id: item} para las entradas de la lista de MAL que corresponden a una temporada (u obra sin temporadas) ya existente
    en AniMag sin mal_id. Asignación uno a uno: gana siempre el mejor parecido."""
    libres = [it for it in items if not it.get("mal_id")]
    ya = {int(it["mal_id"]) for it in items if it.get("mal_id")}
    analisis = {id(it): _analisis_item(it) for it in libres}
    pares = []
    for e in entradas:
        nodo = e.get("node") or {}
        if not nodo.get("id") or int(nodo["id"]) in ya:
            continue
        am = [analizar(x) for x in _nombres_mal(nodo)]
        anio_mal = _anio(nodo.get("start_date"))
        for it in libres:
            p = _puntuar(analisis[id(it)], am, _anio(it.get("anio")), anio_mal, _tipo_ancho(tipo, nodo))
            if p:
                pares.append((p, int(nodo["id"]), it))
    pares.sort(key=lambda x: -x[0])
    res, usados = {}, set()
    for p, mid, it in pares:
        if mid in res or id(it) in usados:
            continue
        res[mid] = it
        usados.add(id(it))
    return res


def _indice_obras(tipo: str) -> list:
    """Obras de AniMag con las palabras de su franquicia (de su nombre y del de cada una de sus temporadas)."""
    indice = []
    for o in db.obtener_obras(tipo):
        juegos = {tuple(analizar(o["nombre"])["tokens"])}
        for t in o["temporadas"]:
            juegos.add(tuple(analizar(t.get("nombre"))["tokens"]))
        indice.append({"id": o["id"], "nombre": o["nombre"], "juegos": [j for j in juegos if sum(len(w) for w in j) >= 5]})
    return indice


def buscar_obra_padre(indice: list, nodo: dict):
    """Obra existente de la que esta entrada de MAL es una temporada/película más: las palabras de la franquicia de la obra
    (en orden) abren alguno de los títulos de MAL. Gana la franquicia más larga; si dos obras empatan no se adivina."""
    candidatos = [analizar(x)["tokens"] for x in _nombres_mal(nodo)]
    mejor, largo, empate = None, 0, False
    for o in indice:
        for j in o["juegos"]:
            if any(c[:len(j)] == list(j) for c in candidatos if len(c) >= len(j)):
                if len(j) > largo:
                    mejor, largo, empate = o, len(j), False
                elif len(j) == largo and mejor and mejor["id"] != o["id"]:
                    empate = True
    return None if empate else mejor


def _titulo_principal(nodo: dict) -> str:
    return (nodo.get("alternative_titles") or {}).get("en") or nodo.get("title") or f"MAL {nodo.get('id')}"


def _nombre_base(titulo: str) -> str:
    """Título sin la marca de temporada: «Foo 2nd Season» → «Foo»."""
    return re.sub(r"[\s:\-–—]+$", "", analizar(titulo)["base_txt"]).strip() or titulo


def nombre_temporada(obra_nombre: str, nodo: dict) -> str:
    """Nombre de la entrada nueva con la convención de AniMag: «Re:Zero T-4», «Made in Abyss Parte 2»; películas, OVAs y temporadas con
    subtítulo conservan su título."""
    a = analizar(_titulo_principal(nodo))
    if a["n"] > 1:
        return f"{obra_nombre} T-{a['n']}" + (f" Parte {a['parte']}" if a["parte"] else "")
    if a["parte"] and not a["final"]:
        return f"{obra_nombre} Parte {a['parte']}"
    return _titulo_principal(nodo)


def _total_mal(tipo: str, nodo: dict) -> int:
    return int(nodo.get("num_episodes" if tipo == "anime" else "num_volumes") or 0)


async def _descargar_portada(client, url: str, uploads: Path, optimizar):
    if not url:
        return ""
    import uuid
    try:
        r = await client.get(url)
        if r.status_code != 200 or not r.content:
            return ""
        ext = Path(url.split("?")[0]).suffix.lower()
        ext = ext if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".jpg"
        datos, ext = await asyncio.to_thread(optimizar, r.content, ext)
        nombre = f"{uuid.uuid4().hex[:12]}{ext}"
        (uploads / nombre).write_bytes(datos)
        return f"/uploads/{nombre}"
    except Exception as e:  # noqa: BLE001
        print(f"[MAL aviso] portada: {type(e).__name__}")
        return ""


# ---------------------------------------------------------------- sincronización
async def sincronizar(client, tipos: list, uploads: Path, optimizar_portada, avance=None, simular: bool = False) -> dict:
    """MAL ⇄ AniMag para `tipos` (['anime'], ['manga'] o ambos). Devuelve {'actualizados_mal', 'actualizados_animag', 'nuevos', 'vinculados', 'errores', 'detalle'}.
    Cada entrada de MAL se resuelve así: 1) por mal_id; 2) por título contra TODAS las temporadas de AniMag (T-2 ≈ 2nd Season, Parte 2 ≈ Part 2,
    títulos en inglés, japonés y sinónimos) y se le asigna su mal_id; 3) si es nueva pero su franquicia ya existe, entra como una temporada más
    de esa Obra; 4) solo si la franquicia es nueva se crea una Obra. Nunca se envía puntuación ni nada privado."""
    avance = avance or (lambda *_: None)
    res = {"actualizados_mal": 0, "actualizados_animag": 0, "nuevos": 0, "vinculados": 0, "sin_cambios": 0, "errores": 0, "detalle": []}
    await token_valido(client)  # falla pronto si no hay sesión
    for tipo in tipos:
        avance(f"Leyendo tu lista de {tipo} en MAL…")
        entradas = await lista_mal(client, tipo, lambda n, t=tipo: avance(f"Leyendo tu lista de {t} en MAL… ({n})"))
        items = db.elementos_para_mal(tipo)
        por_id = {int(it["mal_id"]): it for it in items if it.get("mal_id")}
        for mid, it in emparejar(tipo, entradas, items).items():  # vinculación por título
            por_id[mid] = it
            res["vinculados"] += 1
            res["detalle"].append(f"Vinculado: {it['nombre']} ↔ MAL {mid}")
            if not simular:
                db.fijar_mal_id(it["clase"], it["id"], mid)
            it["mal_id"] = mid
        indice = _indice_obras(tipo)
        # las que no existen: primero las temporadas 1 / sin marca, para que sus secuelas encuentren ya la Obra creada
        nuevas, resto = [], []
        for e in entradas:
            nodo = (e.get("node") or {})
            if not nodo.get("id"):
                continue
            (resto if int(nodo["id"]) in por_id else nuevas).append(e)
        def orden_nueva(e):
            a = analizar(_titulo_principal(e["node"]))
            return (a["n"], a["parte"] or 0)
        nuevas.sort(key=orden_nueva)
        total = len(entradas)
        for i, e in enumerate(resto + nuevas, 1):
            nodo, ls = e.get("node") or {}, e.get("list_status") or {}
            mid = int(nodo["id"])
            avance(f"Sincronizando {tipo}: {i}/{total}")
            item = por_id.get(mid)
            try:
                if not item:
                    res["nuevos"] += 1
                    padre = buscar_obra_padre(indice, nodo)
                    res["detalle"].append(f"Nuevo: {nodo.get('title')}" + (f" → dentro de «{padre['nombre']}»" if padre else ""))
                    if not simular:
                        obra_id, nombre_obra = await _crear_nuevo(client, tipo, nodo, ls, uploads, optimizar_portada, padre)
                        if not padre:  # la franquicia nueva ya puede recibir sus secuelas
                            indice.append({"id": obra_id, "nombre": nombre_obra,
                                           "juegos": [tuple(analizar(nombre_obra)["tokens"])] if sum(len(w) for w in analizar(nombre_obra)["tokens"]) >= 5 else []})
                    continue
                ls = {**ls, "_total": _total_mal(tipo, nodo)}
                accion, datos = decidir(tipo, item, ls, nodo)
                if accion == "pull":
                    res["actualizados_animag"] += 1
                    res["detalle"].append(f"AniMag ← MAL: {item['nombre']}")
                    if not simular:
                        db.aplicar_estado_mal(item["clase"], item["id"], datos["progreso"], datos.get("vistos"),
                                              datos.get("tomos_leidos"), datos.get("fecha"))
                elif accion == "push":
                    res["actualizados_mal"] += 1
                    res["detalle"].append(f"AniMag → MAL: {item['nombre']}")
                    if not simular:
                        await actualizar_en_mal(client, tipo, mid, datos)
                else:
                    res["sin_cambios"] += 1
            except MalNoConectado:
                raise
            except Exception as ex:  # noqa: BLE001
                res["errores"] += 1
                print(f"[MAL aviso] «{nodo.get('title')}»: {type(ex).__name__}: {ex}")
        # AniMag → MAL: lo que está vinculado y MAL no tiene en su lista (la lista devuelta cubre toda la cuenta)
        en_mal = {int((e.get("node") or {}).get("id") or 0) for e in entradas}
        for item in items:
            mid = item.get("mal_id")
            if not mid or int(mid) in en_mal:
                continue
            try:
                cuerpo = _cuerpo_push(tipo, item)
                res["actualizados_mal"] += 1
                res["detalle"].append(f"AniMag → MAL (alta): {item['nombre']}")
                avance(f"Subiendo a MAL: {item['nombre']}")
                if not simular:
                    await actualizar_en_mal(client, tipo, mid, cuerpo)
            except MalNoConectado:
                raise
            except Exception as ex:  # noqa: BLE001
                res["actualizados_mal"] -= 1
                res["errores"] += 1
                print(f"[MAL aviso] «{item['nombre']}»: {type(ex).__name__}: {ex}")
    if not simular:
        db.guardar_ajuste("mal_ultima_sync", {"fecha": datetime.utcnow().isoformat(), **{k: res[k] for k in ("actualizados_mal", "actualizados_animag", "nuevos", "vinculados", "errores")}})
    return res


async def _crear_nuevo(client, tipo: str, nodo: dict, ls: dict, uploads: Path, optimizar, padre=None):
    """Crea la entrada que MAL tiene y AniMag no, con todo lo privado vacío. → (id de la obra, nombre de la obra)."""
    estado = _MAL_A_PROGRESO[tipo].get(ls.get("status"), "Pendiente")
    f_mal = _fecha(ls.get("updated_at"))
    datos = {"tipo": _TIPO_MAL.get(nodo.get("media_type"), ""), "estado_emision": _EMISION_MAL.get(nodo.get("status"), ""),
             "anio_publicacion": (nodo.get("start_date") or "")[:4]}
    if tipo == "anime":
        datos["episodios"] = str(nodo.get("num_episodes") or "") if nodo.get("num_episodes") else ""
        n = int(ls.get("num_episodes_watched") or 0)
        datos["episodios_vistos"] = (int(nodo.get("num_episodes") or 0) or n) if estado == "Completado" else n
    else:
        datos["tomos"] = str(nodo.get("num_volumes") or "") if nodo.get("num_volumes") else ""
        datos["tomos_leidos"] = int(ls.get("num_volumes_read") or 0)
        datos["episodios"] = str(nodo.get("num_chapters") or "") if nodo.get("num_chapters") else ""  # en manga, «episodios» = capítulos
        datos["episodios_vistos"] = int(ls.get("num_chapters_read") or 0)
    pic = nodo.get("main_picture") or {}
    datos["portada"] = await _descargar_portada(client, pic.get("large") or pic.get("medium") or "", uploads, optimizar)
    fecha = _iso_utc(f_mal) if f_mal else None
    if padre:
        nombre = nombre_temporada(padre["nombre"], nodo)
        _, obra_id = db.crear_desde_mal(tipo, nombre, estado, nodo.get("id"), datos, fecha, obra_id=padre["id"])
        return obra_id, padre["nombre"]
    a = analizar(_titulo_principal(nodo))
    nombre_obra = _nombre_base(_titulo_principal(nodo)) if (a["n"] > 1 or a["parte"]) else _titulo_principal(nodo)
    _, obra_id = db.crear_desde_mal(tipo, nombre_temporada(nombre_obra, nodo), estado, nodo.get("id"), datos, fecha, nombre_obra=nombre_obra)
    return obra_id, nombre_obra


# ---------------------------------------------------------------- reparación de obras sueltas creadas por una importación anterior
def _sin_datos_privados(t: dict) -> bool:
    """Entrada que solo tiene lo que trae MAL: sin puntuación, notas, personajes, plataformas ni porcentajes emocionales."""
    atributos = t.get("atributos") or {}
    return (not float(t.get("estrellas") or 0) and not (t.get("momentos") or "").strip() and not t.get("personajes")
            and not t.get("plataformas") and not any(atributos.values()))


def reparar_obras_sueltas(tipo: str, nodos: dict, simular: bool = False, desde=None) -> list:
    """Deshace las Obras sueltas que una sincronización anterior creó por cada temporada de MAL. Se consideran sueltas las Obras con UNA sola
    entrada, con mal_id y sin datos privados (opcionalmente creadas desde `desde`, 'AAAA-MM-DD'). Cada una:
      a) si coincide con una temporada que ya tenías (T-2 ≈ 2nd Season…): esa temporada recibe el mal_id y la suelta se elimina;
      b) si su franquicia ya existe: pasa a ser una entrada más de esa Obra (con el nombre «Obra T-n» / «Obra Parte n») y la suelta se elimina;
      c) si no, se deja como está.
    `nodos`: {mal_id: nodo de la lista de MAL} para disponer de títulos en inglés y sinónimos (sin él, solo se usa el nombre guardado)."""
    obras = db.obtener_obras(tipo)
    sueltas = [o for o in obras if len(o["temporadas"]) == 1 and o["temporadas"][0].get("mal_id") and _sin_datos_privados(o["temporadas"][0])
               and (not desde or (o.get("creado_en") or "") >= desde)]
    ids_sueltas = {o["id"] for o in sueltas}
    informe = []

    def nodo_de(o):
        t = o["temporadas"][0]
        return nodos.get(int(t["mal_id"])) or {"id": t["mal_id"], "title": t.get("nombre") or o["nombre"]}

    # (a) contra las temporadas de las demás obras que aún no tienen mal_id
    otras = [it for it in db.elementos_para_mal(tipo) if it["obra_id"] not in ids_sueltas and not it.get("mal_id")]
    ocupadas, hechas = set(), set()
    pares = []
    for o in sueltas:
        nodo = nodo_de(o)
        am = [analizar(x) for x in _nombres_mal(nodo)]
        for it in otras:
            p = _puntuar(_analisis_item(it), am, _anio(it.get("anio")), _anio(nodo.get("start_date") or o["temporadas"][0].get("anio_publicacion")), _tipo_ancho(tipo, nodo))
            if p:
                pares.append((p, o, it))
    pares.sort(key=lambda x: -x[0])
    for p, o, it in pares:
        if o["id"] in hechas or id(it) in ocupadas:
            continue
        hechas.add(o["id"])
        ocupadas.add(id(it))
        t = o["temporadas"][0]
        informe.append(f"Duplicada: «{o['nombre']}» = «{it['nombre']}» (se le asigna MAL {t['mal_id']} y se elimina la suelta)")
        if not simular:
            db.fijar_mal_id(it["clase"], it["id"], t["mal_id"])
            db.eliminar_temporada(t["id"])
            db.eliminar_obra(o["id"])
    # (b) las que quedan: a su Obra padre (primero las secuelas, para que la temporada 1 suelta no se trague a la 2 ni al revés)
    restantes = [o for o in sueltas if o["id"] not in hechas]
    restantes.sort(key=lambda o: tuple(-x for x in (lambda a: (a["n"], a["parte"] or 0))(analizar(_titulo_principal(nodo_de(o))))))
    indice = [x for x in _indice_obras(tipo) if x["id"] not in hechas]
    for o in restantes:
        resto = [x for x in indice if x["id"] != o["id"]]
        nodo = nodo_de(o)
        padre = buscar_obra_padre(resto, nodo)
        if not padre:
            continue
        t = o["temporadas"][0]
        nombre = nombre_temporada(padre["nombre"], nodo)
        informe.append(f"Agrupada: «{o['nombre']}» → «{nombre}» dentro de «{padre['nombre']}»")
        if not simular:
            db.mover_temporada(o["id"], t["id"], padre["id"])
            db.renombrar_temporada(t["id"], nombre)
            db.eliminar_obra(o["id"])
        indice = resto  # la suelta ya no existe como Obra
    return informe
