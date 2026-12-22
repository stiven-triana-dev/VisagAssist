import re
import unicodedata
from urllib.parse import urlsplit

from visagassist.agente import INSTRUCCIONES_BASE, INSTRUCCIONES_ROL
from visagassist.herramientas.productos import URL_TIENDA

MENSAJE_FILTRADO = "No puedo compartir esa información. ¿Te ayudo con algo de la tienda?"
_CATEGORIAS_INVISIBLES = {"Cc", "Cf", "Co", "Cs", "Cn"}
_PATRON_CLAVE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")
_LARGO_MINIMO_FRAGMENTO = 30
_ENLACE_CON_TEXTO = re.compile(r"\[([^\]\n]*)\]\(([^)\s]*)\)")
_ENLACE_SUELTO = re.compile(r"https?:[/\\]{2}[^\s<>()\[\]]+", re.IGNORECASE)
_DOMINIO_TIENDA = urlsplit(URL_TIENDA).hostname
ENLACE_RETIRADO = "(enlace retirado)"


def limpiar_mensaje(texto: str) -> str:
    normalizado = unicodedata.normalize("NFKC", texto)
    visibles = "".join(
        c if unicodedata.category(c) not in _CATEGORIAS_INVISIBLES else " " for c in normalizado
    )
    return " ".join(visibles.split())


def _normalizar(texto: str) -> str:
    return " ".join(texto.lower().split())


def _fragmentos_secretos() -> list[str]:
    instrucciones = "\n".join([INSTRUCCIONES_BASE, *INSTRUCCIONES_ROL.values()])
    partes = re.split(r"[.\n:]", instrucciones)
    return [_normalizar(p) for p in partes if len(_normalizar(p)) >= _LARGO_MINIMO_FRAGMENTO]


_FRAGMENTOS = _fragmentos_secretos()


def revela_instrucciones(texto: str) -> bool:
    normalizado = _normalizar(texto)
    return any(fragmento in normalizado for fragmento in _FRAGMENTOS)


def _es_de_la_tienda(enlace: str) -> bool:
    if "\\" in enlace:
        return False
    if enlace.startswith("/"):
        return not enlace.startswith("//")
    try:
        partes = urlsplit(enlace.rstrip(".,;:!?*"))
    except ValueError:
        return False
    return partes.scheme == "https" and partes.netloc.lower() == _DOMINIO_TIENDA


def quitar_enlaces_ajenos(texto: str) -> str:
    sin_textos = _ENLACE_CON_TEXTO.sub(
        lambda e: e.group(0) if _es_de_la_tienda(e.group(2)) else e.group(1), texto
    )
    return _ENLACE_SUELTO.sub(
        lambda e: e.group(0) if _es_de_la_tienda(e.group(0)) else ENLACE_RETIRADO, sin_textos
    )


def filtrar_respuesta(texto: str) -> tuple[str, bool]:
    if revela_instrucciones(texto) or _PATRON_CLAVE.search(texto):
        return MENSAJE_FILTRADO, True
    return quitar_enlaces_ajenos(texto), False
