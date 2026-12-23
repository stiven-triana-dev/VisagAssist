import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, delete, func, insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from simulado import ClaudeSimulado, texto
from visagassist import historial
from visagassist.config import Configuracion, obtener_configuracion
from visagassist.historial import conversaciones, intentos, mensajes

pytestmark = pytest.mark.integracion

Guardar = Callable[..., UUID]


@pytest.fixture
def guardar(motor_asistente: Engine) -> Guardar:
    with motor_asistente.begin() as con:
        con.execute(delete(conversaciones))
        con.execute(delete(intentos))

    def _guardar(*, creada: int, ultimo_mensaje: int) -> UUID:
        identificador = uuid4()
        ahora = datetime.now(UTC)
        with motor_asistente.begin() as con:
            con.execute(
                insert(conversaciones).values(
                    id=identificador,
                    propietario="invitado:-",
                    rol="invitado",
                    creada_en=ahora - timedelta(days=creada),
                    actualizada_en=ahora - timedelta(days=ultimo_mensaje),
                )
            )
            con.execute(
                insert(mensajes).values(
                    conversacion_id=identificador, autor="usuario", texto="mi número es 300…"
                )
            )
        return identificador

    return _guardar


def existe(sesion: Session, identificador: UUID) -> bool:
    sesion.rollback()
    return (
        sesion.scalar(
            select(func.count())
            .select_from(conversaciones)
            .where(conversaciones.c.id == identificador)
        )
        == 1
    )


def preguntar(cliente: TestClient, claude: ClaudeSimulado) -> int:
    claude.guion.append(texto("hola"))
    return int(cliente.post("/api/v1/chat", json={"mensaje": "hola"}).status_code)


def test_la_primera_pregunta_del_dia_borra_solo_las_conversaciones_vencidas(
    cliente: TestClient, claude: ClaudeSimulado, guardar: Guardar, sesion_asistente: Session
) -> None:
    vencida = guardar(creada=91, ultimo_mensaje=91)
    vigente = guardar(creada=89, ultimo_mensaje=89)
    antigua_en_uso = guardar(creada=200, ultimo_mensaje=1)

    assert preguntar(cliente, claude) == 200

    assert not existe(sesion_asistente, vencida)
    assert existe(sesion_asistente, vigente)
    assert existe(sesion_asistente, antigua_en_uso)
    huerfanos = select(func.count()).where(mensajes.c.conversacion_id == vencida)
    assert sesion_asistente.scalar(huerfanos) == 0


def test_las_demas_preguntas_del_dia_no_vuelven_a_borrar(
    cliente: TestClient, claude: ClaudeSimulado, guardar: Guardar, sesion_asistente: Session
) -> None:
    assert preguntar(cliente, claude) == 200
    vencida = guardar(creada=91, ultimo_mensaje=91)
    sesion_asistente.execute(
        insert(intentos).values(propietario="invitado:-", rol="invitado", origen="otro")
    )
    sesion_asistente.commit()

    assert preguntar(cliente, claude) == 200

    assert existe(sesion_asistente, vencida)


def test_el_plazo_se_puede_cambiar(
    cliente: TestClient,
    claude: ClaudeSimulado,
    guardar: Guardar,
    sesion_asistente: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DIAS_CONVERSACIONES", "30")
    obtener_configuracion.cache_clear()
    vencida = guardar(creada=31, ultimo_mensaje=31)
    try:
        assert preguntar(cliente, claude) == 200
    finally:
        monkeypatch.undo()
        obtener_configuracion.cache_clear()
    assert not existe(sesion_asistente, vencida)


@pytest.mark.parametrize("dias", ["0", "-1", "6"])
def test_un_plazo_muy_corto_no_se_acepta(monkeypatch: pytest.MonkeyPatch, dias: str) -> None:
    monkeypatch.setenv("DIAS_CONVERSACIONES", dias)
    with pytest.raises(ValidationError):
        Configuracion()  # type: ignore[call-arg]


def test_si_el_borrado_falla_el_chat_responde_igual(
    cliente: TestClient,
    claude: ClaudeSimulado,
    guardar: Guardar,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def _falla(*_argumentos: object) -> int:
        raise OperationalError("DELETE", {}, Exception("base ocupada"))

    monkeypatch.setattr(historial, "borrar_vencidas", _falla, raising=False)
    with caplog.at_level(logging.WARNING):
        assert preguntar(cliente, claude) == 200
    assert "conversaciones vencidas" in caplog.text
