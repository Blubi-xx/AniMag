"""Animes que dejan de estar «En emisión»: se consulta AniList (status FINISHED) y, si hay sesión, MAL (finished_airing).
Al terminar: estado_emision → «Finalizado» y, si ya se vieron todos los episodios, el progreso pasa a «Completado»."""
import re
import time
from datetime import datetime

import database as db

CACHE_HORAS = 12
_Q_LOTE = "query($ids:[Int]){Page(perPage:50){media(idMal_in:$ids,type:ANIME){id idMal status episodes}}}"


def _entero(x) -> int:
    m = re.search(r"\d+", str(x or ""))
    return int(m.group()) if m else 0


async def _anilist_lote(client, mal_ids: list) -> dict:
    """{mal_id: {'status', 'episodes'}} para hasta 50 ids por petición."""
    import musica_service as ms
    out = {}
    for i in range(0, len(mal_ids), 50):
        lote = mal_ids[i:i + 50]
        try:
            await ms._pausa("anilist", 0.8)
            r = await client.post(ms.ANILIST, json={"query": _Q_LOTE, "variables": {"ids": lote}})
            if r.status_code != 200:
                continue
            for m in (((r.json() or {}).get("data") or {}).get("Page") or {}).get("media") or []:
                if m.get("idMal"):
                    out[int(m["idMal"])] = {"status": m.get("status"), "episodes": m.get("episodes")}
        except Exception as e:  # noqa: BLE001
            print(f"[Emisión aviso] AniList: {type(e).__name__}")
    return out


async def _estado_mal(client, mal_id: int):
    import mal_service as mal
    try:
        r = await mal._api(client, "GET", f"{mal.API}/anime/{mal_id}", params={"fields": "status,num_episodes"})
        if r.status_code == 200:
            j = r.json()
            return {"status": "FINISHED" if j.get("status") == "finished_airing" else j.get("status"), "episodes": j.get("num_episodes")}
    except mal.MalError:
        pass
    return None


def _aplicar(t: dict, fin: dict):
    """Marca como finalizada la temporada `t`. → resumen del cambio."""
    total = _entero(t.get("episodios")) or int(fin.get("episodes") or 0)
    vistos = int(t.get("episodios_vistos") or 0)
    obra = db.obtener_obra(t["obra_id"]) or {}
    datos = next((dict(x) for x in obra.get("temporadas", []) if x["id"] == t["id"]), None)
    if datos is None:
        return None
    datos["estado_emision"] = "Finalizado"
    if not _entero(datos.get("episodios")) and total:
        datos["episodios"] = str(total)
    completada = False
    if total > 0 and vistos >= total and datos.get("progreso") == "Viendo":
        datos["progreso"] = "Completado"  # guardar_temporada fija la fecha de finalización
        completada = True
    db.guardar_temporada(t["obra_id"], datos)
    return {"id": t["id"], "nombre": t.get("nombre") or t.get("obra_nombre"), "completado": completada}


async def comprobar_emisiones(client, forzar: bool = False) -> list:
    """Revisa las temporadas «En emisión» (como mucho una vez cada 12 h salvo `forzar`). Los cambios quedan como avisos pendientes
    (`emision_avisos`) hasta que la interfaz los muestre; devuelve los cambios de esta pasada."""
    ultima = db.obtener_ajuste("emision_ultima") or 0
    if not forzar and time.time() - float(ultima) < CACHE_HORAS * 3600:
        return []
    pendientes = db.temporadas_en_emision()
    cambios = []
    if pendientes:
        con_id = [t for t in pendientes if t.get("mal_id")]
        estados = await _anilist_lote(client, sorted({int(t["mal_id"]) for t in con_id})) if con_id else {}
        import musica_service as ms
        for t in pendientes:
            fin = estados.get(int(t["mal_id"])) if t.get("mal_id") else None
            if t.get("mal_id") and not fin and db.obtener_ajuste("mal_auth"):
                fin = await _estado_mal(client, int(t["mal_id"]))
            if not t.get("mal_id"):
                info = await ms.info_anime(client, t.get("nombre") or t.get("obra_nombre") or "", jikan=False)
                if info.get("mal_id"):
                    db.fijar_mal_id("temporada", t["id"], info["mal_id"])
                if info.get("estado"):
                    fin = {"status": info["estado"], "episodes": info.get("episodios")}
            if fin and fin.get("status") == "FINISHED":
                c = _aplicar(t, fin)
                if c:
                    cambios.append(c)
    if cambios:
        previos = db.obtener_ajuste("emision_avisos", []) or []
        db.guardar_ajuste("emision_avisos", previos + [{**c, "fecha": datetime.utcnow().isoformat()} for c in cambios])
    db.guardar_ajuste("emision_ultima", time.time())
    return cambios


def tomar_avisos() -> list:
    """Avisos pendientes de mostrar (se vacían al leerlos)."""
    avisos = db.obtener_ajuste("emision_avisos", []) or []
    if avisos:
        db.borrar_ajuste("emision_avisos")
    return avisos
