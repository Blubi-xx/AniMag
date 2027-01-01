import asyncio
import calendar
import re
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
import feedparser
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import copias
import database as db
import emision_service
import ia_service
import mal_service
import musica_service

BASE_DIR = db.BASE_DIR
UPLOADS_DIR = BASE_DIR / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="AniMag API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# JSON, JS y CSS viajan comprimidos (la lista completa de obras pasa de cientos de KB a unas decenas)
class GZipSelectivo:
    """GZip solo para texto (API, JS, CSS, HTML): las imágenes ya vienen comprimidas y no ganan nada."""

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=800)

    async def __call__(self, scope, receive, send):
        ruta = scope.get("path", "") if scope["type"] == "http" else ""
        if (ruta.startswith("/api/") and not ruta.startswith("/api/exportar")) or ruta == "/" or ruta.endswith((".js", ".css", ".html", ".json")):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(GZipSelectivo)


@app.middleware("http")
async def cabeceras_cache(request: Request, call_next):
    resp = await call_next(request)
    ruta = request.url.path
    if request.method == "GET" and resp.status_code == 200 and "cache-control" not in resp.headers:
        if ruta.startswith("/uploads/"):      # portadas con nombre único: el navegador no las vuelve a pedir
            resp.headers["Cache-Control"] = "public, max-age=2592000, immutable"
        elif ruta.startswith("/Images/"):
            resp.headers["Cache-Control"] = "public, max-age=86400"
        elif ruta.endswith((".js", ".css", ".html")) or ruta == "/":
            resp.headers["Cache-Control"] = "no-cache"  # se revalida con ETag: 304 sin cuerpo si no cambió
    return resp


@app.on_event("startup")
async def startup_event():
    db.init_db()
    asyncio.create_task(_emisiones_al_arrancar())


async def _emisiones_al_arrancar():
    """Pocos segundos tras arrancar: comprueba si algún anime «En emisión» ya terminó (como mucho cada 12 h)."""
    await asyncio.sleep(20)
    try:
        async with musica_service.cliente_http(10.0, 8.0) as client:
            await emision_service.comprobar_emisiones(client)
    except Exception as e:  # noqa: BLE001
        print(f"[Emisión aviso] {type(e).__name__}: {e}")


class ObraIn(BaseModel):
    id: Optional[str] = None
    tipo_obra: str = "anime"
    nombre: str
    progreso_base: str = "Pendiente"


class TemporadaIn(BaseModel):
    id: Optional[str] = None
    nombre: Optional[str] = None
    creador: Optional[str] = None
    estudio: Optional[str] = None
    editorial_espana: Optional[str] = None
    genero: Optional[str] = None
    tipo: Optional[str] = None
    temporada: Optional[str] = None
    episodios: Optional[str] = None
    episodios_vistos: Optional[int] = None
    duracion: Optional[str] = None
    tomos: Optional[str] = None
    tomos_leidos: Optional[int] = None
    estado_emision: Optional[str] = None
    temporada_emision: Optional[str] = None
    dia_emision: Optional[str] = None
    fecha_inicio_emision: Optional[str] = None
    anio_publicacion: Optional[str] = None
    sinopsis: Optional[str] = None
    progreso: Optional[str] = None
    plataformas: Optional[list[str]] = None
    atributos: Optional[dict] = None
    personajes: Optional[list[str]] = None
    openings: Optional[list[str]] = None
    endings: Optional[list[str]] = None
    momentos: Optional[str] = None
    portada: Optional[str] = None
    estrellas: Optional[float] = None
    temas_extra: Optional[dict] = None
    mal_id: Optional[int] = None
    reviendo: Optional[bool] = None
    veces_revisto: Optional[int] = None


class OrdenIn(BaseModel):
    tipo_obra: str
    ids: list[str]


class MoverIn(BaseModel):
    origen_id: str
    destino_id: str


class FavoritoMusicaIn(BaseModel):
    temporada_id: str
    tipo: str
    titulo: str
    favorito: bool = True


