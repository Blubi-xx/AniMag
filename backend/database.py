import sqlite3
import json
import time
import uuid
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "animag.db"

ATRIBUTOS_DEFECTO = {
    "Romántico": 0,
    "Divertido": 0,
    "Triste": 0,
    "Emocionante": 0,
    "Frustrante": 0,
}


class _Conexion(sqlite3.Connection):
    """Conexión cuyo `with` confirma (o revierte) Y CIERRA al salir: sqlite3 por sí solo solo confirma, y cada `with` dejaba una
    conexión abierta hasta que el recolector la liberaba (con una importación grande: «Too many open files»)."""

    def __exit__(self, tipo, valor, traza):
        try:
            return super().__exit__(tipo, valor, traza)
        finally:
            self.close()


def get_connection():
    conn = sqlite3.connect(DB_PATH, factory=_Conexion, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
    except Exception:
        conn.close()
        raise
    return conn


def init_db():
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS obras (
                id TEXT PRIMARY KEY,
                tipo_obra TEXT NOT NULL CHECK(tipo_obra IN ('anime', 'manga')),
                nombre TEXT NOT NULL,
                progreso_base TEXT NOT NULL DEFAULT 'Pendiente',
                creado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS temporadas (
                id TEXT PRIMARY KEY,
                obra_id TEXT NOT NULL,
                nombre TEXT NOT NULL,
                creador TEXT DEFAULT '',
                estudio TEXT DEFAULT '',
                genero TEXT DEFAULT '',
                tipo TEXT DEFAULT '',
                temporada TEXT DEFAULT '',
                episodios TEXT DEFAULT '',
                episodios_vistos INTEGER DEFAULT 0,
                duracion TEXT DEFAULT '',
                estado_emision TEXT DEFAULT '',
                temporada_emision TEXT DEFAULT '',
                dia_emision TEXT DEFAULT '',
                fecha_inicio_emision TEXT DEFAULT '',
                anio_publicacion TEXT DEFAULT '',
                sinopsis TEXT DEFAULT '',
                progreso TEXT NOT NULL DEFAULT 'Pendiente',
                plataformas TEXT DEFAULT '[]',
                atributos TEXT DEFAULT '{}',
                personajes TEXT DEFAULT '[]',
                openings TEXT DEFAULT '[]',
                endings TEXT DEFAULT '[]',
                momentos TEXT DEFAULT '',
                portada TEXT DEFAULT '',
                estrellas REAL DEFAULT 0,
                editorial_espana TEXT DEFAULT '',
                actualizado_en TEXT DEFAULT '',
                tomos TEXT DEFAULT '',
                tomos_leidos INTEGER DEFAULT 0,
                temas_extra TEXT DEFAULT '{}',
                FOREIGN KEY (obra_id) REFERENCES obras(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ajustes (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS musica_favoritos (
                temporada_id TEXT NOT NULL,
                tipo TEXT NOT NULL CHECK(tipo IN ('OP', 'ED')),
                titulo TEXT NOT NULL,
                creado_en TEXT NOT NULL,
                PRIMARY KEY (temporada_id, tipo, titulo),
                FOREIGN KEY (temporada_id) REFERENCES temporadas(id) ON DELETE CASCADE
            );
            """
        )
        # bases de datos creadas antes de estas columnas
        existentes = {fila["name"] for fila in conn.execute("PRAGMA table_info(temporadas)")}
        nuevas = {
            "editorial_espana": "TEXT DEFAULT ''",
            "actualizado_en": "TEXT DEFAULT ''",
            "tomos": "TEXT DEFAULT ''",
            "tomos_leidos": "INTEGER DEFAULT 0",
            "temas_extra": "TEXT DEFAULT '{}'",  # URL manual y artista de cada opening/ending
            "completado_en": "TEXT DEFAULT ''",  # cuándo pasó a «Completado» (no cambia al editar otros datos)
            "mal_id": "INTEGER",  # id de esa temporada / película / OVA en MyAnimeList
            "reviendo": "INTEGER DEFAULT 0",  # re-visionado / re-lectura activo (MAL: is_rewatching / is_rereading): solo con progreso «Viendo»
            "veces_revisto": "INTEGER DEFAULT 0",  # veces que se ha vuelto a ver / leer (MAL: num_times_rewatched / num_times_reread); se conserva al terminar
        }
        for columna, definicion in nuevas.items():
            if columna not in existentes:
                conn.execute(f"ALTER TABLE temporadas ADD COLUMN {columna} {definicion}")
                if columna == "veces_revisto":
                    # modelo anterior: el re-visionado era un «Completado» con la casilla puesta. Ahora pasa a «Viendo» + contador 1
                    conn.execute("UPDATE temporadas SET progreso = 'Viendo', veces_revisto = 1 WHERE reviendo = 1 AND progreso = 'Completado'")
                if columna == "completado_en":
                    # lo ya completado conserva como fecha la de su último guardado (lo mejor que se sabe)
                    conn.execute("UPDATE temporadas SET completado_en = actualizado_en WHERE progreso = 'Completado'")
                if columna == "tomos":
                    # hasta ahora el total de tomos de un manga se guardaba en «duracion»: se copia una sola vez
                    conn.execute(
                        "UPDATE temporadas SET tomos = duracion WHERE duracion != '' "
                        "AND obra_id IN (SELECT id FROM obras WHERE tipo_obra = 'manga')"
                    )
        # obras: orden personalizado del índice y mal_id (solo se usa en obras sin formularios, que no tienen dónde guardarlo)
        obras_cols = {fila["name"] for fila in conn.execute("PRAGMA table_info(obras)")}
        if "orden" not in obras_cols:
            conn.execute("ALTER TABLE obras ADD COLUMN orden INTEGER DEFAULT 0")
            # el orden de siempre (cronológico) pasa a ser el orden guardado
            for pos, fila in enumerate(conn.execute("SELECT id FROM obras ORDER BY creado_en ASC, rowid ASC").fetchall(), 1):
                conn.execute("UPDATE obras SET orden = ? WHERE id = ?", (pos, fila["id"]))
        if "mal_id" not in obras_cols:
            conn.execute("ALTER TABLE obras ADD COLUMN mal_id INTEGER")


# ---- ajustes sueltos (tokens de MyAnimeList, última comprobación de emisiones…) ----
def obtener_ajuste(clave, defecto=None):
    with get_connection() as conn:
        fila = conn.execute("SELECT valor FROM ajustes WHERE clave = ?", (clave,)).fetchone()
    if not fila:
        return defecto
    try:
        return json.loads(fila["valor"])
    except (TypeError, ValueError):
        return defecto


def guardar_ajuste(clave, valor):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO ajustes (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
            (clave, json.dumps(valor, ensure_ascii=False)),
        )


def borrar_ajuste(clave):
    with get_connection() as conn:
        conn.execute("DELETE FROM ajustes WHERE clave = ?", (clave,))


def _limpiar_temas_extra(extra, openings, endings):
    """Deja solo {«OP~título»: {url, artista, verificado}} de temas que siguen en las listas (renombrar o borrar un tema limpia su dato).
    «verificado»: el tema se eligió de las sugerencias (AnimeThemes / AnisongDB / YouTube); sin url ni verificado es solo texto."""
    vivos = {f"OP~{t}" for t in openings or []} | {f"ED~{t}" for t in endings or []}
    limpio = {}
    if isinstance(extra, dict):
        for clave, v in extra.items():
            if clave in vivos and isinstance(v, dict):
                url = str(v.get("url") or "").strip()[:600]
                artista = str(v.get("artista") or "").strip()[:200]
                verificado = bool(v.get("verificado"))
                if url or artista or verificado:
                    limpio[clave] = {k: x for k, x in (("url", url), ("artista", artista), ("verificado", True if verificado else "")) if x}
    return limpio


def _nuevo_id():
    return uuid.uuid4().hex[:12]


def _fila_a_temporada(row):
    d = dict(row)
    d["plataformas"] = json.loads(d["plataformas"] or "[]")
    d["atributos"] = {**ATRIBUTOS_DEFECTO, **json.loads(d["atributos"] or "{}")}
    d["personajes"] = json.loads(d["personajes"] or "[]")
    d["openings"] = json.loads(d["openings"] or "[]")
    d["endings"] = json.loads(d["endings"] or "[]")
    d["temas_extra"] = json.loads(d.get("temas_extra") or "{}")
    d["episodios_vistos"] = int(d.get("episodios_vistos") or 0)
    d["tomos_leidos"] = int(d.get("tomos_leidos") or 0)
    d["estrellas"] = float(d.get("estrellas") or 0)
    d["mal_id"] = int(d["mal_id"]) if d.get("mal_id") else None
    d["reviendo"] = bool(d.get("reviendo")) and d.get("progreso") in ("Viendo", "En pausa")
    d["veces_revisto"] = max(0, int(d.get("veces_revisto") or 0))
    return d


def obtener_obras(tipo_obra=None):
    with get_connection() as conn:
        if tipo_obra:
            obras_rows = conn.execute(
                "SELECT * FROM obras WHERE tipo_obra = ? ORDER BY orden ASC, creado_en ASC, rowid ASC",
                (tipo_obra,),
            ).fetchall()
        else:
            obras_rows = conn.execute(
                "SELECT * FROM obras ORDER BY orden ASC, creado_en ASC, rowid ASC"
            ).fetchall()

        # una sola consulta para todas las temporadas (antes: una por obra)
        ids = [o["id"] for o in obras_rows]
        por_obra = {i: [] for i in ids}
        if tipo_obra:
            temps_rows = conn.execute(
                "SELECT * FROM temporadas WHERE obra_id IN (SELECT id FROM obras WHERE tipo_obra = ?) ORDER BY rowid ASC",
                (tipo_obra,),
            ).fetchall()
        else:
            temps_rows = conn.execute("SELECT * FROM temporadas ORDER BY rowid ASC").fetchall()
        for t in temps_rows:
            if t["obra_id"] in por_obra:
                por_obra[t["obra_id"]].append(_fila_a_temporada(t))
        resultado = []
        for o_row in obras_rows:
            obra = dict(o_row)
            obra["temporadas"] = por_obra[obra["id"]]
            resultado.append(obra)
        return resultado


def obtener_obra(obra_id):
    with get_connection() as conn:
        o_row = conn.execute("SELECT * FROM obras WHERE id = ?", (obra_id,)).fetchone()
        if not o_row:
            return None
        obra = dict(o_row)
        temps_rows = conn.execute(
            "SELECT * FROM temporadas WHERE obra_id = ? ORDER BY rowid ASC",
            (obra_id,),
        ).fetchall()
        obra["temporadas"] = [_fila_a_temporada(t) for t in temps_rows]
        return obra


def _siguiente_orden(conn):
    return (conn.execute("SELECT COALESCE(MAX(orden), 0) FROM obras").fetchone()[0] or 0) + 1


def _guardar_obra(conn, datos, permitir_repetida=False):
    """Crea o renombra una obra con la conexión dada (sin abrir otra). → id de la obra."""
    nombre = str(datos.get("nombre", "")).strip()
    if not nombre:
        raise ValueError("La obra necesita un nombre.")
    tipo_obra = datos.get("tipo_obra", "anime")
    progreso_base = datos.get("progreso_base", "Pendiente")
    obra_id = datos.get("id")

    if not permitir_repetida:
        repetida = conn.execute(
            "SELECT id FROM obras WHERE tipo_obra = ? AND LOWER(nombre) = LOWER(?) AND id != ?",
            (tipo_obra, nombre, obra_id or ""),
        ).fetchone()
        if repetida:
            raise ValueError(f"«{nombre}» ya está en tu biblioteca.")

    existe = obra_id and conn.execute("SELECT id, nombre FROM obras WHERE id = ?", (obra_id,)).fetchone()
    if existe:
        anterior = existe["nombre"] or ""
        conn.execute("UPDATE obras SET nombre = ? WHERE id = ?", (nombre, obra_id))
        if anterior and anterior != nombre:
            # las entradas llevan el nombre de la obra («Obra», «Obra T-2», «Obra Parte 2»): se renombran con ella (sin tocar fechas ni progreso)
            for t in conn.execute("SELECT id, nombre FROM temporadas WHERE obra_id = ?", (obra_id,)).fetchall():
                n = t["nombre"] or ""
                if n.lower() == anterior.lower():
                    conn.execute("UPDATE temporadas SET nombre = ? WHERE id = ?", (nombre, t["id"]))
                elif n.lower().startswith(anterior.lower() + " "):
                    conn.execute("UPDATE temporadas SET nombre = ? WHERE id = ?", (nombre + n[len(anterior):], t["id"]))
    else:
        obra_id = obra_id or _nuevo_id()
        orden = datos.get("orden")
        orden = int(orden) if isinstance(orden, (int, float)) and not isinstance(orden, bool) else _siguiente_orden(conn)
        mal_id = datos.get("mal_id")
        conn.execute(
            "INSERT INTO obras (id, tipo_obra, nombre, progreso_base, creado_en, orden, mal_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (obra_id, tipo_obra, nombre, progreso_base, datos.get("creado_en") or datetime.utcnow().isoformat(), orden,
             int(mal_id) if mal_id else None),
        )
    return obra_id


def guardar_obra(datos):
    with get_connection() as conn:
        obra_id = _guardar_obra(conn, datos)
    return obtener_obra(obra_id)


def reordenar_obras(tipo_obra, ids):
    """Guarda el orden personalizado del índice: `ids` (de ese tipo) pasan a ir en ese orden; las que no vengan, detrás."""
    with get_connection() as conn:
        actuales = [f["id"] for f in conn.execute(
            "SELECT id FROM obras WHERE tipo_obra = ? ORDER BY orden ASC, creado_en ASC, rowid ASC", (tipo_obra,))]
        conocidas = set(actuales)
        nuevas = list(dict.fromkeys(i for i in ids if i in conocidas))
        final = nuevas + [i for i in actuales if i not in set(nuevas)]
        for pos, obra_id in enumerate(final, 1):
            conn.execute("UPDATE obras SET orden = ? WHERE id = ?", (pos, obra_id))
    return len(final)


def eliminar_obra(obra_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM obras WHERE id = ?", (obra_id,))


def guardar_temporada(obra_id, datos, conservar_fecha=False):
    # conservar_fecha: al importar una copia se respeta la fecha que traía cada entrada
    with get_connection() as conn:
        return _guardar_temporada(conn, obra_id, datos, conservar_fecha)


def _guardar_temporada(conn, obra_id, datos, conservar_fecha=False):
    """Crea o actualiza una temporada con la conexión dada (sin abrir otra). → la temporada guardada."""
    obra = conn.execute("SELECT id FROM obras WHERE id = ?", (obra_id,)).fetchone()
    if not obra:
        raise ValueError("La obra ya no existe.")

    temp_id = datos.get("id")
    previa = temp_id and conn.execute("SELECT * FROM temporadas WHERE id = ?", (temp_id,)).fetchone()

    if previa:
        actual = _fila_a_temporada(previa)
        actual.update({k: v for k, v in datos.items() if v is not None})
        d = actual
    else:
        d = datos

    mal_id = int(d["mal_id"]) if str(d.get("mal_id") or "").isdigit() and int(d["mal_id"]) > 0 else None  # 0 / vacío = sin vínculo
    # Rewatch / Reread: activarlo fuerza «Viendo» (= «Leyendo» en manga) salvo que se esté pausando («En pausa» lo conserva);
    # cualquier otro progreso (Completado…) lo termina, pero el contador se conserva
    veces_revisto = max(0, int(d.get("veces_revisto") or 0))
    if datos.get("reviendo") is True and d.get("progreso") != "En pausa":
        d["progreso"] = "Viendo"
    reviendo = bool(d.get("reviendo")) and d.get("progreso") in ("Viendo", "En pausa")
    if reviendo and veces_revisto < 1:
        veces_revisto = 1
    if mal_id and not conservar_fecha:  # un mismo ID de MAL no puede estar en dos entradas del mismo tipo: la sincronización las confundiría
        otra = conn.execute(
            "SELECT t.nombre, o.nombre AS obra FROM temporadas t JOIN obras o ON o.id = t.obra_id "
            "WHERE t.mal_id = ? AND t.id != ? AND o.tipo_obra = (SELECT tipo_obra FROM obras WHERE id = ?)",
            (mal_id, temp_id or "", obra_id)).fetchone()
        if otra:
            raise ValueError(f"El MAL ID {mal_id} ya está asignado a «{otra['nombre'] or otra['obra']}».")
    ahora = datetime.utcnow().isoformat()
    progreso_nuevo = d.get("progreso", "Pendiente")
    if progreso_nuevo != "Completado":
        completado_en = ""
    elif conservar_fecha:  # importación: se respeta lo que traía la copia
        completado_en = d.get("completado_en") or d.get("actualizado_en") or ahora
    elif previa and previa["progreso"] == "Completado":
        # ya estaba completado: editar una nota o la puntuación NO cambia cuándo se terminó
        completado_en = previa["completado_en"] or previa["actualizado_en"] or ahora
    else:
        completado_en = ahora  # pasa a «Completado» en este guardado

    campos = (
        obra_id,
        d.get("nombre", ""),
        d.get("creador", ""),
        d.get("estudio", ""),
        d.get("genero", ""),
        d.get("tipo", ""),
        d.get("temporada", ""),
        str(d.get("episodios", "")),
        int(d.get("episodios_vistos", 0) or 0),
        str(d.get("duracion", "")),
        d.get("estado_emision", ""),
        d.get("temporada_emision", ""),
        d.get("dia_emision", ""),
        d.get("fecha_inicio_emision", ""),
        str(d.get("anio_publicacion", "")),
        d.get("sinopsis", ""),
        d.get("progreso", "Pendiente"),
        json.dumps(d.get("plataformas", []), ensure_ascii=False),
        json.dumps({**ATRIBUTOS_DEFECTO, **d.get("atributos", {})}, ensure_ascii=False),
        json.dumps(d.get("personajes", []), ensure_ascii=False),
        json.dumps(d.get("openings", []), ensure_ascii=False),
        json.dumps(d.get("endings", []), ensure_ascii=False),
        d.get("momentos", ""),
        d.get("portada", ""),
        float(d.get("estrellas", 0) or 0),
        d.get("editorial_espana", "") or "",
        (d.get("actualizado_en") if conservar_fecha else None) or datetime.utcnow().isoformat(),
        str(d.get("tomos", "") or ""),
        int(d.get("tomos_leidos", 0) or 0),
        json.dumps(_limpiar_temas_extra(d.get("temas_extra"), d.get("openings"), d.get("endings")), ensure_ascii=False),
        completado_en,
        mal_id,
        1 if reviendo else 0,
        veces_revisto,
    )

    if previa:
        conn.execute(
            """
            UPDATE temporadas SET
                obra_id=?, nombre=?, creador=?, estudio=?, genero=?, tipo=?,
                temporada=?, episodios=?, episodios_vistos=?, duracion=?, estado_emision=?,
                temporada_emision=?, dia_emision=?, fecha_inicio_emision=?, anio_publicacion=?,
                sinopsis=?, progreso=?, plataformas=?, atributos=?, personajes=?, openings=?,
                endings=?, momentos=?, portada=?, estrellas=?, editorial_espana=?, actualizado_en=?, tomos=?, tomos_leidos=?, temas_extra=?, completado_en=?, mal_id=?, reviendo=?, veces_revisto=?
            WHERE id=?
            """,
            (*campos, temp_id),
        )
    else:
        temp_id = temp_id or _nuevo_id()
        conn.execute(
            """
            INSERT INTO temporadas (
                id, obra_id, nombre, creador, estudio, genero, tipo,
                temporada, episodios, episodios_vistos, duracion, estado_emision,
                temporada_emision, dia_emision, fecha_inicio_emision, anio_publicacion,
                sinopsis, progreso, plataformas, atributos, personajes, openings,
                endings, momentos, portada, estrellas, editorial_espana, actualizado_en, tomos, tomos_leidos, temas_extra, completado_en, mal_id, reviendo, veces_revisto
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (temp_id, *campos),
        )

    fila = conn.execute("SELECT * FROM temporadas WHERE id = ?", (temp_id,)).fetchone()
    return _fila_a_temporada(fila)


def renombrar_temporada(temporada_id, nombre):
    """Cambia solo el nombre de una entrada (no toca fechas ni progreso)."""
    with get_connection() as conn:
        conn.execute("UPDATE temporadas SET nombre = ? WHERE id = ?", (nombre, temporada_id))


def eliminar_temporada(temporada_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM temporadas WHERE id = ?", (temporada_id,))


def mover_temporada(origen_id, temporada_id, destino_id):
    with get_connection() as conn:
        origen = conn.execute("SELECT * FROM obras WHERE id = ?", (origen_id,)).fetchone()
        destino = conn.execute("SELECT * FROM obras WHERE id = ?", (destino_id,)).fetchone()
        temp = conn.execute(
            "SELECT * FROM temporadas WHERE id = ? AND obra_id = ?", (temporada_id, origen_id)
        ).fetchone()
        if not origen or not destino or not temp:
            raise ValueError("No se pudo mover: la obra o el formulario no existen.")
        if origen["tipo_obra"] != destino["tipo_obra"]:
            raise ValueError("Solo se puede mover entre obras del mismo tipo.")
        nombre_final = temp["nombre"] or origen["nombre"]
        conn.execute(
            "UPDATE temporadas SET obra_id = ?, nombre = ? WHERE id = ?",
            (destino_id, nombre_final, temporada_id),
        )


def obtener_favoritos_musica():
    with get_connection() as conn:
        filas = conn.execute(
            "SELECT temporada_id, tipo, titulo FROM musica_favoritos ORDER BY creado_en DESC"
        ).fetchall()
        return [dict(f) for f in filas]


def marcar_favorito_musica(temporada_id, tipo, titulo, favorito=True):
    tipo = str(tipo).upper()
    titulo = str(titulo or "").strip()
    if tipo not in ("OP", "ED") or not titulo:
        raise ValueError("Tema no válido.")
    with get_connection() as conn:
        if favorito:
            if not conn.execute("SELECT id FROM temporadas WHERE id = ?", (temporada_id,)).fetchone():
                raise ValueError("La entrada ya no existe.")
            conn.execute(
                "INSERT OR IGNORE INTO musica_favoritos (temporada_id, tipo, titulo, creado_en) VALUES (?, ?, ?, ?)",
                (temporada_id, tipo, titulo, datetime.utcnow().isoformat()),
            )
        else:
            conn.execute(
                "DELETE FROM musica_favoritos WHERE temporada_id = ? AND tipo = ? AND titulo = ?",
                (temporada_id, tipo, titulo),
            )


# ---- MyAnimeList y emisiones ----
def elementos_para_mal(tipo_obra):
    """Lo que se sincroniza con MAL: cada temporada y cada obra sin formularios (de esas solo se conoce el estado).
    Solo se leen los campos públicos (estado y progreso): puntuaciones, notas y demás datos privados no salen de aquí."""
    with get_connection() as conn:
        items = []
        for t in conn.execute(
            "SELECT t.id, t.obra_id, t.nombre, t.progreso, t.episodios, t.episodios_vistos, t.tomos, t.tomos_leidos, "
            "t.mal_id, t.actualizado_en, t.anio_publicacion, t.reviendo, t.veces_revisto, t.estado_emision, o.nombre AS obra_nombre FROM temporadas t JOIN obras o ON o.id = t.obra_id "
            "WHERE o.tipo_obra = ? ORDER BY o.orden ASC, o.creado_en ASC, t.rowid ASC", (tipo_obra,)
        ).fetchall():
            items.append({"clase": "temporada", "id": t["id"], "obra_id": t["obra_id"], "nombre": t["nombre"] or t["obra_nombre"],
                          "obra_nombre": t["obra_nombre"], "progreso": t["progreso"], "episodios": t["episodios"],
                          "episodios_vistos": int(t["episodios_vistos"] or 0), "tomos": t["tomos"],
                          "tomos_leidos": int(t["tomos_leidos"] or 0), "mal_id": t["mal_id"], "actualizado_en": t["actualizado_en"] or "",
                          "anio": t["anio_publicacion"] or "", "reviendo": bool(t["reviendo"]) and t["progreso"] in ("Viendo", "En pausa"),
                          "veces_revisto": int(t["veces_revisto"] or 0), "estado_emision": t["estado_emision"] or ""})
        for o in conn.execute(
            "SELECT id, nombre, progreso_base, mal_id, creado_en FROM obras WHERE tipo_obra = ? "
            "AND id NOT IN (SELECT obra_id FROM temporadas) ORDER BY orden ASC", (tipo_obra,)
        ).fetchall():
            items.append({"clase": "obra", "id": o["id"], "obra_id": o["id"], "nombre": o["nombre"], "obra_nombre": o["nombre"],
                          "progreso": o["progreso_base"], "episodios": "", "episodios_vistos": 0, "tomos": "", "tomos_leidos": 0,
                          "mal_id": o["mal_id"], "actualizado_en": o["creado_en"] or "", "anio": "", "reviendo": False, "veces_revisto": 0, "estado_emision": ""})
        return items


def fijar_mal_id(clase, item_id, mal_id, sobrescribir=False):
    """Guarda el mal_id de una temporada (clase 'temporada') o de una obra sin formularios (clase 'obra'). → True si cambió."""
    tabla = "obras" if clase == "obra" else "temporadas"
    with get_connection() as conn:
        cond = "" if sobrescribir else " AND (mal_id IS NULL OR mal_id = 0)"
        cur = conn.execute(f"UPDATE {tabla} SET mal_id = ? WHERE id = ?{cond}", (int(mal_id), item_id))
        return cur.rowcount > 0


def aplicar_estado_mal(clase, item_id, progreso, vistos=None, tomos_leidos=None, fecha=None, reviendo=None, veces=None):
    """MAL → AniMag: cambia SOLO el estado y el progreso (episodios / tomos). `fecha` (UTC, ISO) pasa a ser actualizado_en para que
    la siguiente sincronización vea ambos lados al día. Lo demás (puntuación, notas, personajes…) no se toca."""
    fecha = fecha or datetime.utcnow().isoformat()
    with get_connection() as conn:
        if clase == "obra":
            conn.execute("UPDATE obras SET progreso_base = ? WHERE id = ?", (progreso, item_id))
            return
        previa = conn.execute("SELECT progreso, completado_en, reviendo, veces_revisto FROM temporadas WHERE id = ?", (item_id,)).fetchone()
        if not previa:
            return
        rev = bool(reviendo if reviendo is not None else previa["reviendo"]) and progreso in ("Viendo", "En pausa")
        nveces = max(int(veces) if veces is not None else int(previa["veces_revisto"] or 0), 1 if rev else 0)
        if progreso != "Completado":
            completado_en = ""
        elif previa["progreso"] == "Completado":
            completado_en = previa["completado_en"] or fecha
        else:
            completado_en = fecha
        conn.execute(
            "UPDATE temporadas SET progreso = ?, episodios_vistos = COALESCE(?, episodios_vistos), "
            "tomos_leidos = COALESCE(?, tomos_leidos), completado_en = ?, actualizado_en = ?, reviendo = ?, veces_revisto = ? WHERE id = ?",
            (progreso, vistos, tomos_leidos, completado_en, fecha, 1 if rev else 0, nveces, item_id),
        )


_COLUMNAS_COMPLETABLES = {"creador", "estudio", "genero", "sinopsis", "portada", "duracion", "temporada_emision", "dia_emision",
                          "fecha_inicio_emision", "openings", "endings", "temas_extra"}


def completar_temporada(temporada_id, campos: dict) -> list:
    """Rellena SOLO los campos que siguen vacíos (nunca pisa lo que tú escribiste) y sin tocar `actualizado_en`, para que una entrada
    completada en segundo plano no parezca «más reciente» que MAL. `openings`/`endings`/`temas_extra` son listas/dict (se guardan como JSON).
    → nombres de los campos que se rellenaron."""
    hechos = []
    with get_connection() as conn:
        fila = conn.execute("SELECT * FROM temporadas WHERE id = ?", (temporada_id,)).fetchone()
        if not fila:
            return hechos
        for campo, valor in campos.items():
            if campo not in _COLUMNAS_COMPLETABLES or valor in (None, "", [], {}):
                continue
            actual = (fila[campo] or "")
            if str(actual).strip() not in ("", "[]", "{}"):
                continue
            guardado = json.dumps(valor, ensure_ascii=False) if isinstance(valor, (list, dict)) else str(valor)
            conn.execute(f"UPDATE temporadas SET {campo} = ? WHERE id = ?", (guardado, temporada_id))
            hechos.append(campo)
    return hechos


def reemplazar_sinopsis(temporada_id, original: str, nueva: str) -> bool:
    """Cambia la sinopsis por su traducción solo si sigue siendo el texto original importado (si la editaste, no se toca)."""
    with get_connection() as conn:
        cur = conn.execute("UPDATE temporadas SET sinopsis = ? WHERE id = ? AND sinopsis = ?", (nueva, temporada_id, original))
        return cur.rowcount > 0


def crear_desde_mal(tipo_obra, nombre, progreso, mal_id, datos=None, fecha=None, obra_id=None, nombre_obra=None):
    """Entrada que existe en MAL y no en AniMag: se crea con todos los campos privados vacíos. → id de la temporada.
    Con `obra_id` entra como una temporada más de esa obra (franquicia ya existente); si no, se crea una obra nueva llamada `nombre_obra`
    (por defecto, `nombre`)."""
    datos = {k: v for k, v in (datos or {}).items() if v not in (None, "")}
    fecha = fecha or datetime.utcnow().isoformat()
    with get_connection() as conn:
        if not obra_id:
            nombre_obra = nombre_obra or nombre
            obra = conn.execute("SELECT id FROM obras WHERE tipo_obra = ? AND LOWER(nombre) = LOWER(?)", (tipo_obra, nombre_obra)).fetchone()
            obra_id = obra["id"] if obra else _guardar_obra(conn, {"tipo_obra": tipo_obra, "nombre": nombre_obra, "progreso_base": progreso})
        t = _guardar_temporada(conn, obra_id, {**datos, "nombre": nombre, "progreso": progreso, "mal_id": mal_id,
                                               "actualizado_en": fecha}, conservar_fecha=True)
        return t["id"], obra_id


def temporadas_en_emision():
    """Temporadas de anime marcadas «En emisión»."""
    with get_connection() as conn:
        filas = conn.execute(
            "SELECT t.id, t.obra_id, t.nombre, o.nombre AS obra_nombre, t.episodios, t.episodios_vistos, t.progreso, t.mal_id "
            "FROM temporadas t JOIN obras o ON o.id = t.obra_id "
            "WHERE LOWER(o.tipo_obra) = 'anime' AND LOWER(t.estado_emision) LIKE 'en emisi%' ORDER BY o.orden, t.rowid"
        ).fetchall()
        return [dict(f) for f in filas]


def importar_copia(origen):
    """Restaura una copia de seguridad en UNA sola conexión y transacción: o entra entera o no cambia nada.
    `origen` es un iterable de pares (clave, valor) —lo que produce `leer_copia`—:
    ('obras', None) al empezar la lista de obras, ('obra', dict) por cada una y ('musica_favoritos', lista).
    Al ser perezoso, una copia de cientos de MB se procesa obra a obra sin cargarla entera en memoria."""
    with get_connection() as conn:
        conn.execute("DELETE FROM temporadas")
        conn.execute("DELETE FROM obras")
        hay_obras, n, favoritos = False, 0, []
        for clave, valor in origen:
            if clave == "obras":
                hay_obras = True
            elif clave == "musica_favoritos" and isinstance(valor, list):
                favoritos = valor
            elif clave == "obra" and isinstance(valor, dict):
                n += 1
                obra_id = _guardar_obra(conn, {
                    "id": valor.get("id"),
                    "tipo_obra": valor.get("tipo_obra", "anime"),
                    "nombre": valor.get("nombre", "Sin título"),
                    "progreso_base": valor.get("progreso_base", "Pendiente"),
                    "creado_en": valor.get("creado_en"),
                    "orden": valor.get("orden") if isinstance(valor.get("orden"), int) else n,  # copias antiguas: el orden del archivo
                    "mal_id": valor.get("mal_id"),
                }, permitir_repetida=True)
                es_manga = valor.get("tipo_obra") == "manga"
                for t in valor.get("temporadas") or []:
                    if not isinstance(t, dict):
                        continue
                    if es_manga and "tomos" not in t and t.get("duracion"):
                        t = {**t, "tomos": t["duracion"]}  # copias antiguas: el total de tomos iba en «duracion»
                    _guardar_temporada(conn, obra_id, t, conservar_fecha=True)
        if not hay_obras:
            raise ValueError("Formato de copia de seguridad inválido.")  # la transacción se revierte: no se pierde nada
        # los favoritos de música viajan en la copia (borrar las entradas arriba los había eliminado)
        for f in favoritos:
            try:
                tipo = str(f.get("tipo") or "").upper()
                titulo = str(f.get("titulo") or "").strip()
                if tipo in ("OP", "ED") and titulo and conn.execute(
                        "SELECT 1 FROM temporadas WHERE id = ?", (f.get("temporada_id"),)).fetchone():
                    conn.execute(
                        "INSERT OR IGNORE INTO musica_favoritos (temporada_id, tipo, titulo, creado_en) VALUES (?, ?, ?, ?)",
                        (f["temporada_id"], tipo, titulo, datetime.utcnow().isoformat()),
                    )
            except (AttributeError, KeyError):
                continue
    return n


def importar_json(data):
    """Copia ya cargada en memoria (formato antiguo / pruebas)."""
    if not isinstance(data, dict) or not isinstance(data.get("obras"), list):
        raise ValueError("Formato de copia de seguridad inválido.")

    def pares():
        yield "obras", None
        for o in data["obras"]:
            yield "obra", o
        yield "musica_favoritos", data.get("musica_favoritos") or []

    return importar_copia(pares())
