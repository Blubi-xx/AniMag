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


def _cuerpo_push(tipo: str, item: dict) -> dict:
    """Lo ÚNICO que AniMag envía a MAL: estado y progreso. Lista blanca: ningún dato privado puede colarse (nunca `score`)."""
    cuerpo = {"status": _PROGRESO_A_MAL[tipo].get(item.get("progreso"), _PROGRESO_A_MAL[tipo]["Pendiente"])}
    if item.get("clase") == "temporada":
        if tipo == "anime":
            cuerpo["num_watched_episodes"] = int(item.get("episodios_vistos") or 0)
        else:  # en manga «episodios_vistos» son los capítulos leídos; sin nada anotado no se pisa lo que haya en MAL
            if int(item.get("episodios_vistos") or 0) > 0:
                cuerpo["num_chapters_read"] = int(item["episodios_vistos"])
            if int(item.get("tomos_leidos") or 0) > 0:
                cuerpo["num_volumes_read"] = int(item["tomos_leidos"])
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
def decidir(tipo: str, item: dict, ls: dict):
    """Compara una entrada de AniMag con su list_status de MAL. → ('igual'|'push'|'pull', datos).
    Gana el lado actualizado más recientemente (actualizado_en de AniMag vs updated_at de MAL) y solo cambia estado y progreso."""
    mal_prog = _MAL_A_PROGRESO[tipo].get(ls.get("status"), "Pendiente")
    n_mal = int(ls.get("num_episodes_watched" if tipo == "anime" else "num_volumes_read") or 0)
    cap_mal = int(ls.get("num_chapters_read") or 0)
    cuerpo = _cuerpo_push(tipo, item)
    valores_mal = {"status": ls.get("status"), "num_watched_episodes": int(ls.get("num_episodes_watched") or 0),
                   "num_chapters_read": cap_mal, "num_volumes_read": int(ls.get("num_volumes_read") or 0)}
    push_dif = any(valores_mal.get(k) != v for k, v in cuerpo.items())

    pull = {"progreso": mal_prog}
    if item.get("clase") == "temporada":
        if tipo == "anime":
            pull["vistos"] = n_mal
        else:  # manga: tomos en `tomos_leidos`, capítulos en `episodios_vistos`; un 0 de MAL no borra lo anotado en AniMag
            if n_mal > 0 or int(item.get("tomos_leidos") or 0) == 0:
                pull["tomos_leidos"] = n_mal
            if cap_mal > 0 or int(item.get("episodios_vistos") or 0) == 0:
                pull["vistos"] = cap_mal
    pull_dif = (mal_prog != item.get("progreso")
                or (pull.get("vistos") is not None and pull["vistos"] != int(item.get("episodios_vistos") or 0))
                or (pull.get("tomos_leidos") is not None and pull["tomos_leidos"] != int(item.get("tomos_leidos") or 0)))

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


# ---------------------------------------------------------------- emparejar listas
def _indices(items: list):
    por_id, por_nombre = {}, {}
    for it in items:
        if it.get("mal_id"):
            por_id[int(it["mal_id"])] = it
        for n in {_clave(it.get("nombre")), _clave(it.get("obra_nombre")) if it["clase"] == "obra" else ""}:
            if n:
                por_nombre.setdefault(n, []).append(it)
    return por_id, por_nombre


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
    """MAL ⇄ AniMag para `tipos` (['anime'], ['manga'] o ambos). Devuelve {'actualizados_mal', 'actualizados_animag', 'nuevos', 'errores', 'detalle'}.
    Nunca se envía puntuación ni nada privado; al crear entradas desde MAL los campos privados quedan vacíos."""
    avance = avance or (lambda *_: None)
    res = {"actualizados_mal": 0, "actualizados_animag": 0, "nuevos": 0, "sin_cambios": 0, "errores": 0, "detalle": []}
    await token_valido(client)  # falla pronto si no hay sesión
    for tipo in tipos:
        avance(f"Leyendo tu lista de {tipo} en MAL…")
        entradas = await lista_mal(client, tipo, lambda n, t=tipo: avance(f"Leyendo tu lista de {t} en MAL… ({n})"))
        items = db.elementos_para_mal(tipo)
        por_id, por_nombre = _indices(items)
        vistos_local = set()
        for i, e in enumerate(entradas, 1):
            nodo, ls = e.get("node") or {}, e.get("list_status") or {}
            mid = nodo.get("id")
            if not mid:
                continue
            avance(f"Sincronizando {tipo}: {i}/{len(entradas)}")
            item = por_id.get(int(mid))
            if not item:  # sin vincular: coincidencia exacta de título entre los que aún no tienen mal_id
                for n in (_clave(x) for x in _nombres_mal(nodo)):
                    cand = [c for c in por_nombre.get(n, []) if not c.get("mal_id") and id(c) not in vistos_local]
                    if len(cand) == 1:
                        item = cand[0]
                        break
                if item and not simular:
                    db.fijar_mal_id(item["clase"], item["id"], mid)
                if item:
                    item["mal_id"] = mid
            try:
                if not item:
                    res["nuevos"] += 1
                    res["detalle"].append(f"Nuevo: {nodo.get('title')}")
                    if not simular:
                        await _crear_nuevo(client, tipo, nodo, ls, uploads, optimizar_portada)
                    continue
                vistos_local.add(id(item))
                ls = {**ls, "_total": _total_mal(tipo, nodo)}
                accion, datos = decidir(tipo, item, ls)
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
        db.guardar_ajuste("mal_ultima_sync", {"fecha": datetime.utcnow().isoformat(), **{k: res[k] for k in ("actualizados_mal", "actualizados_animag", "nuevos", "errores")}})
    return res


async def _crear_nuevo(client, tipo: str, nodo: dict, ls: dict, uploads: Path, optimizar):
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
    db.crear_desde_mal(tipo, nodo.get("title") or f"MAL {nodo.get('id')}", estado, nodo.get("id"),
                       datos, _iso_utc(f_mal) if f_mal else None)
