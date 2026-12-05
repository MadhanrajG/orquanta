"""DSN helpers shared by the psycopg2 (sync) persistence modules."""
import re

_DRIVER_SUFFIX = re.compile(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", re.IGNORECASE)


def libpq_dsn(url: str) -> str:
    """Strip a SQLAlchemy driver suffix (postgresql+asyncpg:// -> postgresql://).

    libpq/psycopg2 rejects driver-qualified schemes, while deployment templates
    use them for the async ORM. Never logs or alters credentials.
    """
    return _DRIVER_SUFFIX.sub(r"\1://", url or "", count=1)


def is_postgres_url(url: str) -> bool:
    """Return True when url targets PostgreSQL (sync or SQLAlchemy async scheme)."""
    return (url or "").lower().startswith((
        "postgresql://",
        "postgres://",
        "postgresql+asyncpg://",
        "postgresql+psycopg2://",
        "postgresql+psycopg://",
    ))
