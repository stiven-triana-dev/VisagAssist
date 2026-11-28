import time
from collections.abc import Callable, Sequence
from typing import Literal, Protocol

import httpx

from visagassist.claude import ESTADOS_REINTENTABLES, _espera

URL_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DIMENSIONES = 768
TAMANO_LOTE = 50
TAREAS = {"documento": "RETRIEVAL_DOCUMENT", "consulta": "RETRIEVAL_QUERY"}

Tarea = Literal["documento", "consulta"]


class ErrorEmbeddings(Exception):
    def __init__(self, mensaje: str, estado: int | None = None) -> None:
        super().__init__(mensaje)
        self.estado = estado


class ClienteEmbeddings(Protocol):
    def vectorizar(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]: ...


class EmbeddingsGemini:
    def __init__(
        self,
        clave: str,
        modelo: str = "gemini-embedding-001",
        *,
        transporte: httpx.BaseTransport | None = None,
        dormir: Callable[[float], None] = time.sleep,
        intentos: int = 3,
    ) -> None:
        self._modelo = modelo
        self._dormir = dormir
        self._intentos = intentos
        self._http = httpx.Client(
            headers={"x-goog-api-key": clave, "content-type": "application/json"},
            timeout=60.0,
            transport=transporte,
        )

    def vectorizar(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        vectores: list[list[float]] = []
        for inicio in range(0, len(textos), TAMANO_LOTE):
            vectores.extend(self._lote(textos[inicio : inicio + TAMANO_LOTE], tarea))
        return vectores

    def _lote(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        cuerpo = {
            "requests": [
                {
                    "model": f"models/{self._modelo}",
                    "content": {"parts": [{"text": texto}]},
                    "taskType": TAREAS[tarea],
                    "outputDimensionality": DIMENSIONES,
                }
                for texto in textos
            ]
        }
        url = f"{URL_BASE}/{self._modelo}:batchEmbedContents"
        for intento in range(self._intentos):
            ultimo = intento == self._intentos - 1
            try:
                respuesta = self._http.post(url, json=cuerpo)
            except httpx.TransportError as error:
                if ultimo:
                    raise ErrorEmbeddings(f"Sin conexión con Gemini: {error}") from error
                self._dormir(float(2**intento))
                continue
            if respuesta.status_code == 200:
                return _leer_vectores(respuesta.json(), len(textos))
            if respuesta.status_code in ESTADOS_REINTENTABLES and not ultimo:
                self._dormir(_espera(respuesta, intento))
                continue
            raise ErrorEmbeddings(
                f"Gemini respondió {respuesta.status_code} al vectorizar", respuesta.status_code
            )
        raise AssertionError("inalcanzable")

    def cerrar(self) -> None:
        self._http.close()


def _leer_vectores(datos: object, esperados: int) -> list[list[float]]:
    if not isinstance(datos, dict) or not isinstance(datos.get("embeddings"), list):
        raise ErrorEmbeddings("Gemini devolvió una respuesta sin vectores")
    vectores = [[float(x) for x in e.get("values", [])] for e in datos["embeddings"]]
    if len(vectores) != esperados or any(len(v) != DIMENSIONES for v in vectores):
        raise ErrorEmbeddings(
            f"Gemini devolvió {len(vectores)} vectores; se esperaban {esperados} de {DIMENSIONES}"
        )
    return vectores
