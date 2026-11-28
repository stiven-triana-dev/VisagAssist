import json
from collections.abc import Sequence
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine, text

from visagassist.cargar_conocimiento import sincronizar, vector_sql
from visagassist.conocimiento import (
    MAXIMO_CARACTERES,
    DocumentoInvalido,
    leer_carpeta,
    partir_documento,
)
from visagassist.embeddings import DIMENSIONES, EmbeddingsGemini, ErrorEmbeddings, Tarea

RAIZ = Path(__file__).parent.parent

DOCUMENTO = """---
titulo: Pagos
enlace: https://tienda/pagos
---

## Nequi

Se paga por adelantado.

## Vacía

## Contraentrega

Se paga al recibir.
"""


def test_parte_un_documento_por_secciones() -> None:
    fragmentos = partir_documento(DOCUMENTO, "pagos")
    assert [(f.orden, f.seccion, f.texto) for f in fragmentos] == [
        (0, "Nequi", "Se paga por adelantado."),
        (1, "Contraentrega", "Se paga al recibir."),
    ]
    assert {f.titulo for f in fragmentos} == {"Pagos"}
    assert {f.enlace for f in fragmentos} == {"https://tienda/pagos"}


def test_la_huella_cambia_solo_si_cambia_el_contenido() -> None:
    a = partir_documento(DOCUMENTO, "pagos")[0]
    b = partir_documento(DOCUMENTO, "pagos")[0]
    c = partir_documento(DOCUMENTO.replace("adelantado", "anticipado"), "pagos")[0]
    assert a.huella == b.huella
    assert a.huella != c.huella


def test_parte_las_secciones_largas_por_parrafos() -> None:
    parrafo = "palabra " * 100
    largo = "---\ntitulo: T\nenlace: e\n---\n## Larga\n" + "\n\n".join([parrafo] * 5)
    fragmentos = partir_documento(largo, "largo")
    assert len(fragmentos) > 1
    assert all(len(f.texto) <= MAXIMO_CARACTERES for f in fragmentos)
    assert [f.orden for f in fragmentos] == list(range(len(fragmentos)))


@pytest.mark.parametrize(
    ("texto", "mensaje"),
    [
        ("## Sin cabecera\nHola", "falta la cabecera"),
        ("---\ntitulo: T\n## A\nHola", "no se cierra"),
        ("---\ntitulo: T\n---\n## A\nHola", "falta «enlace»"),
        ("---\ntitulo: T\nenlace: e\n---\nTexto suelto\n## A\nHola", "antes de la primera"),
        ("---\ntitulo: T\nenlace: e\n---\n## A\n", "no tiene secciones"),
    ],
)
def test_rechaza_documentos_mal_formados(texto: str, mensaje: str) -> None:
    with pytest.raises(DocumentoInvalido, match=mensaje):
        partir_documento(texto, "malo")


def test_los_documentos_reales_de_la_tienda_son_validos() -> None:
    fragmentos = leer_carpeta(RAIZ / "conocimiento")
    documentos = {f.documento for f in fragmentos}
    assert {"guia-de-tallas", "pagos", "envios", "ventas-por-mayor"} <= documentos
    assert all(f.enlace.startswith("https://visagshop.onrender.com/") for f in fragmentos)
    tabla = " ".join(f.texto for f in fragmentos if f.documento == "guia-de-tallas")
    for talla, medida in [("37", "24,1"), ("40", "26,4"), ("43", "28,7")]:
        assert f"| {talla} | {medida} cm |" in tabla


def _respuesta_vectores(peticion: httpx.Request, dimensiones: int = DIMENSIONES) -> httpx.Response:
    cuerpo = json.loads(peticion.content)
    return httpx.Response(
        200, json={"embeddings": [{"values": [0.1] * dimensiones} for _ in cuerpo["requests"]]}
    )


def test_gemini_pide_768_dimensiones_y_el_tipo_de_tarea() -> None:
    vistas: list[dict[str, object]] = []

    def manejar(peticion: httpx.Request) -> httpx.Response:
        vistas.append(json.loads(peticion.content))
        assert peticion.headers["x-goog-api-key"] == "clave"
        assert peticion.url.path.endswith("/gemini-embedding-001:batchEmbedContents")
        return _respuesta_vectores(peticion)

    cliente = EmbeddingsGemini("clave", transporte=httpx.MockTransport(manejar))
    vectores = cliente.vectorizar(["a", "b"], "consulta")
    assert len(vectores) == 2 and len(vectores[0]) == DIMENSIONES
    pedido = vistas[0]["requests"][0]  # type: ignore[index]
    assert pedido["taskType"] == "RETRIEVAL_QUERY"
    assert pedido["outputDimensionality"] == DIMENSIONES


