import os
import sys
import uuid
import platform
import subprocess
from pathlib import Path
from typing import Optional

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


# --- MODELOS DE DATOS ---
class ObraIn(BaseModel):
    id: Optional[str] = None
    tipo_obra: str = "anime"
    nombre: str
    progreso_base: str = "Pendiente"


class TemporadaIn(BaseModel):
    id: Optional[str] = None
    nombre: str = ""
    creador: str = ""
    estudio: str = ""
    genero: str = ""
    tipo: str = ""
    temporada: str = ""
    episodios: str = ""
    duracion: str = ""
    estado_emision: str = ""
    temporada_emision: str = ""
    dia_emision: str = ""
    sinopsis: str = ""
    progreso: str = "Pendiente"
    plataformas: list[str] = []
    atributos: dict = {}
    personajes: list[str] = []
    openings: list[str] = []
    endings: list[str] = []
    momentos: str = ""
    portada: str = ""
    estrellas: float = 0


class ConsultaIAIn(BaseModel):
    mensaje: str
    modo: str = "pendientes"
    formato: str = "ambos"


# --- RUTAS DE BIBLIOTECA (OBRAS Y TEMPORADAS) ---
@app.get("/api/obras")
def api_obtener_obras(tipo: Optional[str] = None):
    return db.obtener_obras(tipo)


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
        return db.guardar_temporada(obra_id, temp.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/temporadas/{temporada_id}")
def api_eliminar_temporada(temporada_id: str):
    db.eliminar_temporada(temporada_id)
    return {"ok": True}


# --- SUBIDA DE PORTADAS ---
@app.post("/api/portadas")
async def api_subir_portada(archivo: UploadFile = File(...)):
    ext = Path(archivo.filename or "portada.jpg").suffix.lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="Formato de imagen no válido.")
    nombre_archivo = f"{uuid.uuid4().hex[:12]}{ext}"
    destino = UPLOADS_DIR / nombre_archivo
    contenido = await archivo.read()
    destino.write_bytes(contenido)
    return {"url": f"/uploads/{nombre_archivo}"}


# --- IMPORTAR Y EXPORTAR JSON ---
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


# --- NOTICIAS RSS (RAMEN PARA DOS) ---
@app.get("/api/noticias")
def api_noticias():
    feeds = [
        ("Ramen Para Dos", "https://ramenparados.com"),
    ]
    noticias = []
    for fuente, url in feeds:
        try:
            parsed = feedparser.parse(url)
            for entry in parsed.entries[:8]:
                img = ""
                if "media_content" in entry and entry.media_content:
                    img = entry.media_content[0].get("url", "")
                noticias.append(
                    {
                        "titulo": entry.get("title", "Sin titular"),
                        "fuente": fuente,
                        "fecha": entry.get("published", "")[:16],
                        "url": entry.get("link", "#"),
                        "imagen": img,
                    }
                )
        except Exception:
            pass
    return noticias


# --- ESTADÍSTICAS E IA ---
@app.get("/api/estadisticas")
def api_estadisticas():
    return ia_service.calcular_estadisticas()


@app.post("/api/ia")
async def api_consultar_ia(consulta: ConsultaIAIn):
    return await ia_service.recomendar_ia(
        consulta.mensaje, consulta.modo, consulta.formato
    )


# --- APAGAR SERVIDOR (PARA UBUNTU SERVER CON WAKE-ON-LAN) ---
@app.post("/api/apagar")
def api_apagar_servidor():
    if platform.system().lower() == "linux":
        subprocess.Popen(["sudo", "shutdown", "-h", "now"])
        return {"ok": True, "mensaje": "Apagando servidor Ubuntu..."}
    return {
        "ok": False,
        "mensaje": "Modo desarrollo en Windows: apagado desactivado por seguridad.",
    }


# --- SERVIR CARPETA UPLOADS Y EL FRONTEND ---
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")
app.mount("/", StaticFiles(directory=str(BASE_DIR), html=True), name="frontend")