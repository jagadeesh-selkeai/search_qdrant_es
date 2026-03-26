from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


@dataclass(frozen=True)
class ExportHandle:
    export_id: str
    export_key: str
    file_path: Path
    meta_path: Path


def _default_export_dir() -> Path:
    # backend/app/utils/exports.py -> backend -> app -> utils => parents[2] is backend
    base = Path(__file__).resolve().parents[2]
    return base / "data" / "exports"


def export_payload(payload: dict[str, Any], export_dir: Optional[Path] = None) -> ExportHandle:
    export_dir = export_dir or _default_export_dir()
    export_dir.mkdir(parents=True, exist_ok=True)

    export_id = secrets.token_urlsafe(12)
    export_key = secrets.token_urlsafe(24)
    file_path = export_dir / f"{export_id}.json"
    meta_path = export_dir / f"{export_id}.meta.json"

    with file_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    meta = {
        "export_id": export_id,
        "export_key": export_key,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    with meta_path.open("w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return ExportHandle(
        export_id=export_id,
        export_key=export_key,
        file_path=file_path,
        meta_path=meta_path,
    )


def load_export(export_id: str, export_key: Optional[str] = None, export_dir: Optional[Path] = None) -> dict[str, Any]:
    export_dir = export_dir or _default_export_dir()
    file_path = export_dir / f"{export_id}.json"
    meta_path = export_dir / f"{export_id}.meta.json"

    if not file_path.exists() or not meta_path.exists():
        raise FileNotFoundError(f"Export not found: {export_id}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if export_key and meta.get("export_key") != export_key:
        raise PermissionError("Invalid export key.")

    return json.loads(file_path.read_text(encoding="utf-8"))

