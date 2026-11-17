"""Load config.toml, sources.toml and .env into one object every step reads."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    """Minimal .env reader: KEY=value lines. Real environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


@dataclass
class Config:
    root: Path
    raw: dict
    sources: dict
    env: dict = field(default_factory=dict)

    def __getitem__(self, section: str) -> dict:
        return self.raw.get(section, {})

    def path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self.root / p

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self["page"].get("timezone", "UTC"))

    @property
    def state_dir(self) -> Path:
        return self.path("state")

    @property
    def out_dir(self) -> Path:
        return self.path("out")

    def secret(self, name: str) -> str:
        return os.environ.get(name, "").strip()


def load(root: Path | None = None, config_name: str = "config.toml") -> Config:
    root = Path(root or os.environ.get("CLIPPER_ROOT") or ROOT).resolve()
    load_env(root / ".env")
    raw = tomllib.loads((root / config_name).read_text(encoding="utf-8"))
    src_path = root / "sources.toml"
    sources = tomllib.loads(src_path.read_text(encoding="utf-8")).get("sources", {}) if src_path.exists() else {}
    cfg = Config(root=root, raw=raw, sources=sources)
    for d in (cfg.state_dir, cfg.out_dir, cfg.path(cfg["intake"].get("inbox", "inbox")),
              cfg.path(cfg["intake"].get("archive", "archive"))):
        d.mkdir(parents=True, exist_ok=True)
    return cfg
