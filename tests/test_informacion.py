import json
import unicodedata
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from visagassist.cargar_conocimiento import sincronizar
from visagassist.conocimiento import leer_carpeta
from visagassist.embeddings import DIMENSIONES, ErrorEmbeddings, Tarea
from visagassist.herramientas import informacion, registro
from visagassist.herramientas.informacion import (
    ArgumentosInformacion,
    BuscadorConocimiento,
    InformacionTienda,
    consulta_palabras,
)
from visagassist.identidad import Identidad, Rol

RAIZ = Path(__file__).parent.parent
INVITADO = Identidad(rol=Rol.INVITADO)

TEMAS = {
    "talla": 0,
    "tallas": 0,
    "pie": 0,
    "zapatos": 0,
    "calzado": 0,
    "pago": 1,
    "pagar": 1,
    "pagos": 1,
    "nequi": 1,
    "tarjeta": 1,
    "contraentrega": 1,
    "envio": 2,
    "envios": 2,
    "mayor": 3,
    "negocio": 3,
    "pedido": 4,
    "comprar": 4,
    "queda": 5,
    "ubicacion": 5,
    "direccion": 5,
}


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
    )


class EmbeddingsPorTema:
    def __init__(self, falla: bool = False) -> None:
        self.falla = falla

    def vectorizar(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        if self.falla:
            raise ErrorEmbeddings("Gemini no responde", 503)
        vectores = []
        for texto in textos:
            vector = [0.0] * DIMENSIONES
            for palabra in _sin_tildes(texto).replace("?", " ").replace(",", " ").split():
                if palabra in TEMAS:
                    vector[TEMAS[palabra]] += 1.0
            vector[10 if tarea == "documento" else 11] = 1.0
            vectores.append(vector)
        return vectores


class BuscadorFijo(BuscadorConocimiento):
    def __init__(self, resultado: list[InformacionTienda]) -> None:
        self.resultado = resultado

    def buscar(self, pregunta: str) -> list[InformacionTienda]:
        return self.resultado


@pytest.fixture(autouse=True)
def _sin_buscador_global() -> Iterator[None]:
    informacion.usar_buscador(None)
    yield
    informacion.usar_buscador(None)


def test_la_consulta_por_palabras_solo_usa_palabras_limpias() -> None:
    assert consulta_palabras("¿Cómo mido mi talla de zapatos? ¿talla 38?") == (
        "cómo | mido | talla | zapatos"
    )
    assert consulta_palabras("x'); DROP TABLE fragmentos; --") == "drop | table | fragmentos"
    assert consulta_palabras("¿y?") == ""


def test_la_pregunta_debe_tener_entre_3_y_300_caracteres() -> None:
    sesion = Session()
    corta = registro.ejecutar(sesion, "buscar_informacion_tienda", {"pregunta": "a"}, INVITADO)
    larga = registro.ejecutar(
        sesion, "buscar_informacion_tienda", {"pregunta": "a" * 301}, INVITADO
    )
    assert corta.es_error and larga.es_error


def test_devuelve_los_fragmentos_con_su_enlace() -> None:
    informacion.usar_buscador(
        BuscadorFijo(
            [
                InformacionTienda(
                    documento="Métodos de pago",
                    seccion="Cómo se puede pagar",
                    texto="Contraentrega, Nequi o tarjeta.",
                    enlace="https://visagshop.onrender.com/productCart",
                )
            ]
        )
    )
    salida = registro.ejecutar(
        Session(), "buscar_informacion_tienda", {"pregunta": "¿cómo pago?"}, INVITADO
    )
    assert not salida.es_error
    datos = json.loads(salida.contenido)
    assert datos[0]["enlace"] == "https://visagshop.onrender.com/productCart"


def test_sin_resultados_le_pide_al_modelo_no_inventar() -> None:
    informacion.usar_buscador(BuscadorFijo([]))
    salida = registro.ejecutar(
        Session(), "buscar_informacion_tienda", {"pregunta": "¿tienen descuentos?"}, INVITADO
    )
    assert salida.es_error
    assert "No lo inventes" in salida.contenido


def test_sin_base_del_asistente_responde_que_no_esta_disponible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _sin_base() -> Engine:
        raise RuntimeError("Falta DATABASE_URL_ASISTENTE")

    monkeypatch.setattr("visagassist.historial.motor_asistente", _sin_base)
    salida = registro.ejecutar(
        Session(), "buscar_informacion_tienda", {"pregunta": "¿cómo pago?"}, INVITADO
    )
    assert salida.es_error
    assert "no está disponible" in salida.contenido


def test_si_falta_la_tabla_responde_que_no_esta_disponible() -> None:
    motor = create_engine("sqlite://")
    buscador = BuscadorConocimiento(motor, None)
    with pytest.raises(LookupError, match="no está disponible"):
        buscador.buscar("¿cómo pago con nequi?")


@pytest.fixture
def conocimiento(motor_asistente: Engine) -> Engine:
    with motor_asistente.connect() as conexion:
        if not conexion.execute(text("SELECT to_regclass('fragmentos')")).scalar():
            pytest.skip("Este PostgreSQL no tiene pgvector")
    with motor_asistente.begin() as conexion:
        conexion.execute(text("DELETE FROM fragmentos"))
    sincronizar(motor_asistente, leer_carpeta(RAIZ / "conocimiento"), EmbeddingsPorTema())
    return motor_asistente


@pytest.mark.integracion
@pytest.mark.parametrize(
    ("pregunta", "documento"),
    [
        ("¿Cómo sé mi talla de zapatos?", "Guía de tallas de calzado"),
        ("Mi pie mide 25 cm, ¿qué talla pido?", "Guía de tallas de calzado"),
        ("¿Puedo pagar con Nequi?", "Métodos de pago"),
        ("¿Hacen envíos a Bogotá?", "Envíos"),
        ("Quiero comprar al por mayor para mi negocio", "Ventas por mayor"),
        ("¿Dónde queda la tienda?", "Ubicación y contacto"),
    ],
)
def test_encuentra_el_documento_correcto(
    conocimiento: Engine, pregunta: str, documento: str
) -> None:
    resultados = BuscadorConocimiento(conocimiento, EmbeddingsPorTema()).buscar(pregunta)
    assert resultados, pregunta
    assert resultados[0].documento == documento
    assert resultados[0].enlace.startswith("https://visagshop.onrender.com/")


@pytest.mark.integracion
def test_devuelve_como_maximo_cuatro_fragmentos(conocimiento: Engine) -> None:
    resultados = BuscadorConocimiento(conocimiento, EmbeddingsPorTema()).buscar(
        "talla pie zapatos pagar nequi envío pedido comprar mayor"
    )
    assert 1 <= len(resultados) <= 4


@pytest.mark.integracion
def test_una_pregunta_ajena_a_la_tienda_no_trae_nada(conocimiento: Engine) -> None:
    buscador = BuscadorConocimiento(conocimiento, EmbeddingsPorTema())
    assert buscador.buscar("¿Quién ganó el mundial de fútbol?") == []


@pytest.mark.integracion
def test_si_gemini_falla_busca_solo_por_palabras(conocimiento: Engine) -> None:
    buscador = BuscadorConocimiento(conocimiento, EmbeddingsPorTema(falla=True))
    resultados = buscador.buscar("¿aceptan Nequi?")
    assert resultados
    assert resultados[0].documento == "Métodos de pago"


@pytest.mark.integracion
def test_la_herramienta_completa_responde_con_la_tabla_de_tallas(conocimiento: Engine) -> None:
    informacion.usar_buscador(BuscadorConocimiento(conocimiento, EmbeddingsPorTema()))
    argumentos = ArgumentosInformacion(pregunta="¿Qué talla de zapatos soy si mi pie mide 26,4 cm?")
    textos = " ".join(f.texto for f in informacion.buscar_informacion_tienda(argumentos))
    assert "| 40 | 26,4 cm |" in textos
