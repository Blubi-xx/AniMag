"""Rellena el mal_id de las entradas existentes de animag.db (necesario para sincronizar con MyAnimeList).

Orden de resolución para cada entrada sin mal_id:
  1. Su lista de MAL (si hay sesión): coincidencia exacta de título (incluidos títulos alternativos).
  2. AniList (`idMal`), con la misma lógica de temporadas que usa AniMag (T-2, Parte 2…).
  3. Búsqueda directa en MAL (solo con sesión): se acepta un título casi idéntico.
Antes de guardar se hace una copia animag.db.bak-FECHA. Con --simular no se escribe nada.

Uso:  python vincular_mal.py --simular
      python vincular_mal.py
      python vincular_mal.py --solo anime --db /ruta/animag.db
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
            items = [i for i in db.elementos_para_mal(tipo) if not i.get("mal_id")]
            if not items:
                print(f"[{tipo}] todo vinculado.")
                continue
            indice = {}
            if sesion:
                try:
                    for e in await mal.lista_mal(client, tipo):
                        nodo = e.get("node") or {}
                        for n in mal._nombres_mal(nodo):
                            indice.setdefault(mal._clave(n), set()).add(nodo["id"])
                    print(f"[{tipo}] lista de MAL leída ({len(indice)} títulos).")
                except mal.MalError as ex:
                    print(f"[{tipo}] no se pudo leer tu lista de MAL: {ex}")
            for i, it in enumerate(items, 1):
                total += 1
                nombre = it["nombre"]
                mid, via = None, ""
                ids = indice.get(mal._clave(nombre)) or (indice.get(mal._clave(it["obra_nombre"])) if it["clase"] == "obra" else None)
                if ids and len(ids) == 1:
                    mid, via = next(iter(ids)), "tu lista de MAL"
                if not mid:
                    mid = await mal.resolver_mal_id(client, tipo, nombre, con_sesion=sesion)
                    via = "AniList/MAL" if mid else ""
                if mid:
                    vinculados += 1
                    if not args.simular:
                        db.fijar_mal_id(it["clase"], it["id"], mid)
                print(f"  [{i}/{len(items)}] {nombre} → {mid or 'sin coincidencia'}{f'  ({via})' if mid else ''}")
    print(f"\nVinculadas {vinculados} de {total} entradas sin mal_id{' (simulación: no se guardó nada)' if args.simular else ''}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Rellena el mal_id de las entradas de AniMag.")
    ap.add_argument("--simular", action="store_true", help="no guarda nada, solo muestra lo que haría")
    ap.add_argument("--solo", choices=["anime", "manga", "ambos"], default="ambos")
    ap.add_argument("--db", help="ruta de animag.db (por defecto la del backend)")
    asyncio.run(_principal(ap.parse_args()))
