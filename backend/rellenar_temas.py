#!/usr/bin/env python3
"""Relleno masivo de openings y endings desde AnisongDB.

Recorre animag.db, busca las temporadas de obras de tipo «anime» que tienen openings Y endings vacíos, pide sus temas
oficiales a la API abierta de AnisongDB (POST, a través de cloudscraper para pasar el reto de Cloudflare): título, artista
y el vídeo TV limpio .webm (HQ o, si no hay, MQ). Si el nombre pide una temporada («T-2», «Season 2», «II»…) primero se
consulta AniList para obtener el título oficial y nunca se acepta la Temporada 1. Si AnisongDB no responde o no tiene el anime,
se usa AnimeThemes: primero por el id de MyAnimeList resuelto en AniList/Jikan y, si no, por título limpio. Si Cloudflare bloquea AnimeThemes (503 con reto
de JavaScript) se usan AnisongDB y Jikan /anime/{mal_id}/themes (título y artista, sin vídeo; --sin-jikan lo desactiva). Los animes
aún sin emitir se marcan «Sin emitir / Sin temas aún» y no se tocan. Para pasar el bloqueo de Cloudflare: pip install curl_cffi Guarda en SQLite:
  · openings / endings  → lista JSON de títulos (el mismo formato que usa la web)
  · temas_extra         → {"OP~título": {"url": <.webm TV limpio de AnisongDB>, "artista": <cantante/grupo>}, ...}
                          (si falta "url", AniMusic busca el vídeo por su cuenta con filtro estricto de versiones TV)

No toca nada más (ni siquiera «actualizado_en», para que no cambie el orden de tus vitrinas) y nunca sobrescribe
una temporada que ya tenga algún opening o ending. Antes de escribir hace una copia de animag.db.

Requisitos: pip install httpx cloudscraper curl_cffi   (curl_cffi es opcional, pero Cloudflare suele aceptarlo donde rechaza a Python)
Uso (desde la carpeta backend, con el entorno donde instalaste las dependencias):
    python rellenar_temas.py --simular      # solo muestra lo que haría
    python rellenar_temas.py                # rellena de verdad
    python rellenar_temas.py --diagnostico "Sousou no Frieren T-2"   # traza paso a paso (no escribe nada)
Opciones: --pausa 0.7 (segundos entre consultas) · --minimo 0.6 (parecido mínimo del nombre) · --db RUTA
"""
import argparse
import asyncio
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import database as db  # noqa: E402
import musica_service as ms  # noqa: E402


def _lista(valor) -> list:
    try:
        datos = json.loads(valor or "[]")
    except (TypeError, ValueError):
        return []
    return datos if isinstance(datos, list) else []


def temporadas_pendientes(conn) -> list:
    filas = conn.execute(
        "SELECT t.id, t.nombre, t.openings, t.endings, t.mal_id, o.nombre AS obra "
        "FROM temporadas t JOIN obras o ON o.id = t.obra_id "
        "WHERE LOWER(o.tipo_obra) = 'anime' ORDER BY o.creado_en, t.rowid"
    ).fetchall()
    return [f for f in filas if not _lista(f["openings"]) and not _lista(f["endings"])]


def construir(temas: dict):
    """(openings, endings, temas_extra) con el formato exacto que guarda y lee la web."""
    openings = [t["titulo"] for t in temas["openings"]]
    endings = [t["titulo"] for t in temas["endings"]]
    extra = {}
    for tipo, clave in (("OP", "openings"), ("ED", "endings")):
        for t in temas[clave]:
            datos = {k: v for k, v in (("url", t.get("url")), ("artista", t.get("artista"))) if v}
            if datos:
                extra[f"{tipo}~{t['titulo']}"] = datos
    return openings, endings, db._limpiar_temas_extra(extra, openings, endings)


