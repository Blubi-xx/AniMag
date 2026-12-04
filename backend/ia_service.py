import os
import json
import urllib.parse
import httpx
import pandas as pd
import asyncio
from dotenv import load_dotenv
from google import genai
from google.genai import types
import database as db

load_dotenv(db.BASE_DIR / "backend" / ".env")

API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
client = genai.Client(api_key=API_KEY) if API_KEY else None


import time

def _llamar_gemini(prompt: str):
    modelos = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    for modelo in modelos:
        try:
            resp = client.models.generate_content(
                model=modelo,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            return json.loads(resp.text)
        except Exception as e:
            print(f"[IA aviso con {modelo}]: {e}")
    return {
        "texto": "Los servidores de Gemini están un poco saturados ahora mismo. Inténtalo de nuevo en unos segundos.",
        "recomendaciones": [],
    }

def obtener_dataframe():
    obras = db.obtener_obras()
    filas = []
    for o in obras:
        if not o["temporadas"]:
            filas.append(
                {
                    "obra_id": o["id"],
                    "temporada_id": None,
                    "tipo_obra": o["tipo_obra"],
                    "obra_nombre": o["nombre"],
                    "nombre": o["nombre"],
                    "progreso": o.get("progreso_base", "Pendiente"),
                    "genero": "",
                    "estudio": "",
                    "creador": "",
                    "episodios": "",
                    "temporada_emision": "",
                    "dia_emision": "",
                    "sinopsis": "",
                    "portada": "",
                    "estrellas": 0.0,
                }
            )
        else:
            for t in o["temporadas"]:
                filas.append(
                    {
                        "obra_id": o["id"],
                        "temporada_id": t["id"],
                        "tipo_obra": o["tipo_obra"],
                        "obra_nombre": o["nombre"],
                        "nombre": t["nombre"] or o["nombre"],
                        "progreso": t.get("progreso", "Pendiente"),
                        "genero": t.get("genero", ""),
                        "estudio": t.get("estudio", ""),
                        "creador": t.get("creador", ""),
                        "episodios": t.get("episodios", ""),
                        "temporada_emision": t.get("temporada_emision", ""),
                        "dia_emision": t.get("dia_emision", ""),
                        "sinopsis": t.get("sinopsis", ""),
                        "portada": t.get("portada", ""),
                        "estrellas": float(t.get("estrellas", 0) or 0),
                        "atributos": t.get("atributos", {}),
                    }
                )
    return pd.DataFrame(filas)


def calcular_estadisticas():
    df = obtener_dataframe()
    estados = ["Completado", "Viendo", "Pendiente", "En pausa", "Dropeado"]

    res = {
        "anime": {e: 0 for e in estados},
        "manga": {e: 0 for e in estados},
        "total_anime": 0,
        "total_manga": 0,
        "nota_media_anime": 0.0,
        "nota_media_manga": 0.0,
    }

    if df.empty:
        return res

    for tipo in ["anime", "manga"]:
        sub = df[df["tipo_obra"] == tipo]
        res[f"total_{tipo}"] = int(len(sub))
        conteo = sub["progreso"].value_counts().to_dict()
        for e in estados:
            res[tipo][e] = int(conteo.get(e, 0))
        valorados = sub[sub["estrellas"] > 0]["estrellas"]
        if not valorados.empty:
            res[f"nota_media_{tipo}"] = round(float(valorados.mean()), 2)

    return res


async def buscar_info_jikan(titulo: str, formato: str = "anime"):
    tipo_api = "manga" if formato == "manga" else "anime"
    q = urllib.parse.quote(titulo)
    url = "https://" + "api.jikan.moe/v4/" + f"{tipo_api}?q={q}&limit=1"
    try:
        transport = httpx.AsyncHTTPTransport(local_address="0.0.0.0")
        async with httpx.AsyncClient(timeout=8.0, transport=transport, headers={"User-Agent": "AniMag/1.0"}) as http:
            r = await http.get(url)
            if r.status_code == 200:
                items = r.json().get("data", [])
                if items:
                    item = items[0]
                    portada = item.get("images", {}).get("jpg", {}).get("image_url", "")
                    generos = ", ".join(g["name"] for g in item.get("genres", []))
                    eps = item.get("episodes") or item.get("chapters") or ""
                    sinopsis = (item.get("synopsis") or "")[:300]
                    return {
                        "titulo": item.get("title_english") or item.get("title") or titulo,
                        "portada": portada,
                        "genero": generos,
                        "episodios": str(eps),
                        "sinopsis": sinopsis,
                    }
    except Exception as e:
        print(f"[Jikan aviso] {type(e).__name__} buscando «{titulo}»: {e}")
    return {"titulo": titulo, "portada": "", "genero": "", "episodios": "", "sinopsis": ""}


async def recomendar_ia(mensaje: str, modo: str = "pendientes", formato: str = "ambos"):
    if not client:
        return {
            "texto": "Falta configurar GEMINI_API_KEY en el archivo backend/.env.",
            "tarjetas": [],
        }

    df = obtener_dataframe()
    if formato in ("anime", "manga") and not df.empty:
        df_filtrado = df[df["tipo_obra"] == formato]
    else:
        df_filtrado = df

    favoritos = []
    if not df.empty:
        fav_df = df[df["estrellas"] >= 4.0]
        for _, row in fav_df.iterrows():
            favoritos.append(
                f"- {row['nombre']} ({row['tipo_obra']}, {row['estrellas']}★, géneros: {row['genero']}, atributos: {row.get('atributos', {})})"
            )

    if modo == "pendientes":
        pendientes = []
        if not df_filtrado.empty:
            pend_df = df_filtrado[df_filtrado["progreso"] == "Pendiente"]
            for _, row in pend_df.iterrows():
                pendientes.append(
                    {
                        "obra_id": row["obra_id"],
                        "temporada_id": row["temporada_id"],
                        "nombre": row["nombre"],
                        "tipo_obra": row["tipo_obra"],
                        "genero": row["genero"],
                        "episodios": row["episodios"],
                        "sinopsis": row["sinopsis"][:200],
                        "portada": row["portada"],
                    }
                )

        if not pendientes:
            return {
                "texto": "No tienes obras marcadas como «Pendiente» en este formato todavía.",
                "tarjetas": [],
            }

        prompt = f"""
Eres Animag IA, un asistente experto en anime y manga.
El usuario pide: "{mensaje}"

Sus obras favoritas mejor puntuadas son:
{chr(10).join(favoritos) if favoritos else "Aún no tiene obras puntuadas con 4+ estrellas."}

Lista de sus obras PENDIENTES disponibles (elige ÚNICAMENTE entre estas):
{json.dumps(pendientes, ensure_ascii=False)}

Responde en español de forma cercana y directa explicando por qué encajan con sus gustos.
Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura:
{{
  "texto": "Tu explicación amigable aquí",
  "recomendaciones": [
    {{"obra_id": "...", "temporada_id": "...", "nombre": "...", "motivo": "Frase corta"}}
  ]
}}
"""
        datos_ia = _llamar_gemini(prompt)

        mapa_pend = {p["nombre"].lower(): p for p in pendientes}
        tarjetas = []
        for rec in datos_ia.get("recomendaciones", []):
            orig = mapa_pend.get(rec.get("nombre", "").lower())
            if orig:
                tarjetas.append(
                    {
                        **orig,
                        "motivo": rec.get("motivo", ""),
                        "es_nuevo": False,
                    }
                )
        return {"texto": datos_ia.get("texto", ""), "tarjetas": tarjetas}

    else:
        ya_conocidos = df["nombre"].tolist() if not df.empty else []
        obras_padre = df["obra_nombre"].unique().tolist() if not df.empty else []
        excluir = list(set(ya_conocidos + obras_padre))

        prompt = f"""
Eres Animag IA, un asistente experto en anime y manga.
El usuario pide recomendaciones NUEVAS: "{mensaje}"
Formato deseado: {formato} (si es 'ambos', puedes recomendar anime o manga).

Gustos del usuario (obras con 4 o 5 estrellas):
{chr(10).join(favoritos) if favoritos else "Sin historial previo."}

PROHIBIDO recomendar cualquiera de estas obras porque ya las conoce o las tiene en su lista:
{json.dumps(excluir, ensure_ascii=False)}

Recomienda entre 2 y 4 obras reales que encajen con su petición y gustos.
Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura:
{{
  "texto": "Tu explicación amigable aquí",
  "recomendaciones": [
    {{"titulo_oficial": "Nombre estándar", "tipo_obra": "anime o manga", "motivo": "Por qué le gustará"}}
  ]
}}
"""
        datos_ia = _llamar_gemini(prompt)

        recs = datos_ia.get("recomendaciones", [])
        tarjetas = []
        for rec in recs:
            tipo_rec = rec.get("tipo_obra", "anime").lower()
            tarjetas.append(
                {
                    "nombre": rec.get("titulo_oficial", ""),
                    "tipo_obra": tipo_rec,
                    "genero": "",
                    "episodios": "",
                    "sinopsis": "",
                    "portada": "",
                    "motivo": rec.get("motivo", ""),
                    "es_nuevo": True,
                }
            )
        return {"texto": datos_ia.get("texto", ""), "tarjetas": tarjetas}