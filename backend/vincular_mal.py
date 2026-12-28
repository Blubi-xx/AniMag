"""Rellena el mal_id de las entradas existentes de animag.db (necesario para sincronizar con MyAnimeList) y, con --reparar,
deshace las Obras sueltas que una sincronización anterior creó por cada temporada de MAL.

Para cada temporada de AniMag sin mal_id (en una Obra o suelta):
  1. Se cruza con TU LISTA de MAL (necesita sesión): título normalizado (T-2 ≈ 2nd Season ≈ II, Parte 2 ≈ Part 2) contra el título,
     el inglés, el japonés y los sinónimos que devuelve MAL; el año de estreno desempata.
  2. Si no sale, AniList (`idMal`) y, con sesión, búsqueda directa en MAL (se acepta un título casi idéntico).
Antes de guardar se hace una copia animag.db.bak-FECHA. Con --simular no se escribe nada.

Uso:  python vincular_mal.py --reparar --simular     (ver qué obras sueltas se fusionarían)
      python vincular_mal.py --reparar               (fusionarlas y vincular el resto)
      python vincular_mal.py --simular / python vincular_mal.py
      opciones: --solo anime|manga|ambos  --db /ruta/animag.db  --desde AAAA-MM-DD (solo obras creadas desde esa fecha al reparar)
"""
import argparse
import asyncio
import shutil
import sys
import time
from pathlib import Path

import database as db
import mal_service as mal
import musica_service as ms


async def _principal(args):
    if args.db:
        db.DB_PATH = Path(args.db)
    if not db.DB_PATH.exists():
        sys.exit(f"No existe la base de datos: {db.DB_PATH}")
    db.init_db()  # añade las columnas que falten
    tipos = ["anime", "manga"] if args.solo == "ambos" else [args.solo]
    sesion = bool(db.obtener_ajuste("mal_auth"))
    if not sesion:
        print("Aviso: sin sesión de MAL (conéctala desde la web); solo se usará AniList.")
    if not args.simular:
        copia = db.DB_PATH.with_name(f"{db.DB_PATH.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(db.DB_PATH, copia)
        print(f"Copia de seguridad: {copia}")

    total = vinculados = 0
    async with ms.cliente_http(15.0, 10.0) as client:
        for tipo in tipos:
            entradas = []
            if sesion:
                try:
                    entradas = await mal.lista_mal(client, tipo)
                    print(f"[{tipo}] lista de MAL leída ({len(entradas)} entradas).")
                except mal.MalError as ex:
                    print(f"[{tipo}] no se pudo leer tu lista de MAL: {ex}")
            nodos = {int(e["node"]["id"]): e["node"] for e in entradas if (e.get("node") or {}).get("id")}
            if args.reparar:
                informe = mal.reparar_obras_sueltas(tipo, nodos, args.simular, args.desde)
                for linea in informe:
                    print("  " + linea)
                print(f"[{tipo}] obras sueltas reparadas: {len(informe)}")
            items = [i for i in db.elementos_para_mal(tipo) if not i.get("mal_id")]
            if not items:
                print(f"[{tipo}] todo vinculado.")
                continue
            total += len(items)
            usados = {int(i["mal_id"]) for i in db.elementos_para_mal(tipo) if i.get("mal_id")}
            emparejadas = mal.emparejar(tipo, entradas, items) if entradas else {}
            por_item = {id(it): (mid, "tu lista de MAL") for mid, it in emparejadas.items()}
            for i, it in enumerate(items, 1):
                mid, via = por_item.get(id(it), (None, ""))
                if not mid:
                    mid = await mal.resolver_mal_id(client, tipo, it["nombre"], con_sesion=sesion)
                    if mid and int(mid) in usados | {m for m, _ in por_item.values()}:
                        mid = None  # ya pertenece a otra entrada de AniMag
                    via = "AniList/MAL" if mid else ""
                if mid:
                    vinculados += 1
                    usados.add(int(mid))
                    if not args.simular:
                        db.fijar_mal_id(it["clase"], it["id"], mid)
                print(f"  [{i}/{len(items)}] {it['nombre']} → {mid or 'sin coincidencia'}{f'  ({via})' if mid else ''}")
    print(f"\nVinculadas {vinculados} de {total} entradas sin mal_id{' (simulación: no se guardó nada)' if args.simular else ''}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Rellena el mal_id de las entradas de AniMag.")
    ap.add_argument("--simular", action="store_true", help="no guarda nada, solo muestra lo que haría")
    ap.add_argument("--solo", choices=["anime", "manga", "ambos"], default="ambos")
    ap.add_argument("--reparar", action="store_true", help="fusiona las Obras sueltas creadas por una importación anterior de MAL")
    ap.add_argument("--desde", help="con --reparar: solo obras creadas desde esa fecha (AAAA-MM-DD)")
    ap.add_argument("--db", help="ruta de animag.db (por defecto la del backend)")
    asyncio.run(_principal(ap.parse_args()))
