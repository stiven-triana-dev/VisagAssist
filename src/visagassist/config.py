from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracion(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: PostgresDsn = Field(alias="DATABASE_URL")

    database_url_asistente: PostgresDsn | None = Field(default=None, alias="DATABASE_URL_ASISTENTE")

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    modelo_claude: str = Field(default="claude-haiku-5-5", alias="MODELO_CLAUDE")

    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    modelo_gemini: str = Field(default="gemini-3.6-flash", alias="MODELO_GEMINI")
    modelos_gemini_respaldo: str = Field(
        default="gemini-flash-lite-latest,gemini-flash-latest", alias="MODELOS_GEMINI_RESPALDO"
    )
    modelo_embeddings: str = Field(default="gemini-embedding-001", alias="MODELO_EMBEDDINGS")

    proveedor_ia: Literal["auto", "claude", "gemini"] = Field(default="auto", alias="PROVEEDOR_IA")

    secreto_identidad: SecretStr | None = Field(default=None, alias="VISAGASSIST_SECRETO")

    limite_resultados: int = Field(default=10, ge=1, le=50, alias="LIMITE_RESULTADOS")

    limite_hora_invitado: int = Field(default=15, ge=1, alias="LIMITE_HORA_INVITADO")
    limite_hora_cliente: int = Field(default=30, ge=1, alias="LIMITE_HORA_CLIENTE")
    limite_hora_administrador: int = Field(default=60, ge=1, alias="LIMITE_HORA_ADMINISTRADOR")
    limite_dia_invitados: int = Field(default=150, ge=1, alias="LIMITE_DIA_INVITADOS")
    limite_dia_total: int = Field(default=200, ge=1, alias="LIMITE_DIA_TOTAL")
    dias_conversaciones: int = Field(default=90, ge=7, alias="DIAS_CONVERSACIONES")
    consultas_por_minuto: int = Field(default=60, ge=1, alias="CONSULTAS_POR_MINUTO")
    encabezado_ip_cliente: str | None = Field(default=None, alias="ENCABEZADO_IP_CLIENTE")
    en_render: bool = Field(default=False, alias="RENDER")
    presupuesto_diario_usd: Decimal = Field(
        default=Decimal("1.00"), ge=0, alias="PRESUPUESTO_DIARIO_USD"
    )

    @property
    def encabezado_ip(self) -> str | None:
        return self.encabezado_ip_cliente or ("CF-Connecting-IP" if self.en_render else None)

    @field_validator("database_url", "database_url_asistente", mode="before")
    @classmethod
    def _limpiar_url(cls, valor: object) -> object:
        if isinstance(valor, str) and valor.strip():
            from visagassist.db import limpiar_url

            return limpiar_url(valor)
        return valor

    @field_validator(
        "anthropic_api_key",
        "gemini_api_key",
        "secreto_identidad",
        "database_url_asistente",
        "encabezado_ip_cliente",
        mode="before",
    )
    @classmethod
    def _vacio_es_ninguno(cls, valor: object) -> object:
        return None if isinstance(valor, str) and not valor.strip() else valor


@lru_cache
def obtener_configuracion() -> Configuracion:
    return Configuracion()  # type: ignore[call-arg]  # pydantic lee los valores del entorno
