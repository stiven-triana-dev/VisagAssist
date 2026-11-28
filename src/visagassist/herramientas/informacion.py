import logging
import re
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from visagassist.embeddings import ClienteEmbeddings, ErrorEmbeddings

registro_log = logging.getLogger(__name__)

LIMITE = 4
CANDIDATOS = 20
UMBRAL_SIMILITUD = 0.65
CONSTANTE_RRF = 60
PALABRA = re.compile(r"[0-9a-záéíóúüñ]{3,}", re.IGNORECASE)


class ArgumentosInformacion(BaseModel):
    pregunta: str = Field(
        min_length=3,
        max_length=300,
        description="La duda de la persona en sus palabras, por ejemplo: «¿cómo mido mi talla "
        "de zapatos?» o «¿puedo pagar contraentrega?».",
    )


class InformacionTienda(BaseModel):
    documento: str
    seccion: str
    texto: str
    enlace: str


def consulta_palabras(pregunta: str) -> str:
    palabras = dict.fromkeys(p.lower() for p in PALABRA.findall(pregunta))
    return " | ".join(palabras)


SQL_HIBRIDA = """
WITH por_significado AS (
    SELECT id,
           row_number() OVER (ORDER BY vector <=> CAST(:vector AS vector)) AS rango,
           1 - (vector <=> CAST(:vector AS vector)) AS similitud
    FROM fragmentos
    ORDER BY vector <=> CAST(:vector AS vector)
    LIMIT :candidatos
),
por_palabras AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(busqueda, consulta) DESC) AS rango
    FROM fragmentos, to_tsquery('spanish', :palabras) AS consulta
    WHERE :palabras <> '' AND busqueda @@ consulta
    ORDER BY ts_rank_cd(busqueda, consulta) DESC
    LIMIT :candidatos
)
SELECT f.titulo, f.seccion, f.texto, f.enlace,
       s.similitud,
       p.rango IS NOT NULL AS por_palabras,
       COALESCE(1.0 / (:rrf + s.rango), 0)
         + COALESCE(1.0 / (:rrf + p.rango), 0) AS puntaje
FROM fragmentos f
LEFT JOIN por_significado s ON s.id = f.id
LEFT JOIN por_palabras p ON p.id = f.id
WHERE s.id IS NOT NULL OR p.id IS NOT NULL
ORDER BY puntaje DESC
"""

SQL_SOLO_PALABRAS = """
SELECT f.titulo, f.seccion, f.texto, f.enlace
FROM fragmentos f, to_tsquery('spanish', :palabras) AS consulta
WHERE :palabras <> '' AND f.busqueda @@ consulta
ORDER BY ts_rank_cd(f.busqueda, consulta) DESC
LIMIT :limite
"""


class BuscadorConocimiento:
    def __init__(
        self,
        motor: Engine,
        embeddings: ClienteEmbeddings | None,
        *,
        limite: int = LIMITE,
        umbral: float = UMBRAL_SIMILITUD,
    ) -> None:
        self._motor = motor
        self._embeddings = embeddings
        self._limite = limite
        self._umbral = umbral

    def buscar(self, pregunta: str) -> list[InformacionTienda]:
        palabras = consulta_palabras(pregunta)
        vector = self._vector(pregunta)
        try:
            with self._motor.connect() as conexion:
                if vector is None:
                    filas: Any = conexion.execute(
                        text(SQL_SOLO_PALABRAS), {"palabras": palabras, "limite": self._limite}
                    ).all()
                    return [self._informacion(f) for f in filas]
                filas = conexion.execute(
                    text(SQL_HIBRIDA),
                    {
                        "vector": vector,
                        "palabras": palabras,
                        "candidatos": CANDIDATOS,
                        "rrf": CONSTANTE_RRF,
                    },
                ).all()
        except DBAPIError as error:
            registro_log.warning("No se pudo buscar en el conocimiento: %s", error.orig)
            raise LookupError("La información de la tienda no está disponible ahora.") from error
        relevantes = [f for f in filas if f.por_palabras or (f.similitud or 0) >= self._umbral]
        return [self._informacion(f) for f in relevantes[: self._limite]]

    def _vector(self, pregunta: str) -> str | None:
        if self._embeddings is None:
            return None
        try:
            valores = self._embeddings.vectorizar([pregunta], "consulta")[0]
        except ErrorEmbeddings as error:
            registro_log.warning("Sin embeddings, se busca solo por palabras: %s", error)
            return None
        return "[" + ",".join(repr(float(x)) for x in valores) + "]"

    @staticmethod
    def _informacion(fila: Any) -> InformacionTienda:
        return InformacionTienda(
            documento=fila.titulo, seccion=fila.seccion, texto=fila.texto, enlace=fila.enlace
        )


_buscador: BuscadorConocimiento | None = None


def usar_buscador(buscador: BuscadorConocimiento | None) -> None:
    global _buscador
    _buscador = buscador


def obtener_buscador() -> BuscadorConocimiento:
    global _buscador
    if _buscador is None:
        from visagassist.config import obtener_configuracion
        from visagassist.embeddings import EmbeddingsGemini
        from visagassist.historial import motor_asistente

        configuracion = obtener_configuracion()
        try:
            motor = motor_asistente()
        except RuntimeError as error:
            raise LookupError("La información de la tienda no está disponible ahora.") from error
        clave = configuracion.gemini_api_key
        embeddings = (
            EmbeddingsGemini(clave.get_secret_value(), configuracion.modelo_embeddings)
            if clave
            else None
        )
        _buscador = BuscadorConocimiento(motor, embeddings)
    return _buscador


def buscar_informacion_tienda(args: ArgumentosInformacion) -> list[InformacionTienda]:
    encontrados = obtener_buscador().buscar(args.pregunta)
    if not encontrados:
        raise LookupError(
            "No encontré ese dato en la información de la tienda. No lo inventes: dile a la "
            "persona que no lo tienes y que puede preguntar por WhatsApp."
        )
    return encontrados
