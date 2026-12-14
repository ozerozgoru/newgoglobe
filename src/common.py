"""Ortak yardımcılar: ayarlar, yollar, saat dilimi, kayıt."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "queue"
DATA = ROOT / "data"
FONTS = ROOT / "assets" / "fonts"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("newgoglobe")


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


CFG = load_config()


def load_plan() -> dict:
    with open(ROOT / "content_plan.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


PLAN = load_plan()
TZ = ZoneInfo(CFG["timezone"])


def now() -> datetime:
    return datetime.now(TZ)


def env(name: str, required: bool = True) -> str | None:
    val = os.environ.get(name)
    if required and not val:
        raise RuntimeError(f"Ortam değişkeni eksik: {name} (GitHub Secrets'a ekle)")
    return val


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
