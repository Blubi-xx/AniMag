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
                duracion TEXT DEFAULT '',
                estado_emision TEXT DEFAULT '',
                temporada_emision TEXT DEFAULT '',
                dia_emision TEXT DEFAULT '',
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
                FOREIGN KEY (obra_id) REFERENCES obras(id) ON DELETE CASCADE
            );
            """
        )


def _nuevo_id():
    return uuid.uuid4().hex[:12]


def _fila_a_temporada(row):
    d = dict(row)
    d["plataformas"] = json.loads(d["plataformas"] or "[]")
    d["atributos"] = {**ATRIBUTOS_DEFECTO, **json.loads(d["atributos"] or "{}")}
    d["personajes"] = json.loads(d["personajes"] or "[]")
    d["openings"] = json.loads(d["openings"] or "[]")
    d["endings"] = json.loads(d["endings"] or "[]")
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

        resultado = []
        for o_row in obras_rows:
            obra = dict(o_row)
            temps_rows = conn.execute(
                "SELECT * FROM temporadas WHERE obra_id = ? ORDER BY rowid ASC",
                (obra["id"],),
            ).fetchall()
            obra["temporadas"] = [_fila_a_temporada(t) for t in temps_rows]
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


def guardar_temporada(obra_id, datos):
    with get_connection() as conn:
        obra = conn.execute("SELECT id FROM obras WHERE id = ?", (obra_id,)).fetchone()
        if not obra:
            raise ValueError("La obra ya no existe.")

        temp_id = datos.get("id")
        existe = temp_id and conn.execute("SELECT id FROM temporadas WHERE id = ?", (temp_id,)).fetchone()

        campos = (
            obra_id,
            datos.get("nombre", ""),
            datos.get("creador", ""),
            datos.get("estudio", ""),
            datos.get("genero", ""),
            datos.get("tipo", ""),
            datos.get("temporada", ""),
            str(datos.get("episodios", "")),
            str(datos.get("duracion", "")),
            datos.get("estado_emision", ""),
            datos.get("temporada_emision", ""),
            datos.get("dia_emision", ""),
            datos.get("sinopsis", ""),
            datos.get("progreso", "Pendiente"),
            json.dumps(datos.get("plataformas", []), ensure_ascii=False),
            json.dumps({**ATRIBUTOS_DEFECTO, **datos.get("atributos", {})}, ensure_ascii=False),
            json.dumps(datos.get("personajes", []), ensure_ascii=False),
            json.dumps(datos.get("openings", []), ensure_ascii=False),
            json.dumps(datos.get("endings", []), ensure_ascii=False),
            datos.get("momentos", ""),
            datos.get("portada", ""),
            float(datos.get("estrellas", 0) or 0),
        )

        if existe:
            conn.execute(
                """
                UPDATE temporadas SET
                    obra_id=?, nombre=?, creador=?, estudio=?, genero=?, tipo=?,
                    temporada=?, episodios=?, duracion=?, estado_emision=?,
                    temporada_emision=?, dia_emision=?, sinopsis=?, progreso=?,
                    plataformas=?, atributos=?, personajes=?, openings=?, endings=?,
                    momentos=?, portada=?, estrellas=?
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
                    temporada, episodios, duracion, estado_emision,
                    temporada_emision, dia_emision, sinopsis, progreso,
                    plataformas, atributos, personajes, openings, endings,
                    momentos, portada, estrellas
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (temp_id, *campos),
            )

        fila = conn.execute("SELECT * FROM temporadas WHERE id = ?", (temp_id,)).fetchone()
        return _fila_a_temporada(fila)


def eliminar_temporada(temporada_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM temporadas WHERE id = ?", (temporada_id,))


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
            guardar_temporada(obra_guardada["id"], t)


if __name__ == "__main__":
    init_db()
    print(f"Base de datos creada correctamente en: {DB_PATH}")