import math
import time
from collections.abc import Callable
from ipaddress import IPv6Address, ip_address, ip_network
from threading import Lock

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAXIMO_CUERPO = 10_000
MAXIMO_ORIGENES = 10_000


def red_de(direccion: str | None) -> str | None:
    try:
        ip = ip_address((direccion or "").strip())
    except ValueError:
        return None
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ip_network((int(ip), 64), strict=False))
    return str(ip)


class TopePorMinuto:
    def __init__(self, reloj: Callable[[], float] = time.monotonic) -> None:
        self._reloj = reloj
        self._cuentas: dict[str, tuple[int, float]] = {}
        self._candado = Lock()

    def espera(self, origen: str, maximo: int) -> int:
        ahora = self._reloj()
        with self._candado:
            if len(self._cuentas) >= MAXIMO_ORIGENES:
                self._cuentas = {o: c for o, c in self._cuentas.items() if c[1] > ahora}
            hechas, vence = self._cuentas.get(origen, (0, 0.0))
            if vence <= ahora:
                hechas, vence = 0, ahora + 60
            self._cuentas[origen] = (hechas + 1, vence)
        return math.ceil(vence - ahora) if hechas >= maximo else 0


class CuerpoLimitado:
    def __init__(self, app: ASGIApp, maximo: int = MAXIMO_CUERPO) -> None:
        self._app = app
        self._maximo = maximo

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self._app(scope, receive, send)
            return

        largo = dict(scope["headers"]).get(b"content-length", b"0")
        excede = not largo.isdigit() or int(largo) > self._maximo
        cuerpo = b""
        quedan = not excede
        while quedan:
            parte = await receive()
            if parte["type"] != "http.request":
                return
            cuerpo += parte.get("body", b"")
            excede = len(cuerpo) > self._maximo
            quedan = parte.get("more_body", False) and not excede

        if excede:
            await JSONResponse({"detail": "La petición es demasiado grande"}, 413)(
                scope, receive, send
            )
            return

        entregado = False

        async def _repetir() -> Message:
            nonlocal entregado
            if entregado:
                return await receive()
            entregado = True
            return {"type": "http.request", "body": cuerpo, "more_body": False}

        await self._app(scope, _repetir, send)