async def rellenar(conn, cliente, simular=False, minimo=0.6, salida=print, jikan=True) -> dict:
    resumen = {"revisadas": 0, "rellenadas": 0, "sin_coincidencia": [], "sin_temas": [], "dudosas": [], "sin_emitir": [], "animethemes": 0, "anisongdb": 0, "jikan": 0, "mal_web": 0}
    pendientes = temporadas_pendientes(conn)
    salida(f"{len(pendientes)} temporada(s) de anime sin openings ni endings.")
    for i, f in enumerate(pendientes, 1):
        nombre = (f["nombre"] or f["obra"] or "").strip()
        resumen["revisadas"] += 1
        if not nombre:
            continue
        try:  # T-X/Parte X → id de MyAnimeList (AniList/Jikan) → AnisongDB → AnimeThemes por id y por texto; sin temas de Jikan
            t = await ms.temas_anime(cliente, nombre, jikan=jikan, mal_id=f["mal_id"])
        except Exception as e:  # una consulta fallida no detiene el resto
            salida(f"[{i}/{len(pendientes)}] {nombre}: error ({type(e).__name__}: {e})")
            resumen["sin_coincidencia"].append(nombre)
            continue
        if not t:
            salida(f"[{i}/{len(pendientes)}] {nombre}: no está en AnisongDB ni en AnimeThemes")
            resumen["sin_coincidencia"].append(nombre)
            continue
        if t.get("fuente") == "sin_emitir":
            salida(f"[{i}/{len(pendientes)}] {nombre}: {ms.SIN_EMITIR}")
            resumen["sin_emitir"].append(nombre)
            continue
        if t["parecido"] < minimo:
            salida(f"[{i}/{len(pendientes)}] {nombre}: ¿«{t['anime']}»? parecido {t['parecido']:.2f}, se omite")
            resumen["dudosas"].append(f"{nombre} ≈ {t['anime']}")
            continue
        openings, endings, extra = construir(t)
        if not openings and not endings:
            salida(f"[{i}/{len(pendientes)}] {nombre}: «{t['anime']}» no tiene temas")
            resumen["sin_temas"].append(nombre)
            continue
        if t["fuente"] == "animethemes":
            resumen["animethemes"] += 1
        elif t["fuente"] == "anisongdb":
            resumen["anisongdb"] += 1
        elif t["fuente"] == "jikan":
            resumen["jikan"] += 1
        elif t["fuente"] == "mal_web":
            resumen["mal_web"] += 1
        con_url = sum(1 for v in extra.values() if v.get("url"))
        salida(f"[{i}/{len(pendientes)}] {nombre} ← «{t['anime']}» [{t['fuente']}]: {len(openings)} OP, {len(endings)} ED, {con_url} con vídeo directo")
        if not simular:
            conn.execute("UPDATE temporadas SET openings = ?, endings = ?, temas_extra = ? WHERE id = ?",
                         (json.dumps(openings, ensure_ascii=False), json.dumps(endings, ensure_ascii=False),
                          json.dumps(extra, ensure_ascii=False), f["id"]))
            conn.commit()  # cada anime se guarda al momento: si se interrumpe, no se pierde lo hecho
        resumen["rellenadas"] += 1
    return resumen


async def _principal(args):
    try:
        import httpx
    except ImportError:
        sys.exit("Falta httpx: pip install httpx")
    if args.db:
        db.DB_PATH = Path(args.db)
    if not db.DB_PATH.exists():
        sys.exit(f"No existe la base de datos: {db.DB_PATH}")
    db.init_db()  # añade la columna temas_extra si tu animag.db es anterior
    ms.PAUSA_CONSULTAS = args.pausa  # pausa entre consultas, también las de cloudscraper (que no pasan por httpx)
    ms.MODO_MASIVO = True  # ante 429/503 espera y reintenta, en vez de apagar la fuente 2 minutos (que dejaba fichas sin buscar)
    if args.diagnostico:
        ms.DEPURAR = True
        async with ms.cliente_http(15.0, 15.0) as http:
            print("— Sondeo de AnimeThemes (status y cuerpo reales) —")
            await ms.sondear_animethemes(http)
            for nombre in args.diagnostico:
                print(f"\n— Resolución de «{nombre}» —")
                t = await ms.temas_anime(http, nombre, jikan=not args.sin_jikan)
                print("RESULTADO:", json.dumps(t, ensure_ascii=False)[:600] if t else "ninguno")
        return
    if not args.simular:
        copia = db.DB_PATH.with_name(f"{db.DB_PATH.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(db.DB_PATH, copia)
        print(f"Copia de seguridad: {copia}")
    conn = db.get_connection()
    try:
        async with ms.cliente_http(15.0, 15.0) as http:
            r = await rellenar(conn, http, args.simular, args.minimo, jikan=not args.sin_jikan)
    finally:
        conn.close()
    print("\n— Resumen —" + (" (simulación: no se ha guardado nada)" if args.simular else ""))
    print(f"Revisadas: {r['revisadas']} · Rellenadas: {r['rellenadas']} (AnisongDB: {r['anisongdb']} · AnimeThemes: {r['animethemes']} · Jikan: {r['jikan']} · Ficha MAL: {r['mal_web']})")
    for titulo, clave in (("No encontradas en ninguna fuente", "sin_coincidencia"), ("Sin temas", "sin_temas"),
                          (ms.SIN_EMITIR, "sin_emitir"),
                          ("Coincidencia dudosa (omitidas; rellénalas a mano)", "dudosas")):
        if r[clave]:
            print(f"{titulo} ({len(r[clave])}): " + "; ".join(r[clave]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Rellena openings y endings vacíos desde AnisongDB.")
    ap.add_argument("--simular", action="store_true", help="no guarda nada, solo muestra lo que haría")
    ap.add_argument("--pausa", type=float, default=0.7, help="segundos entre consultas (por defecto 0.7; AnimeThemes, Jikan y AniList además tienen tope por minuto)")
    ap.add_argument("--minimo", type=float, default=0.6, help="parecido mínimo del nombre, de 0 a 1 (por defecto 0.6)")
    ap.add_argument("--diagnostico", nargs="+", metavar="TÍTULO",
                    help="no toca la base de datos: sondea AnimeThemes e imprime cada paso de la resolución de esos títulos, "
                         "p. ej. --diagnostico \"Sousou no Frieren T-2\" \"Re:Zero T-2 Parte 2\"")
    ap.add_argument("--sin-jikan", action="store_true", help="no usar los temas de Jikan/MyAnimeList (traen título y artista pero no vídeo)")
    ap.add_argument("--db", help="ruta de animag.db (por defecto la del backend)")
    asyncio.run(_principal(ap.parse_args()))