class ConsultaIAIn(BaseModel):
    mensaje: str
    buscar_en: str = "pendientes"
    formato: str = "ambos"


@app.get("/api/obras")
def api_obtener_obras(tipo_obra: Optional[str] = None):
    return db.obtener_obras(tipo_obra)


@app.get("/api/obras/{obra_id}")
def api_obtener_obra(obra_id: str):
    obra = db.obtener_obra(obra_id)
    if not obra:
        raise HTTPException(status_code=404, detail="Obra no encontrada")
    return obra


@app.post("/api/obras")
def api_guardar_obra(obra: ObraIn):
    try:
        return db.guardar_obra(obra.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/obras/orden")
def api_ordenar_obras(body: OrdenIn):
    """Guarda el orden personalizado del índice (el que se arrastra en el modo Editar)."""
    if body.tipo_obra not in ("anime", "manga"):
        raise HTTPException(status_code=400, detail="Tipo de obra no válido.")
    return {"ok": True, "total": db.reordenar_obras(body.tipo_obra, body.ids)}


@app.delete("/api/obras/{obra_id}")
def api_eliminar_obra(obra_id: str):
    db.eliminar_obra(obra_id)
    return {"ok": True}


@app.post("/api/obras/{obra_id}/temporadas")
def api_guardar_temporada(obra_id: str, temp: TemporadaIn, tareas: BackgroundTasks):
    try:
        datos = {k: v for k, v in temp.model_dump().items() if v is not None}
        nueva = not datos.get("id")
        guardada = db.guardar_temporada(obra_id, datos)
        if nueva and not guardada.get("mal_id"):  # entrada nueva: se busca su mal_id sin hacer esperar al usuario
            tareas.add_task(mal_service.vincular_temporada_nueva, guardada["id"])
        return guardada
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/temporadas/{temporada_id}")
def api_eliminar_temporada(temporada_id: str):
    db.eliminar_temporada(temporada_id)
    return {"ok": True}


@app.put("/api/temporadas/{temporada_id}/obra")
def api_mover_temporada(temporada_id: str, body: MoverIn):
    try:
        db.mover_temporada(body.origen_id, temporada_id, body.destino_id)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


PORTADA_MAX_LADO = 720  # las portadas se ven como mucho a ~300 px: no hace falta guardar una imagen de 2000 px


def _optimizar_portada(datos: bytes, ext: str):
    """Reduce la portada a 720 px de lado mayor y la guarda en WebP (suele pesar 3-5 veces menos). Sin Pillow o si falla,
    se guarda tal cual. Los GIF no se tocan."""
    if ext == ".gif":
        return datos, ext
    try:
        from io import BytesIO
        from PIL import Image
        img = Image.open(BytesIO(datos))
        if getattr(img, "n_frames", 1) > 1:  # WebP/PNG animados
            return datos, ext
        img.thumbnail((PORTADA_MAX_LADO, PORTADA_MAX_LADO))
        salida = BytesIO()
        img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB").save(salida, "WEBP", quality=82, method=4)
        optimizada = salida.getvalue()
        if len(optimizada) < len(datos):
            return optimizada, ".webp"
    except Exception as e:  # noqa: BLE001
        print(f"[Portadas aviso] sin optimizar: {type(e).__name__}: {e}")
    return datos, ext


@app.post("/api/portadas")
async def api_subir_portada(archivo: UploadFile = File(...)):
    ext = Path(archivo.filename or "portada.jpg").suffix.lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="Formato de imagen no válido.")
    datos, ext = await asyncio.to_thread(_optimizar_portada, await archivo.read(), ext)
    nombre_archivo = f"{uuid.uuid4().hex[:12]}{ext}"
    destino = UPLOADS_DIR / nombre_archivo
    destino.write_bytes(datos)
    return {"url": f"/uploads/{nombre_archivo}"}


LIMITE_COPIA = 200 * 1024 * 1024  # una copia con todas las portadas en base64 pesa decenas de MB: se admiten hasta 200 MB


