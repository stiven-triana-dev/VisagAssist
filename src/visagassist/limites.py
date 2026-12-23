import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from visagassist import historial
from visagassist.identidad import Identidad, Rol

ZONA = ZoneInfo("America/Bogota")
VENTANA = timedelta(hours=1)
CANDADO_DE_INTENTOS = 7_340_021


@dataclass(frozen=True)
class Limites:
    por_hora: dict[Rol, int] = field(
        default_factory=lambda: {Rol.INVITADO: 15, Rol.CLIENTE: 30, Rol.ADMINISTRADOR: 60}
    )
    presupuesto_diario_usd: Decimal = Decimal("1.00")
    dia_invitados: int = 150
    dia_total: int = 200


class LimiteAlcanzado(Exception):
    def __init__(self, mensaje: str, reintentar_en: int) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.reintentar_en = reintentar_en


def huella_origen(direccion_ip: str | None, secreto: str) -> str:
    valor = (direccion_ip or "desconocido").encode()
    return hmac.new(secreto.encode(), valor, hashlib.sha256).hexdigest()[:32]


def inicio_del_dia(ahora: datetime) -> datetime:
    local = ahora.astimezone(ZONA)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _limite_del_dia(hoy: datetime, momento: datetime) -> LimiteAlcanzado:
    manana = hoy + timedelta(days=1)
    return LimiteAlcanzado(
        "El asistente alcanzó su límite de uso de hoy. Vuelve mañana o escríbenos por WhatsApp.",
        int((manana - momento).total_seconds()),
    )


def reservar(
    sesion: Session,
    quien: Identidad,
    origen: str,
    limites: Limites,
    ahora: datetime | None = None,
) -> bool:
    momento = ahora or datetime.now(UTC)

    hoy = inicio_del_dia(momento)
    if historial.gasto_desde(sesion, hoy) >= limites.presupuesto_diario_usd:
        raise _limite_del_dia(hoy, momento)

    sesion.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": CANDADO_DE_INTENTOS})

    desde = momento - VENTANA
    if quien.rol is Rol.INVITADO:
        hechas = historial.intentos_desde(sesion, desde, rol=quien.rol, origen=origen)
    else:
        hechas = historial.intentos_desde(sesion, desde, propietario=quien.clave_propietario)
    if hechas >= limites.por_hora[quien.rol]:
        raise LimiteAlcanzado(
            "Hiciste muchas preguntas seguidas. Espera un rato y vuelve a intentarlo.",
            int(VENTANA.total_seconds()),
        )

    hechas_hoy = historial.intentos_desde(sesion, hoy)
    if hechas_hoy >= limites.dia_total:
        raise _limite_del_dia(hoy, momento)
    if (
        quien.rol is Rol.INVITADO
        and historial.intentos_desde(sesion, hoy, rol=quien.rol) >= limites.dia_invitados
    ):
        raise _limite_del_dia(hoy, momento)

    historial.guardar_intento(sesion, quien, origen, momento)
    sesion.commit()
    return hechas_hoy == 0
