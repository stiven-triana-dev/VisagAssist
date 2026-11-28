import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, text

from visagassist.config import obtener_configuracion
from visagassist.conocimiento import Fragmento, leer_carpeta
from visagassist.embeddings import ClienteEmbeddings, EmbeddingsGemini

registro_log = logging.getLogger(__name__)

CARPETA_POR_DEFECTO = Path("conocimiento")


@dataclass(frozen=True)
class Resumen:
    nuevos_o_cambiados: int
    sin_cambios: int
    borrados: int


def vector_sql(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def sincronizar(motor: Engine, fragmentos: list[Fragmento], cliente: ClienteEmbeddings) -> Resumen:
    with motor.begin() as conexion:
        existentes = {
            (documento, orden): huella
            for documento, orden, huella in conexion.execute(
                text("SELECT documento, orden, huella FROM fragmentos")
            )
        }
        actuales = {(f.documento, f.orden) for f in fragmentos}
        pendientes = [f for f in fragmentos if existentes.get((f.documento, f.orden)) != f.huella]
        vectores = cliente.vectorizar([f.para_vectorizar() for f in pendientes], "documento")
        for fragmento, vector in zip(pendientes, vectores, strict=True):
            conexion.execute(
                text(
                    """
                    INSERT INTO fragmentos
                        (documento, orden, titulo, seccion, enlace, texto, huella, vector)
                    VALUES
                        (:documento, :orden, :titulo, :seccion, :enlace, :texto, :huella,
                         CAST(:vector AS vector))
                    ON CONFLICT (documento, orden) DO UPDATE SET
                        titulo = EXCLUDED.titulo,
                        seccion = EXCLUDED.seccion,
                        enlace = EXCLUDED.enlace,
                        texto = EXCLUDED.texto,
                        huella = EXCLUDED.huella,
                        vector = EXCLUDED.vector,
                        actualizado = now()
                    """
                ),
                {
                    "documento": fragmento.documento,
                    "orden": fragmento.orden,
                    "titulo": fragmento.titulo,
                    "seccion": fragmento.seccion,
                    "enlace": fragmento.enlace,
                    "texto": fragmento.texto,
                    "huella": fragmento.huella,
                    "vector": vector_sql(vector),
                },
            )
        sobrantes = [clave for clave in existentes if clave not in actuales]
        for documento, orden in sobrantes:
            conexion.execute(
                text("DELETE FROM fragmentos WHERE documento = :d AND orden = :o"),
                {"d": documento, "o": orden},
            )
    return Resumen(len(pendientes), len(fragmentos) - len(pendientes), len(sobrantes))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    configuracion = obtener_configuracion()
    if configuracion.gemini_api_key is None:
        registro_log.warning("Sin GEMINI_API_KEY: no se cargan los documentos de conocimiento")
        return 0
    from visagassist.historial import motor_asistente

    carpeta = Path(os.environ.get("CARPETA_CONOCIMIENTO", CARPETA_POR_DEFECTO))
    fragmentos = leer_carpeta(carpeta)
    cliente = EmbeddingsGemini(
        configuracion.gemini_api_key.get_secret_value(), configuracion.modelo_embeddings
    )
    try:
        resumen = sincronizar(motor_asistente(), fragmentos, cliente)
    finally:
        cliente.cerrar()
    registro_log.info(
        "Conocimiento: %d fragmentos nuevos o cambiados, %d sin cambios, %d borrados",
        resumen.nuevos_o_cambiados,
        resumen.sin_cambios,
        resumen.borrados,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
