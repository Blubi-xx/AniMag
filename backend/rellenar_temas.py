#!/usr/bin/env python3
"""Relleno masivo de openings y endings desde AnimeThemes.

Recorre animag.db, busca las temporadas de obras de tipo «anime» que tienen openings Y endings vacíos, pide sus temas
oficiales a la API pública de AnimeThemes (https://api.animethemes.moe) y guarda en SQLite:
  · openings / endings  → lista JSON de títulos (el mismo formato que usa la web)
  · temas_extra         → {"OP~título": {"url": <.webm TV limpio>, "artista": <cantante/grupo>}, ...}

No toca nada más (ni siquiera «actualizado_en», para que no cambie el orden de tus vitrinas) y nunca sobrescribe
una temporada que ya tenga algún opening o ending. Antes de escribir hace una copia de animag.db.

Uso (desde la carpeta backend, con el entorno donde instalaste las dependencias):
    python rellenar_temas.py --simular      # solo muestra lo que haría
    python rellenar_temas.py                # rellena de verdad
Opciones: --pausa 0.4 (segundos entre consultas) · --minimo 0.6 (parecido mínimo del nombre) · --db RUTA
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


class ClientePausado:
    """Envuelve el cliente HTTP: espera `pausa` segundos entre una consulta y la siguiente."""

    def __init__(self, cliente, pausa: float):
        self.cliente, self.pausa, self._ultimo = cliente, pausa, 0.0

    async def get(self, *args, **kwargs):
        resto = self._ultimo + self.pausa - time.monotonic()
        if resto > 0:
            await asyncio.sleep(resto)
        try:
            return await self.cliente.get(*args, **kwargs)
        finally:
            self._ultimo = time.monotonic()


def _lista(valor) -> list:
    try:
        datos = json.loads(valor or "[]")
    except (TypeError, ValueError):
        return []
    return datos if isinstance(datos, list) else []


def temporadas_pendientes(conn) -> list:
    filas = conn.execute(
        "SELECT t.id, t.nombre, t.openings, t.endings, o.nombre AS obra "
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


async def rellenar(conn, cliente, simular=False, minimo=0.6, salida=print) -> dict:
    resumen = {"revisadas": 0, "rellenadas": 0, "sin_coincidencia": [], "sin_temas": [], "dudosas": []}
    pendientes = temporadas_pendientes(conn)
    salida(f"{len(pendientes)} temporada(s) de anime sin openings ni endings.")
    for i, f in enumerate(pendientes, 1):
        nombre = (f["nombre"] or f["obra"] or "").strip()
        resumen["revisadas"] += 1
        if not nombre:
            continue
        try:
            a = await ms._anime_en_animethemes(cliente, nombre)
        except Exception as e:  # una consulta fallida no detiene el resto
            salida(f"[{i}/{len(pendientes)}] {nombre}: error de red ({type(e).__name__}: {e})")
            resumen["sin_coincidencia"].append(nombre)
            continue
        if not a:
            salida(f"[{i}/{len(pendientes)}] {nombre}: no está en AnimeThemes")
            resumen["sin_coincidencia"].append(nombre)
            continue
        nombres = [a.get("name")] + [s.get("text") for s in ms._sinonimos(a)]
        parecido = max((ms._sim(ms.anime_base(nombre), x) for x in nombres if x), default=0.0)
        if parecido < minimo:
            salida(f"[{i}/{len(pendientes)}] {nombre}: ¿«{a.get('name')}»? parecido {parecido:.2f}, se omite")
            resumen["dudosas"].append(f"{nombre} ≈ {a.get('name')}")
            continue
        openings, endings, extra = construir(ms.temas_de_anime(a))
        if not openings and not endings:
            salida(f"[{i}/{len(pendientes)}] {nombre}: «{a.get('name')}» no tiene temas")
            resumen["sin_temas"].append(nombre)
            continue
        salida(f"[{i}/{len(pendientes)}] {nombre} ← «{a.get('name')}»: {len(openings)} OP, {len(endings)} ED, {len(extra)} con enlace/artista")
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
    if not args.simular:
        copia = db.DB_PATH.with_name(f"{db.DB_PATH.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(db.DB_PATH, copia)
        print(f"Copia de seguridad: {copia}")
    conn = db.get_connection()
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=ms.UA) as http:
            r = await rellenar(conn, ClientePausado(http, args.pausa), args.simular, args.minimo)
    finally:
        conn.close()
    print("\n— Resumen —" + (" (simulación: no se ha guardado nada)" if args.simular else ""))
    print(f"Revisadas: {r['revisadas']} · Rellenadas: {r['rellenadas']}")
    for titulo, clave in (("No encontradas en AnimeThemes", "sin_coincidencia"), ("Sin temas en AnimeThemes", "sin_temas"),
                          ("Coincidencia dudosa (omitidas; rellénalas a mano)", "dudosas")):
        if r[clave]:
            print(f"{titulo} ({len(r[clave])}): " + "; ".join(r[clave]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Rellena openings y endings vacíos desde AnimeThemes.")
    ap.add_argument("--simular", action="store_true", help="no guarda nada, solo muestra lo que haría")
    ap.add_argument("--pausa", type=float, default=0.4, help="segundos entre consultas (por defecto 0.4)")
    ap.add_argument("--minimo", type=float, default=0.6, help="parecido mínimo del nombre, de 0 a 1 (por defecto 0.6)")
    ap.add_argument("--db", help="ruta de animag.db (por defecto la del backend)")
    asyncio.run(_principal(ap.parse_args()))