def _respuesta_copia(adjunto: bool):
    cabeceras = {"Cache-Control": "no-store"}
    if adjunto:  # el navegador la guarda en disco directamente, sin pasarla por la memoria de la página
        cabeceras["Content-Disposition"] = f'attachment; filename="animag_copia_{datetime.now():%Y%m%d}.json"'
    return StreamingResponse(copias.exportar_trozos(UPLOADS_DIR), media_type="application/json", headers=cabeceras)


@app.get("/api/exportar")
def api_exportar():
    """La copia completa (JSON) generada por trozos, una obra cada vez."""
    return _respuesta_copia(False)


@app.get("/api/exportar/descarga")
def api_exportar_descarga():
    return _respuesta_copia(True)


@app.post("/api/importar/archivo")
async def api_importar_archivo(archivo: UploadFile = File(...)):
    """Importa una copia subida como archivo (multipart): se lee del disco por trozos y se escribe en una sola transacción,
    así cabe una copia de 70-200 MB sin cargarla entera en memoria."""
    if (getattr(archivo, "size", None) or 0) > LIMITE_COPIA:
        raise HTTPException(status_code=413, detail=f"La copia pesa más de {LIMITE_COPIA // (1024 * 1024)} MB.")
    try:
        total = await asyncio.to_thread(copias.importar_archivo, archivo.file, UPLOADS_DIR)
        return {"ok": True, "obras": total}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        print(f"[Importar aviso] {type(e).__name__}: {e}")
        raise HTTPException(status_code=500, detail=f"No se pudo importar: {type(e).__name__}: {e}")


@app.post("/api/importar")
def api_importar(payload: dict):
    """Importación con el JSON en el cuerpo de la petición (formato antiguo; para copias grandes usa /api/importar/archivo)."""
    try:
        if isinstance(payload.get("obras"), list):
            for obra in payload["obras"]:
                copias.restaurar_portadas_obra(obra, UPLOADS_DIR)
        db.importar_json(payload)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


FEEDS_NOTICIAS = [
    ("Ramen Para Dos", "https://ramenparados.com" + "/feed/"),
    ("Ramen Para Dos", "https://ramenparados.com" + "/feed/?paged=2"),
]
NOTICIAS_TOTAL = 20
_cache_noticias = {"hasta": 0.0, "datos": []}
_RE_OG = re.compile(
    r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
    re.I,
)


async def _leer_feed(client: httpx.AsyncClient, fuente: str, url: str):
    try:
        r = await client.get(url)
        r.raise_for_status()
        parsed = feedparser.parse(r.content)  # el feed se descarga con httpx, sin bloquear
    except Exception as e:
        print(f"[Noticias aviso] {fuente}: {type(e).__name__}: {e}")
        return []
    items = []
    for entry in parsed.entries:
        fecha = entry.get("published_parsed") or entry.get("updated_parsed")
        resumen_html = entry.get("summary", "") or entry.get("description", "")
        resumen = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", resumen_html)).strip()
        items.append(
            {
                "orden": calendar.timegm(fecha) if fecha else 0,
                "etiqueta": fuente,
                "titulo": entry.get("title", "Sin titular"),
                "resumen": resumen[:140] + ("…" if len(resumen) > 140 else ""),
                "url": entry.get("link", ""),
                "imagen": "",
            }
        )
    return items


async def _og_image(client: httpx.AsyncClient, url: str) -> str:
    if not url:
        return ""
    try:
        m = _RE_OG.search((await client.get(url)).text)
        return (m.group(1) or m.group(2)) if m else ""
    except Exception:
        return ""


