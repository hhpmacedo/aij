import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    radar_database_url: str
    data_dir: Path
    model: str
    mode: str | None              # AIJ_MODE: journalist or no_journalist; unset uses the policy's `mode`


def load_settings() -> Settings:
    _load_dotenv(Path(".env"))
    return Settings(
        database_url=os.environ.get("AIJ_DATABASE_URL", "postgresql://journalist:journalist@localhost:54330/journalist"),
        radar_database_url=os.environ.get("AIJ_RADAR_DATABASE_URL", "postgresql://radar:radar@localhost:54329/radar"),
        data_dir=Path(os.environ.get("AIJ_DATA_DIR", "./data")).resolve(),
        model=os.environ.get("AIJ_MODEL", "claude-opus-5-5"),
        mode=os.environ.get("AIJ_MODE") or None,
    )


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())
