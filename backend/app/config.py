"""Settings: real environment variables first, then the repository's .env file (laptops only)."""

import hashlib
import os
from pathlib import Path
from typing import Annotated

from psycopg.conninfo import conninfo_to_dict
from pydantic import AfterValidator, AliasChoices, BaseModel, ConfigDict, Field, SecretStr, ValidationError

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

Required = Annotated[str, Field(min_length=1)]
RequiredSecret = Annotated[SecretStr, Field(min_length=1)]


class Settings(BaseModel):
    # hide_input_in_errors: an error about one setting must not print the others.
    model_config = ConfigDict(alias_generator=str.upper, frozen=True, hide_input_in_errors=True)

    city_url: Annotated[Required, AfterValidator(lambda url: url.rstrip("/"))]
    city_key: RequiredSecret
    source_label: Required
    database_url: RequiredSecret

    # Used from S3 (models) and S6 (portal). They are here already so that logs hide their values.
    groq_api_key: SecretStr = SecretStr("")
    gemini_api_key: Annotated[
        SecretStr, Field(validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"))
    ] = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    seed_admin_email: str = ""
    seed_admin_password: SecretStr = SecretStr("")
    seed_bcb_email: str = ""
    seed_bcb_password: SecretStr = SecretStr("")
    seed_neon_email: str = ""
    seed_neon_password: SecretStr = SecretStr("")

    @property
    def source_id(self) -> str:
        """Separates the Evaluator, the Runner and every computer. See STACK.md §4."""
        source = f"{self.city_url}|{self.city_key.get_secret_value()}|{self.source_label}"
        return hashlib.sha256(source.encode()).hexdigest()[:12]

    @property
    def db_label(self) -> str:
        """`ep-spring-waterfall` out of Neon's `ep-spring-waterfall-<id>-pooler.<region>...`."""
        host = str(conninfo_to_dict(self.database_url.get_secret_value()).get("host", "unknown"))
        return "-".join(host.split(".")[0].split("-")[:3])


def _load() -> Settings:
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text("utf-8-sig").splitlines():
            name, equals, value = line.partition("=")
            if equals and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip().strip("\"'")
    values.update(os.environ)
    try:
        # strip(): a stray space or \r in CITY_KEY would mean 401 on every event.
        return Settings.model_validate({name: value.strip() for name, value in values.items()})
    except ValidationError as error:
        names = ", ".join(str(problem["loc"][0]) for problem in error.errors(include_input=False))
        raise SystemExit(f"Refusing to start. Missing or empty: {names}. See .env.example.") from None


settings = _load()
