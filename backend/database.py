import sqlite3
import json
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


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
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
        }
        for columna, definicion in nuevas.items():
            if columna not in existentes:
                conn.execute(f"ALTER TABLE temporadas ADD COLUMN {columna} {definicion}")
                if columna == "completado_en":
                    # lo ya completado conserva como fecha la de su último guardado (lo mejor que se sabe)
                    conn.execute("UPDATE temporadas SET completado_en = actualizado_en WHERE progreso = 'Completado'")
                if columna == "tomos":
                    # hasta ahora el total de tomos de un manga se guardaba en «duracion»: se copia una sola vez
                    conn.execute(
                        "UPDATE temporadas SET tomos = duracion WHERE duracion != '' "
                        "AND obra_id IN (SELECT id FROM obras WHERE tipo_obra = 'manga')"
                    )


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
    return d


def obtener_obras(tipo_obra=None):
    with get_connection() as conn:
        if tipo_obra:
            obras_rows = conn.execute(
                "SELECT * FROM obras WHERE tipo_obra = ? ORDER BY creado_en ASC",
                (tipo_obra,),
            ).fetchall()
        else:
            obras_rows = conn.execute(
                "SELECT * FROM obras ORDER BY creado_en ASC"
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


def guardar_obra(datos):
    nombre = str(datos.get("nombre", "")).strip()
    if not nombre:
        raise ValueError("La obra necesita un nombre.")
    tipo_obra = datos.get("tipo_obra", "anime")
    progreso_base = datos.get("progreso_base", "Pendiente")
    obra_id = datos.get("id")

    with get_connection() as conn:
        repetida = conn.execute(
            "SELECT id FROM obras WHERE tipo_obra = ? AND LOWER(nombre) = LOWER(?) AND id != ?",
            (tipo_obra, nombre, obra_id or ""),
        ).fetchone()
        if repetida:
            raise ValueError(f"«{nombre}» ya está en tu biblioteca.")

        existe = obra_id and conn.execute("SELECT id FROM obras WHERE id = ?", (obra_id,)).fetchone()
        if existe:
            conn.execute("UPDATE obras SET nombre = ? WHERE id = ?", (nombre, obra_id))
        else:
            obra_id = obra_id or _nuevo_id()
            conn.execute(
                "INSERT INTO obras (id, tipo_obra, nombre, progreso_base, creado_en) VALUES (?, ?, ?, ?, ?)",
                (obra_id, tipo_obra, nombre, progreso_base, datetime.utcnow().isoformat()),
            )
    return obtener_obra(obra_id)


def eliminar_obra(obra_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM obras WHERE id = ?", (obra_id,))


def guardar_temporada(obra_id, datos, conservar_fecha=False):
    # conservar_fecha: al importar una copia se respeta la fecha que traía cada entrada
    with get_connection() as conn:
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
        )

        if previa:
            conn.execute(
                """
                UPDATE temporadas SET
                    obra_id=?, nombre=?, creador=?, estudio=?, genero=?, tipo=?,
                    temporada=?, episodios=?, episodios_vistos=?, duracion=?, estado_emision=?,
                    temporada_emision=?, dia_emision=?, fecha_inicio_emision=?, anio_publicacion=?,
                    sinopsis=?, progreso=?, plataformas=?, atributos=?, personajes=?, openings=?,
                    endings=?, momentos=?, portada=?, estrellas=?, editorial_espana=?, actualizado_en=?, tomos=?, tomos_leidos=?, temas_extra=?, completado_en=?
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
                    endings, momentos, portada, estrellas, editorial_espana, actualizado_en, tomos, tomos_leidos, temas_extra, completado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (temp_id, *campos),
            )

        fila = conn.execute("SELECT * FROM temporadas WHERE id = ?", (temp_id,)).fetchone()
        return _fila_a_temporada(fila)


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


def importar_json(data):
    if not isinstance(data, dict) or not isinstance(data.get("obras"), list):
        raise ValueError("Formato de copia de seguridad inválido.")

    with get_connection() as conn:
        conn.execute("DELETE FROM temporadas")
        conn.execute("DELETE FROM obras")

    for o in data["obras"]:
        obra_guardada = guardar_obra(
            {
                "id": o.get("id"),
                "tipo_obra": o.get("tipo_obra", "anime"),
                "nombre": o.get("nombre", "Sin título"),
                "progreso_base": o.get("progreso_base", "Pendiente"),
            }
        )
        for t in o.get("temporadas", []):
            if obra_guardada["tipo_obra"] == "manga" and "tomos" not in t and t.get("duracion"):
                t = {**t, "tomos": t["duracion"]}  # copias antiguas: el total de tomos iba en «duracion»
            guardar_temporada(obra_guardada["id"], t, conservar_fecha=True)

    # los favoritos de música viajan en la copia (borrar las entradas arriba los había eliminado)
    for f in data.get("musica_favoritos") or []:
        try:
            marcar_favorito_musica(f.get("temporada_id"), f.get("tipo"), f.get("titulo"), True)
        except (ValueError, AttributeError):
            pass