@app.get("/api/noticias")
async def api_noticias():
    if time.time() < _cache_noticias["hasta"]:
        return _cache_noticias["datos"]
    async with httpx.AsyncClient(
        timeout=6.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 AniMag/1.0"}
    ) as client:
        por_feed = await asyncio.gather(*(_leer_feed(client, f, u) for f, u in FEEDS_NOTICIAS))
        todas = [n for lista in por_feed for n in lista]
        todas.sort(key=lambda n: n["orden"], reverse=True)  # la más reciente primero
        ultimas = todas[:NOTICIAS_TOTAL]
        imagenes = await asyncio.gather(*(_og_image(client, n["url"]) for n in ultimas))
    for i, (n, img) in enumerate(zip(ultimas, imagenes), start=1):
        n["id"], n["imagen"] = i, img
        del n["orden"]
    if ultimas:  # si todo falla no se guarda el vacío
        _cache_noticias.update(hasta=time.time() + 600, datos=ultimas)
    return ultimas or _cache_noticias["datos"]


async def _apagar_tras_pausa():
    await asyncio.sleep(1.5)  # deja que el navegador reciba la respuesta
    subprocess.Popen(["sudo", "-n", "shutdown", "-h", "now"])  # -n: nunca pide contraseña


@app.post("/api/apagar")
async def api_apagar(request: Request):
    # CORS está abierto, así que otra web podría lanzar este POST desde tu navegador:
    # solo se acepta si la petición viene de esta misma página (o sin cabecera Origin, como curl)
    origen = request.headers.get("origin")
    if origen and origen.split("://", 1)[-1] != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="Origen no permitido.")
    asyncio.create_task(_apagar_tras_pausa())
    return {"ok": True}



# ---- MyAnimeList (estado y progreso; lo privado de AniMag nunca sale) y emisiones ----
def _mismo_origen(request: Request):
    origen = request.headers.get("origin")
    if origen and origen.split("://", 1)[-1] != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="Origen no permitido.")


def _redirect_mal(request: Request) -> str:
    return f"{request.url.scheme}://{request.headers.get('host') or request.url.netloc}/api/mal/auth/callback"


_sync_mal = {"estado": "inactivo", "mensaje": "", "resultado": None, "error": "", "inicio": 0.0}
_completando = {"activa": False, "total": 0, "hechas": 0, "temas": 0}  # relleno en segundo plano de las entradas nuevas
_tareas_fondo = set()  # referencias para que el recolector no cancele las tareas en marcha


@app.get("/api/mal/estado")
def api_mal_estado(request: Request):
    return mal_service.estado_conexion(_redirect_mal(request))


@app.get("/api/mal/auth/url")
def api_mal_auth_url(request: Request):
    try:
        return {"url": mal_service.url_autorizacion(_redirect_mal(request))}
    except mal_service.MalError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/mal/auth/callback")
async def api_mal_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse("/biblioteca.html?mal=error", status_code=302)
    try:
        async with musica_service.cliente_http(15.0, 10.0) as client:
            await mal_service.intercambiar_codigo(client, code, state)
    except mal_service.MalError as e:
        print(f"[MAL] {e}")
        return RedirectResponse("/biblioteca.html?mal=error", status_code=302)
    return RedirectResponse("/biblioteca.html?mal=conectado", status_code=302)


class CodigoMalIn(BaseModel):
    code: str
    state: Optional[str] = None


@app.post("/api/mal/auth/codigo")
async def api_mal_codigo(body: CodigoMalIn, request: Request):
    """Alternativa al callback: pegar el `code` que MAL puso en la URL de redirección."""
    _mismo_origen(request)
    try:
        async with musica_service.cliente_http(15.0, 10.0) as client:
            usuario = await mal_service.intercambiar_codigo(client, body.code, body.state)
    except mal_service.MalError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "usuario": usuario}


@app.post("/api/mal/desconectar")
def api_mal_desconectar(request: Request):
    _mismo_origen(request)
    mal_service.desconectar()
    return {"ok": True}


class SyncMalIn(BaseModel):
    tipo: str = "ambos"  # anime | manga | ambos