def test_gemini_envia_lotes_de_50() -> None:
    tamanos: list[int] = []

    def manejar(peticion: httpx.Request) -> httpx.Response:
        tamanos.append(len(json.loads(peticion.content)["requests"]))
        return _respuesta_vectores(peticion)

    cliente = EmbeddingsGemini("clave", transporte=httpx.MockTransport(manejar))
    assert len(cliente.vectorizar(["x"] * 120, "documento")) == 120
    assert tamanos == [50, 50, 20]


def test_gemini_reintenta_cuando_hay_limite_de_uso() -> None:
    respuestas = iter([httpx.Response(429), None])
    esperas: list[float] = []

    def manejar(peticion: httpx.Request) -> httpx.Response:
        siguiente = next(respuestas)
        return siguiente if siguiente is not None else _respuesta_vectores(peticion)

    cliente = EmbeddingsGemini(
        "clave", transporte=httpx.MockTransport(manejar), dormir=esperas.append
    )
    assert len(cliente.vectorizar(["a"], "documento")) == 1
    assert esperas == [1.0]


def test_gemini_rechaza_vectores_de_otro_tamano() -> None:
    cliente = EmbeddingsGemini(
        "clave", transporte=httpx.MockTransport(lambda p: _respuesta_vectores(p, 3072))
    )
    with pytest.raises(ErrorEmbeddings, match="se esperaban"):
        cliente.vectorizar(["a"], "documento")


def test_gemini_no_reintenta_una_clave_invalida() -> None:
    llamadas: list[int] = []

    def manejar(_peticion: httpx.Request) -> httpx.Response:
        llamadas.append(1)
        return httpx.Response(403)

    cliente = EmbeddingsGemini("mala", transporte=httpx.MockTransport(manejar))
    with pytest.raises(ErrorEmbeddings) as error:
        cliente.vectorizar(["a"], "documento")
    assert error.value.estado == 403
    assert len(llamadas) == 1


def test_el_vector_se_escribe_en_formato_pgvector() -> None:
    assert vector_sql([1, 0.5, -2]) == "[1.0,0.5,-2.0]"


class EmbeddingsContados:
    def __init__(self) -> None:
        self.textos: list[str] = []

    def vectorizar(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        assert tarea == "documento"
        self.textos.extend(textos)
        return [[float(len(t) % 7 + 1)] + [0.0] * (DIMENSIONES - 1) for t in textos]


def _tiene_pgvector(motor: Engine) -> bool:
    with motor.connect() as conexion:
        return bool(conexion.execute(text("SELECT to_regclass('fragmentos')")).scalar())


@pytest.mark.integracion
def test_sincronizar_solo_vectoriza_lo_nuevo_y_borra_lo_que_sobra(
    motor_asistente: Engine,
) -> None:
    if not _tiene_pgvector(motor_asistente):
        pytest.skip("Este PostgreSQL no tiene pgvector")
    with motor_asistente.begin() as conexion:
        conexion.execute(text("DELETE FROM fragmentos"))
    original = partir_documento(DOCUMENTO, "pagos")
    contador = EmbeddingsContados()

    primera = sincronizar(motor_asistente, original, contador)
    assert (primera.nuevos_o_cambiados, primera.sin_cambios, primera.borrados) == (2, 0, 0)

    segunda = sincronizar(motor_asistente, original, contador)
    assert (segunda.nuevos_o_cambiados, segunda.sin_cambios, segunda.borrados) == (0, 2, 0)
    assert len(contador.textos) == 2

    cambiado = partir_documento(DOCUMENTO.replace("adelantado", "anticipado"), "pagos")[:1]
    tercera = sincronizar(motor_asistente, cambiado, contador)
    assert (tercera.nuevos_o_cambiados, tercera.sin_cambios, tercera.borrados) == (1, 0, 1)

    with motor_asistente.connect() as conexion:
        filas = conexion.execute(
            text("SELECT seccion, texto, vector_dims(vector) FROM fragmentos ORDER BY orden")
        ).all()
    assert filas == [("Nequi", "Se paga por anticipado.", DIMENSIONES)]
