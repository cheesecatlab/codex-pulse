import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationError

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT
if sys.platform == "darwin" and getattr(sys, "frozen", False):
    DATA = Path.home() / "Library" / "Application Support" / "Codex Pulse"
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
elif getattr(sys, "frozen", False):
    DATA = Path(os.environ["LOCALAPPDATA"]) / "CodexPulse"
    DATA.mkdir(parents=True, exist_ok=True)


class Config(BaseModel):
    interval_minutes: int = Field(ge=1, le=1440)
    rss_sources: dict[str, str]
    keywords: list[str]
    apprise_urls: list[str]
    alert_low: bool = False
    alert_reset: bool = False
    alert_card: bool = False
    ccusage: bool
    monthly_budget_usd: float | None = Field(gt=0, allow_inf_nan=False)
    offline: bool


def load():
    try:
        defaults = yaml.safe_load((ROOT / "config.example.yaml").read_text("utf-8"))
        path = DATA / "config.yaml"
        if path.exists():
            defaults.update(yaml.safe_load(path.read_text("utf-8")) or {})
        cfg = Config(**defaults)
        for url in cfg.rss_sources.values():
            parsed = urlsplit(url)
            if parsed.scheme not in ("https", "http") or not parsed.hostname:
                raise ValueError
        return cfg
    except (OSError, TypeError, ValueError, ValidationError, yaml.YAMLError):
        raise SystemExit("配置无效，请检查 config.yaml 和模板的格式与字段。") from None