async def _tarea_sync_mal(tipos: list):
    try:
        async with musica_service.cliente_http(20.0, 10.0) as client:
            _sync_mal["mensaje"] = "Comprobando animes que ya han terminado…"
            try:
                cambios = await emision_service.comprobar_emisiones(client, forzar=True)
            except Exception as e:  # noqa: BLE001  (no debe impedir la sincronización)
                print(f"[Emisión aviso] {type(e).__name__}: {e}")
                cambios = []

            def avance(msg):
                _sync_mal["mensaje"] = msg

            res = await mal_service.sincronizar(client, tipos, UPLOADS_DIR, _optimizar_portada, avance)
        res["finalizados"] = [c["nombre"] for c in cambios]
        nuevas = res.pop("nuevas_entradas", [])
        res["completando"] = len(nuevas)
        if nuevas:  # portada, sinopsis en español, creador y OPs/EDs de lo recién importado, sin hacer esperar a la sincronización
            tarea = asyncio.create_task(mal_service.completar_nuevas(nuevas, UPLOADS_DIR, _optimizar_portada, _completando))
            _tareas_fondo.add(tarea)
            tarea.add_done_callback(_tareas_fondo.discard)
        _sync_mal.update(estado="terminado", mensaje="Listo", resultado=res)
    except mal_service.MalError as e:
        _sync_mal.update(estado="error", error=str(e), mensaje="")
    except Exception as e:  # noqa: BLE001
        print(f"[MAL] sincronización: {type(e).__name__}: {e}")
        _sync_mal.update(estado="error", error=str(e) or type(e).__name__, mensaje="")


@app.post("/api/sync/mal")
async def api_sync_mal(body: SyncMalIn, request: Request):
    _mismo_origen(request)
    tipo = body.tipo.lower()
    if tipo not in ("anime", "manga", "ambos"):
        raise HTTPException(status_code=400, detail="Tipo no válido.")
    if _sync_mal["estado"] == "ejecutando":
        return {"ok": True, "ya_en_curso": True}
    if not db.obtener_ajuste("mal_auth"):
        raise HTTPException(status_code=401, detail="Conecta primero tu cuenta de MyAnimeList.")
    _sync_mal.update(estado="ejecutando", mensaje="Empezando…", resultado=None, error="", inicio=time.time())
    asyncio.create_task(_tarea_sync_mal(["anime", "manga"] if tipo == "ambos" else [tipo]))
    return {"ok": True}


@app.get("/api/sync/mal/estado")
def api_sync_mal_estado():
    return {**{k: _sync_mal[k] for k in ("estado", "mensaje", "resultado", "error")}, "completando": _completando}


@app.post("/api/emision/comprobar")
async def api_emision_comprobar(request: Request):
    """La biblioteca lo llama al abrirse: revisa (con caché de 12 h) y devuelve los animes que acaban de finalizar."""
    _mismo_origen(request)
    try:
        async with musica_service.cliente_http(10.0, 8.0) as client:
            await emision_service.comprobar_emisiones(client)
    except Exception as e:  # noqa: BLE001
        print(f"[Emisión aviso] {type(e).__name__}: {e}")
    return {"cambios": emision_service.tomar_avisos()}


@app.get("/api/musica/buscar")
async def api_buscar_musica(anime: str, tema: str = "", tipo: str = "OP", n: Optional[int] = None, url: Optional[str] = None, solo: Optional[str] = None):
    """Vídeo limpio de AnimeThemes; si no está, un youtube_id para incrustarlo."""
    tipo = tipo.upper()
    if tipo not in ("OP", "ED"):
        raise HTTPException(status_code=400, detail="El tipo debe ser OP o ED.")
    if not anime.strip():
        raise HTTPException(status_code=400, detail="Falta el nombre del anime.")
    res = await musica_service.buscar(anime.strip(), tema.strip(), tipo, n, (url or '').strip() or None, solo if solo == 'animethemes' else None)
    if not res.get("fuente"):
        raise HTTPException(status_code=404, detail="No se encontró ese tema en AnimeThemes ni en YouTube.")
    return res


