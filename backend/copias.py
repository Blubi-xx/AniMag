"""Copias de seguridad de AniMag grandes (decenas o cientos de MB con las portadas en base64).

- `leer_copia(f)`: lee el .json por trozos y entrega las obras de una en una (sin cargar el archivo entero en memoria).
- `exportar_trozos(...)`: genera el .json por trozos, una obra cada vez (sin construir antes los 70 MB de golpe).
"""
import base64
import codecs
import json
import re
from pathlib import Path

import database as db

_DEC = json.JSONDecoder()
_BLANCOS = " \t\r\n"
RE_NOMBRE_PORTADA = re.compile(r"^[A-Za-z0-9_-]+\.(?:jpe?g|png|webp|gif)$", re.I)
FORMATO_INVALIDO = "Formato de copia de seguridad inválido."


def leer_copia(f, trozo: int = 1 << 20):
    """Recorre un .json de copia ({"version", "obras": [...], "musica_favoritos": [...]}) sin cargarlo entero.
    Entrega ('obras', None) al abrir la lista de obras, ('obra', dict) por cada obra y ('musica_favoritos', lista).
    Acepta las claves en cualquier orden y se salta las que no conoce. ValueError si el archivo no es una copia válida."""
    decodificador = codecs.getincrementaldecoder("utf-8")(errors="replace")
    estado = {"buf": "", "pos": 0, "fin": False, "trozo": trozo}

    def rellenar() -> bool:
        if estado["fin"]:
            return False
        crudo = f.read(estado["trozo"])
        if not crudo:
            estado["fin"] = True
            estado["buf"] = estado["buf"][estado["pos"]:] + decodificador.decode(b"", final=True)
            estado["pos"] = 0
            return False
        # lo ya consumido se descarta: la memoria no crece con el tamaño del archivo
        estado["buf"] = estado["buf"][estado["pos"]:] + decodificador.decode(crudo)
        estado["pos"] = 0
        return True

    def saltar_blancos() -> bool:
        while True:
            buf, pos = estado["buf"], estado["pos"]
            while pos < len(buf) and buf[pos] in _BLANCOS:
                pos += 1
            estado["pos"] = pos
            if pos < len(buf):
                return True
            if not rellenar():
                return False

    def siguiente() -> str:
        if not saltar_blancos():
            raise ValueError(FORMATO_INVALIDO)
        return estado["buf"][estado["pos"]]

    def valor():
        """Un valor JSON completo desde la posición actual, pidiendo más archivo si está cortado."""
        while True:
            try:
                v, fin = _DEC.raw_decode(estado["buf"], estado["pos"])
                if fin == len(estado["buf"]) and not estado["fin"] and isinstance(v, (int, float)):
                    if rellenar():  # un número pegado al final del trozo podría seguir
                        continue
                estado["pos"] = fin
                return v
            except json.JSONDecodeError:
                estado["trozo"] = min(estado["trozo"] * 2, 32 << 20)  # un valor grande: trozos mayores
                if not rellenar():
                    raise ValueError("El archivo no es un JSON válido (¿está incompleto o dañado?).")

    if siguiente() != "{":
        raise ValueError(FORMATO_INVALIDO)
    estado["pos"] += 1
    while True:
        c = siguiente()
        if c == "}":
            return
        if c == ",":
            estado["pos"] += 1
            continue
        clave = valor()
        if not isinstance(clave, str) or siguiente() != ":":
            raise ValueError(FORMATO_INVALIDO)
        estado["pos"] += 1
        c = siguiente()
        if clave == "obras" and c == "[":
            estado["pos"] += 1
            yield "obras", None
            while True:
                c = siguiente()
                if c == "]":
                    estado["pos"] += 1
                    break
                if c == ",":
                    estado["pos"] += 1
                    continue
                yield "obra", valor()
        elif clave == "musica_favoritos":
            yield "musica_favoritos", valor()
        else:
            valor()


def restaurar_portadas_obra(obra: dict, uploads: Path):
    """Vuelve a escribir en uploads/ las imágenes (base64) que viajan dentro de las temporadas de una obra."""
    if not isinstance(obra, dict):
        return
    for t in obra.get("temporadas") or []:
        if not isinstance(t, dict):
            continue
        imagen = t.pop("portada_archivo", None)
        if not isinstance(imagen, dict):
            continue
        nombre = str(imagen.get("nombre") or "")
        if not RE_NOMBRE_PORTADA.match(nombre):  # solo nombres simples: nada de rutas
            continue
        try:
            datos = base64.b64decode(imagen.get("base64") or "", validate=True)
        except (ValueError, TypeError):
            continue
        if datos:
            (uploads / nombre).write_bytes(datos)
            t["portada"] = f"/uploads/{nombre}"


def con_portadas(origen, uploads: Path):
    """Pasa por las portadas de cada obra mientras se importa (cada imagen se escribe y su base64 se descarta al momento)."""
    for clave, valor in origen:
        if clave == "obra":
            restaurar_portadas_obra(valor, uploads)
        yield clave, valor


def importar_archivo(f, uploads: Path) -> int:
    """Importa una copia desde un archivo abierto en binario. → número de obras."""
    return db.importar_copia(con_portadas(leer_copia(f), uploads))


def exportar_trozos(uploads: Path):
    """La copia completa como trozos de bytes: cada portada local viaja en base64 dentro de su entrada. Una obra cada vez."""
    obras = db.obtener_obras()
    yield b'{"version": 2, "obras": ['
    for i, obra in enumerate(obras):
        for t in obra["temporadas"]:
            portada = t.get("portada") or ""
            if not portada.startswith("/uploads/"):
                continue
            nombre = portada.rsplit("/", 1)[-1]
            archivo = uploads / nombre
            if RE_NOMBRE_PORTADA.match(nombre) and archivo.is_file():
                t["portada_archivo"] = {"nombre": nombre, "base64": base64.b64encode(archivo.read_bytes()).decode("ascii")}
        yield (b"," if i else b"") + json.dumps(obra, ensure_ascii=False).encode("utf-8")
    yield b'], "musica_favoritos": ' + json.dumps(db.obtener_favoritos_musica(), ensure_ascii=False).encode("utf-8") + b"}"
