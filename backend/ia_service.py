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


import re
import time
import unicodedata
from collections import Counter

MODELOS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

# Respuesta estructurada: Gemini devuelve JSON que cumple este esquema (menos errores de parseo)
_ITEM_NUEVA = {
    "type": "OBJECT",
    "properties": {
        "titulo_oficial": {"type": "STRING"},
        "titulo_alternativo": {"type": "STRING"},
        "tipo_obra": {"type": "STRING", "enum": ["anime", "manga"]},
        "generos": {"type": "STRING"},
        "motivo": {"type": "STRING"},
    },
    "required": ["titulo_oficial", "tipo_obra", "motivo"],
}
_ITEM_PENDIENTE = {
    "type": "OBJECT",
    "properties": {"obra_id": {"type": "STRING"}, "temporada_id": {"type": "STRING"},
                   "nombre": {"type": "STRING"}, "motivo": {"type": "STRING"}},
    "required": ["nombre", "motivo"],
}


def _esquema(item):
    return {"type": "OBJECT", "properties": {"texto": {"type": "STRING"},
                                             "recomendaciones": {"type": "ARRAY", "items": item}},
            "required": ["texto", "recomendaciones"]}


def _parsear_json(texto: str):
    """JSON tolerante: quita vallas ```json y, si hay texto alrededor, se queda con el primer objeto {...}."""
    t = (texto or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    try:
        return json.loads(t)
    except ValueError:
        i, j = t.find("{"), t.rfind("}")
        if i != -1 and j > i:
            return json.loads(t[i:j + 1])
        raise


def _llamar_gemini(prompt: str, esquema=None):
    """Prueba cada modelo con respuesta estructurada y, si el esquema no se acepta, sin él."""
    for modelo in MODELOS:
        for con_esquema in ([True, False] if esquema else [False]):
            try:
                cfg = dict(response_mime_type="application/json", temperature=0.6)
                if con_esquema:
                    cfg["response_schema"] = esquema
                resp = client.models.generate_content(model=modelo, contents=prompt, config=types.GenerateContentConfig(**cfg))
                datos = _parsear_json(resp.text)
                if isinstance(datos, dict):
                    return datos
            except Exception as e:
                print(f"[IA aviso con {modelo}{'' if con_esquema else ' sin esquema'}]: {e}")
    return {
        "texto": "Los servidores de Gemini están un poco saturados ahora mismo. Inténtalo de nuevo en unos segundos.",
        "recomendaciones": [],
    }


# ---------------------------------------------------------------- títulos
def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


_RE_TEMPORADA = re.compile(
    r"\b(?:season|temporada|part|parte|cour)\s*\d+\b|\b\d+(?:st|nd|rd|th)\s+season\b|\bt[-\s]?\d+\b|\b(?:ii|iii|iv|v|vi)$|\(\d{4}\)|\([^)]*\)", re.I)


def _base(s) -> str:
    """Título sin temporada, parte ni paréntesis: «Jujutsu Kaisen 2nd Season» y «Jujutsu Kaisen» comparten base."""
    return _norm(_RE_TEMPORADA.sub(" ", str(s or "")))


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
                    "actualizado_en": "",
                    "completado_en": "",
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
                        "actualizado_en": t.get("actualizado_en", "") or "",
                        "completado_en": t.get("completado_en", "") or "",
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


# ---------------------------------------------------------------- perfil del usuario
def _perfil(df) -> dict:
    """Resumen de gustos para el prompt: géneros favoritos, mejor puntuadas, recientes y lo que no le gustó."""
    vacio = {"generos": [], "mejores": [], "recientes": [], "evitar": [], "total": 0}
    if df.empty:
        return vacio
    pesos = Counter()
    for _, r in df.iterrows():
        estrellas = float(r["estrellas"] or 0)
        peso = max(estrellas - 2.5, 0.0) + (0.5 if r["progreso"] == "Completado" else 0.0)
        if estrellas and estrellas <= 2:
            peso = -0.5
        for g in str(r["genero"] or "").split(","):
            g = g.strip()
            if g and peso:
                pesos[g] += peso
    generos = [g for g, p in pesos.most_common(8) if p > 0][:6]

    def ficha(r):
        extra = r.get("atributos") or {}
        marcados = [k for k, v in extra.items() if v] if isinstance(extra, dict) else []
        return (f"- {r['nombre']} ({r['tipo_obra']}, {r['estrellas']:g}★, géneros: {r['genero'] or '—'}"
                + (f", lo describió como: {', '.join(marcados)}" if marcados else "") + ")")

    mejores = df[df["estrellas"] >= 4.0].sort_values("estrellas", ascending=False).head(15)
    fecha = df["completado_en"].where(df["completado_en"] != "", df["actualizado_en"])
    recientes = df.assign(_f=fecha)[df["progreso"].isin(["Completado", "Viendo"])].sort_values("_f", ascending=False).head(8)
    evitar = df[((df["estrellas"] > 0) & (df["estrellas"] <= 2)) | (df["progreso"] == "Dropeado")].head(8)
    return {
        "generos": generos,
        "mejores": [ficha(r) for _, r in mejores.iterrows()],
        "recientes": [f"- {r['nombre']} ({r['progreso']}, géneros: {r['genero'] or '—'})" for _, r in recientes.iterrows()],
        "evitar": [f"- {r['nombre']} ({r['progreso']}{', ' + format(r['estrellas'], 'g') + '★' if r['estrellas'] else ''})" for _, r in evitar.iterrows()],
        "total": int(len(df)),
    }


def _texto_perfil(p: dict) -> str:
    nl = chr(10)
    return nl.join([
        "PERFIL DEL USUARIO",
        f"Géneros que más disfruta: {', '.join(p['generos']) if p['generos'] else 'aún sin datos suficientes'}",
        "Mejor puntuadas (4★ o más):", nl.join(p["mejores"]) if p["mejores"] else "  (ninguna todavía)",
        "Vistas o en curso recientemente:", nl.join(p["recientes"]) if p["recientes"] else "  (nada reciente)",
        "Cosas que NO le convencieron (evita títulos parecidos):", nl.join(p["evitar"]) if p["evitar"] else "  (nada destacable)",
    ])


REGLAS = """REGLAS DE RESPUESTA
- Responde en español, cercano y directo.
- Cada recomendación lleva un «motivo» PERSONALIZADO de una o dos frases: nombra al menos una obra o género concreto de su perfil
  que lo justifique («Te encajará porque disfrutaste X y esto comparte …»). Nada de frases genéricas.
- Devuelve EXCLUSIVAMENTE JSON válido con la estructura pedida, sin texto fuera del JSON ni comentarios."""


def _conocidos(df) -> set:
    """Títulos que el usuario ya tiene en CUALQUIER estado (completos y sin temporada) para no repetirlos."""
    claves = set()
    if df.empty:
        return claves
    for col in ("nombre", "obra_nombre"):
        for v in df[col].dropna().tolist():
            claves.add(_norm(v))
            claves.add(_base(v))
    claves.discard("")
    return claves


def _es_conocido(titulos, conocidos: set) -> bool:
    return any(t and (_norm(t) in conocidos or _base(t) in conocidos) for t in titulos)


async def _pedir(prompt: str, esquema):
    # la llamada a Gemini es bloqueante: en un hilo para no congelar el resto de la API
    return await asyncio.to_thread(_llamar_gemini, prompt, esquema)


async def recomendar_ia(mensaje: str, modo: str = "pendientes", formato: str = "ambos"):
    if not client:
        return {
            "texto": "Falta configurar GEMINI_API_KEY en el archivo backend/.env.",
            "tarjetas": [],
        }

    df = obtener_dataframe()
    df_filtrado = df[df["tipo_obra"] == formato] if (formato in ("anime", "manga") and not df.empty) else df
    perfil = _texto_perfil(_perfil(df))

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

        prompt = f"""Eres Animag IA, un asistente experto en anime y manga.
El usuario pide: "{mensaje}"

{perfil}

Lista de sus obras PENDIENTES disponibles (elige ÚNICAMENTE entre estas y copia «nombre», «obra_id» y «temporada_id» tal cual):
{json.dumps([{k: v for k, v in p.items() if k not in ("portada",)} for p in pendientes], ensure_ascii=False)}

Elige entre 2 y 5, ordenadas de mayor a menor encaje con lo que pide Y con sus gustos.
{REGLAS}
Estructura: {{"texto": "intro breve", "recomendaciones": [{{"obra_id": "...", "temporada_id": "...", "nombre": "...", "motivo": "..."}}]}}
"""
        datos_ia = await _pedir(prompt, _esquema(_ITEM_PENDIENTE))

        mapa_pend = {_norm(p["nombre"]): p for p in pendientes}
        tarjetas, vistos = [], set()
        for rec in datos_ia.get("recomendaciones", []):
            clave = _norm(rec.get("nombre", ""))
            orig = mapa_pend.get(clave)
            if orig and clave not in vistos:
                vistos.add(clave)
                tarjetas.append({**orig, "motivo": rec.get("motivo", ""), "es_nuevo": False})
        return {"texto": datos_ia.get("texto", ""), "tarjetas": tarjetas}

    # ---- recomendaciones NUEVAS
    conocidos = _conocidos(df)
    nombres_excluir = sorted({str(n) for n in (df["obra_nombre"].tolist() + df["nombre"].tolist())}) if not df.empty else []
    rechazados: list[str] = []
    tarjetas: list[dict] = []
    datos_ia: dict = {}
    for intento in range(2):  # si todo lo propuesto ya estaba en su lista, se reintenta una vez avisando a la IA
        extra = (f"\nTambién PROHIBIDO (ya propuestas y descartadas): {json.dumps(rechazados, ensure_ascii=False)}" if rechazados else "")
        prompt = f"""Eres Animag IA, un asistente experto en anime y manga.
El usuario pide recomendaciones NUEVAS: "{mensaje}"
Formato deseado: {formato} (si es 'ambos', puedes recomendar anime o manga).

{perfil}

PROHIBIDO recomendar cualquiera de estas obras (ya las tiene en su lista en algún estado, incluidas sus temporadas):
{json.dumps(nombres_excluir[:400], ensure_ascii=False)}{extra}

Recomienda entre 3 y 5 obras REALES y conocidas (que existan en AniList/MyAnimeList) que encajen con su petición y con sus gustos.
«titulo_oficial»: título tal como aparece en AniList (inglés si existe; si no, romaji). «titulo_alternativo»: el otro (romaji o inglés).
No recomiendes secuelas de algo que no ha visto: elige la primera entrada de la franquicia. «generos»: 2-3 géneros en español separados por comas.
{REGLAS}
Estructura: {{"texto": "intro breve", "recomendaciones": [{{"titulo_oficial": "...", "titulo_alternativo": "...", "tipo_obra": "anime|manga", "generos": "...", "motivo": "..."}}]}}
"""
        datos_ia = await _pedir(prompt, _esquema(_ITEM_NUEVA))
        for rec in datos_ia.get("recomendaciones", []):
            titulo = (rec.get("titulo_oficial") or "").strip()
            alterno = (rec.get("titulo_alternativo") or "").strip()
            tipo_rec = "manga" if str(rec.get("tipo_obra", "anime")).lower().startswith("manga") else "anime"
            if not titulo or (formato in ("anime", "manga") and tipo_rec != formato):
                continue
            if _es_conocido([titulo, alterno], conocidos) or any(_norm(titulo) == _norm(t["nombre"]) for t in tarjetas):
                rechazados.append(titulo)
                continue
            conocidos.add(_norm(titulo))
            tarjetas.append(
                {
                    "nombre": titulo,
                    "tipo_obra": tipo_rec,
                    "genero": (rec.get("generos") or "").strip(),
                    "episodios": "",
                    "sinopsis": "",
                    "portada": "",
                    "motivo": (rec.get("motivo") or "").strip(),
                    "es_nuevo": True,
                }
            )
        if tarjetas:
            break
    if not tarjetas and datos_ia.get("recomendaciones"):
        return {"texto": "Todo lo que se me ocurrió ya está en tu lista. Prueba a concretar más el género o el ánimo.", "tarjetas": []}
    return {"texto": datos_ia.get("texto", ""), "tarjetas": tarjetas}