@app.get("/api/musica/stream")
async def api_stream_musica(id: str):
    """URL directa (yt-dlp) de un vídeo de YouTube para reproducirlo en el <video> nativo y evitar el bloqueo de incrustación."""
    try:
        datos = await musica_service.stream_youtube(id.strip())
    except musica_service.YtDlpNoDisponible as e:
        raise HTTPException(status_code=501, detail=str(e))
    if not datos:
        raise HTTPException(status_code=404, detail="No se pudo extraer el vídeo con yt-dlp.")
    return datos


@app.get("/api/musica/sugerencias")
async def api_sugerencias_musica(anime: str = "", q: str = "", tipo: str = "OP"):
    """Sin q: openings y endings oficiales del anime (AnimeThemes). Con q: vídeos de YouTube que encajan con lo escrito."""
    if q.strip():
        tipo = tipo.upper() if tipo.upper() in ("OP", "ED") else "OP"
        return {"videos": await musica_service.sugerencias_youtube(anime.strip(), q.strip(), tipo)}
    if not anime.strip():
        raise HTTPException(status_code=400, detail="Falta el nombre del anime.")
    return await musica_service.sugerencias(anime.strip())


@app.get("/api/musica/validar")
async def api_validar_musica(anime: str, tema: str, tipo: str = "OP"):
    """Comprueba que el tema pertenece a ese anime. estado: ok | otro_anime | desconocido."""
    tipo = tipo.upper()
    if tipo not in ("OP", "ED") or not anime.strip() or not tema.strip():
        raise HTTPException(status_code=400, detail="Datos de tema no válidos.")
    return await musica_service.validar(anime.strip(), tema.strip(), tipo)


@app.get("/api/musica/favoritos")
def api_favoritos_musica():
    return db.obtener_favoritos_musica()


@app.post("/api/musica/favoritos")
def api_marcar_favorito_musica(body: FavoritoMusicaIn):
    try:
        db.marcar_favorito_musica(body.temporada_id, body.tipo, body.titulo, body.favorito)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/estadisticas")
def api_estadisticas():
    obras = db.obtener_obras()
    progresos = ["Viendo", "Pendiente", "Completado", "En pausa", "Dropeado"]
    res = {
        "anime": {p: 0 for p in progresos},
        "manga": {p: 0 for p in progresos},
        "sin_formulario": 0,
        "obras": {"anime": 0, "manga": 0},
        "veces_revisto": {"anime": 0, "manga": 0},  # suma de los contadores de Rewatch (anime) / Reread (manga)
    }
    for o in obras:
        tipo = o["tipo_obra"]
        res["obras"][tipo] += 1
        if not o["temporadas"]:
            res["sin_formulario"] += 1
            res[tipo][o["progreso_base"]] += 1
        else:
            for t in o["temporadas"]:
                res[tipo][t["progreso"]] += 1
                res["veces_revisto"][tipo] += int(t.get("veces_revisto") or 0)
    return res


@app.post("/api/ia")
async def api_consultar_ia(consulta: ConsultaIAIn):
    resp = await ia_service.recomendar_ia(
        consulta.mensaje, consulta.buscar_en, consulta.formato
    )
    tarjetas_formateadas = []
    for t in resp.get("tarjetas", []):
        tarjetas_formateadas.append(
            {
                "titulo": t.get("nombre", ""),
                "tipo_obra": t.get("tipo_obra", "anime"),
                "detalle": " · ".join(filter(None, [t.get("genero"), t.get("motivo")])),
                "motivo": t.get("motivo", ""),
                "portada": t.get("portada", ""),
                "obra_id": t.get("obra_id"),
                "genero": t.get("genero", ""),
                "episodios": t.get("episodios", ""),
                "sinopsis": t.get("sinopsis", ""),
                "es_nuevo": t.get("es_nuevo", False),
            }
        )
    return {"texto": resp.get("texto", ""), "tarjetas": tarjetas_formateadas}


app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")
app.mount("/", StaticFiles(directory=str(BASE_DIR), html=True), name="frontend")