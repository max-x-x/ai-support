import os
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get("DATABASE_URL", "")
    csrf_secret: str = os.environ.get("APP_CSRF_SECRET", "")
    origins: tuple[str, ...] = tuple(
        os.environ.get(
            "APP_ORIGINS",
            "http://127.0.0.1:21880,http://localhost:21880,http://127.0.0.1:21881,http://localhost:21881",
        ).split(",")
    )
    site_id: str = "softline-store"
    cookie_secure: bool = os.environ.get("COOKIE_SECURE", "false") == "true"
    public_base_url: str = os.environ.get("APP_PUBLIC_BASE_URL", "http://127.0.0.1:21880").rstrip(
        "/"
    )

    def validate(self):
        self.validate_public_base_url()
        if not self.database_url or len(self.csrf_secret) < 32:
            raise RuntimeError("Project database and CSRF secret must be configured")
        if os.environ.get("AGENT_ENABLED", "false") not in ("true", "false"):
            raise RuntimeError("AGENT_ENABLED must be true or false")

    def validate_public_base_url(self):
        try:
            parts = urlsplit(self.public_base_url)
            valid = (
                parts.hostname
                and not parts.username
                and not parts.password
                and not parts.path
                and not parts.query
                and not parts.fragment
                and parts.port != 0
                and not any(c.isspace() or c == "\\" for c in self.public_base_url)
                and (
                    parts.scheme == "https"
                    or (
                        parts.scheme == "http"
                        and parts.hostname in ("localhost", "127.0.0.1", "::1")
                    )
                )
            )
        except ValueError:
            valid = False
        if not valid:
            raise RuntimeError("APP_PUBLIC_BASE_URL must be an HTTPS origin or local HTTP origin")


settings = Settings()
