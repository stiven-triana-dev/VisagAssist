import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

MAXIMO_CARACTERES = 1200
ENCABEZADO_SECCION = re.compile(r"^##\s+(.+?)\s*$")


@dataclass(frozen=True)
class Fragmento:
    documento: str
    orden: int
    titulo: str
    seccion: str
    enlace: str
    texto: str

    @property
    def huella(self) -> str:
        contenido = f"{self.titulo}\n{self.seccion}\n{self.enlace}\n{self.texto}"
        return hashlib.sha256(contenido.encode("utf-8")).hexdigest()

    def para_vectorizar(self) -> str:
        return f"{self.titulo}. {self.seccion}.\n{self.texto}"


class DocumentoInvalido(ValueError):
    pass


def _leer_cabecera(texto: str, nombre: str) -> tuple[dict[str, str], str]:
    lineas = texto.replace("\r\n", "\n").split("\n")
    if not lineas or lineas[0].strip() != "---":
        raise DocumentoInvalido(f"{nombre}: falta la cabecera entre líneas ---")
    try:
        fin = lineas.index("---", 1)
    except ValueError as error:
        raise DocumentoInvalido(f"{nombre}: la cabecera no se cierra con ---") from error
    datos: dict[str, str] = {}
    for linea in lineas[1:fin]:
        if not linea.strip():
            continue
        clave, separador, valor = linea.partition(":")
        if not separador:
            raise DocumentoInvalido(f"{nombre}: línea de cabecera sin «:»: {linea!r}")
        datos[clave.strip()] = valor.strip()
    for clave in ("titulo", "enlace"):
        if not datos.get(clave):
            raise DocumentoInvalido(f"{nombre}: falta «{clave}» en la cabecera")
    return datos, "\n".join(lineas[fin + 1 :])


def _partir_largo(texto: str) -> list[str]:
    if len(texto) <= MAXIMO_CARACTERES:
        return [texto]
    partes: list[str] = []
    actual = ""
    for parrafo in re.split(r"\n\s*\n", texto):
        candidato = f"{actual}\n\n{parrafo}".strip() if actual else parrafo.strip()
        if actual and len(candidato) > MAXIMO_CARACTERES:
            partes.append(actual)
            actual = parrafo.strip()
        else:
            actual = candidato
    if actual:
        partes.append(actual)
    return partes


def partir_documento(texto: str, nombre: str) -> list[Fragmento]:
    cabecera, cuerpo = _leer_cabecera(texto, nombre)
    secciones: list[tuple[str, list[str]]] = []
    for linea in cuerpo.split("\n"):
        encabezado = ENCABEZADO_SECCION.match(linea)
        if encabezado:
            secciones.append((encabezado.group(1), []))
        elif secciones:
            secciones[-1][1].append(linea)
        elif linea.strip():
            raise DocumentoInvalido(f"{nombre}: hay texto antes de la primera sección ##")
    fragmentos: list[Fragmento] = []
    for seccion, lineas in secciones:
        contenido = "\n".join(lineas).strip()
        if not contenido:
            continue
        for parte in _partir_largo(contenido):
            fragmentos.append(
                Fragmento(
                    documento=nombre,
                    orden=len(fragmentos),
                    titulo=cabecera["titulo"],
                    seccion=seccion,
                    enlace=cabecera["enlace"],
                    texto=parte,
                )
            )
    if not fragmentos:
        raise DocumentoInvalido(f"{nombre}: no tiene secciones con contenido")
    return fragmentos


def leer_carpeta(carpeta: Path) -> list[Fragmento]:
    if not carpeta.is_dir():
        raise DocumentoInvalido(f"No existe la carpeta de conocimiento: {carpeta}")
    fragmentos: list[Fragmento] = []
    for archivo in sorted(carpeta.glob("*.md")):
        fragmentos.extend(partir_documento(archivo.read_text(encoding="utf-8"), archivo.stem))
    return fragmentos
