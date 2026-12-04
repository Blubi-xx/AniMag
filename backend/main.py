import re
import uuid
from pathlib import Path
from typing import Optional

import httpx
import feedparser
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import database as db
import ia_service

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


@app.on_event("startup")
def startup_event():
    db.init_db()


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
    genero: Optional[str] = None
    tipo: Optional[str] = None
    temporada: Optional[str] = None
    episodios: Optional[str] = None
    episodios_vistos: Optional[int] = None
    duracion: Optional[str] = None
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


class MoverIn(BaseModel):
    origen_id: str
    destino_id: str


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


@app.delete("/api/obras/{obra_id}")
def api_eliminar_obra(obra_id: str):
    db.eliminar_obra(obra_id)
    return {"ok": True}


@app.post("/api/obras/{obra_id}/temporadas")
def api_guardar_temporada(obra_id: str, temp: TemporadaIn):
    try:
        datos = {k: v for k, v in temp.model_dump().items() if v is not None}
        return db.guardar_temporada(obra_id, datos)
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


@app.post("/api/portadas")
async def api_subir_portada(archivo: UploadFile = File(...)):
    ext = Path(archivo.filename or "portada.jpg").suffix.lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="Formato de imagen no válido.")
    nombre_archivo = f"{uuid.uuid4().hex[:12]}{ext}"
    destino = UPLOADS_DIR / nombre_archivo
    destino.write_bytes(await archivo.read())
    return {"url": f"/uploads/{nombre_archivo}"}


@app.get("/api/exportar")
def api_exportar():
    return {"version": 1, "obras": db.obtener_obras()}


@app.post("/api/importar")
def api_importar(payload: dict):
    try:
        db.importar_json(payload)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/noticias")
async def api_noticias():
    feeds = [("Ramen Para Dos", "https://ramenparados.com/feed/")]
    noticias = []
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
        for fuente, url in feeds:
            try:
                parsed = feedparser.parse(url)
                for idx, entry in enumerate(parsed.entries[:6], start=1):
                    link = entry.get("link", "")
                    resumen_html = entry.get("summary", "") or entry.get("description", "")
                    resumen_limpio = re.sub(r"<[^>]+>", "", resumen_html).strip()[:140]
                    img = ""
                    if link:
                        try:
                            page = await client.get(link)
                            m = re.search(
                                r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                                page.text,
                            )
                            if m:
                                img = m.group(1)
                        except Exception:
                            pass
                    noticias.append(
                        {
                            "id": idx,
                            "etiqueta": fuente,
                            "titulo": entry.get("title", "Sin titular"),
                            "resumen": resumen_limpio + ("…" if len(resumen_limpio) == 140 else ""),
                            "url": link,
                            "imagen": img,
                        }
                    )
            except Exception:
                pass
    return noticias


@app.get("/api/estadisticas")
def api_estadisticas():
    obras = db.obtener_obras()
    progresos = ["Viendo", "Pendiente", "Completado", "En pausa", "Dropeado"]
    res = {
        "anime": {p: 0 for p in progresos},
        "manga": {p: 0 for p in progresos},
        "sin_formulario": 0,
        "obras": {"anime": 0, "manga": 0},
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