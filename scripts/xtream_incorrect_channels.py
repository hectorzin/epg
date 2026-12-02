"""Configuration and XMLTV helpers for provider-misidentified Xtream channels."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "epg" / "xtream-incorrect-channels.json"
ID_RE = re.compile(r"^[^\s<>\"']+$")
REQUIRED_FIELDS = {"provider_name", "observed_content", "reason", "verified_at"}
OPTIONAL_FIELDS = {"exclude_display_names"}


def validate_incorrect_channels(raw: object) -> dict[str, dict[str, object]]:
    if not isinstance(raw, dict):
        raise ValueError("incorrect Xtream channels JSON must be an object keyed by provider EPG ID")
    result: dict[str, dict[str, object]] = {}
    for channel_id, entry in raw.items():
        if not isinstance(channel_id, str) or not ID_RE.fullmatch(channel_id) or channel_id.casefold() in {"null", "none", "undefined"}:
            raise ValueError(f"invalid incorrect Xtream channel ID: {channel_id!r}")
        if not isinstance(entry, dict) or not REQUIRED_FIELDS <= set(entry) or set(entry) - REQUIRED_FIELDS - OPTIONAL_FIELDS:
            raise ValueError(f"{channel_id}: expected required fields {sorted(REQUIRED_FIELDS)} and optional {sorted(OPTIONAL_FIELDS)}")
        clean: dict[str, object] = {}
        for field in REQUIRED_FIELDS:
            value = entry[field]
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{channel_id}: {field} must be a non-empty trimmed string")
            clean[field] = value
        if "exclude_display_names" in entry:
            exclusions = entry["exclude_display_names"]
            if not isinstance(exclusions, dict):
                raise ValueError(f"{channel_id}: exclude_display_names must map XMLTV IDs to name lists")
            checked: dict[str, list[str]] = {}
            for target, names in exclusions.items():
                if not isinstance(target, str) or not ID_RE.fullmatch(target) or not isinstance(names, list) or not names:
                    raise ValueError(f"{channel_id}: invalid exclude_display_names entry")
                if any(not isinstance(name, str) or not name.strip() or name != name.strip() for name in names) or len(set(names)) != len(names):
                    raise ValueError(f"{channel_id}: display name exclusions must be unique non-empty strings")
                checked[target] = names
            clean["exclude_display_names"] = checked
        try:
            verified_at = str(clean["verified_at"])
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified_at):
                raise ValueError
            date.fromisoformat(verified_at)
        except ValueError as exc:
            raise ValueError(f"{channel_id}: verified_at must be an ISO date (YYYY-MM-DD)") from exc
        result[channel_id] = clean
    return result


def load_incorrect_channels(path: Path = DEFAULT_PATH) -> dict[str, dict[str, object]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read incorrect Xtream channels JSON: {exc}") from exc
    return validate_incorrect_channels(raw)


def add_informational_channels(root, entries: dict[str, dict[str, object]], *, today: date | None = None) -> None:
    """Replace configured source identities with isolated, explicitly informational XMLTV channels."""
    if not entries:
        return
    ids = set(entries)
    # A configured ID owns its XMLTV identity, so remove any provider/source record first.
    for channel in list(root.findall("channel")):
        if channel.get("id") in ids:
            root.remove(channel)
    for programme in list(root.findall("programme")):
        if programme.get("channel") in ids:
            root.remove(programme)

    madrid = ZoneInfo("Europe/Madrid")
    first_day = today or datetime.now(madrid).date()
    for channel_id, entry in entries.items():
        identity_token = channel_id.encode("utf-8").hex()
        channel = ET.Element("channel", {"id": channel_id})
        ET.SubElement(channel, "display-name").text = (
            f"Proveedor identifica incorrectamente: {entry['provider_name']} "
            f"[{channel_id}; identidad {identity_token}]"
        )
        root.append(channel)
        for offset in range(2):
            day = first_day + timedelta(days=offset)
            start = datetime.combine(day, time.min, tzinfo=madrid)
            stop = start + timedelta(days=1)
            programme = ET.Element(
                "programme",
                {
                    "start": start.strftime("%Y%m%d%H%M%S %z"),
                    "stop": stop.strftime("%Y%m%d%H%M%S %z"),
                    "channel": channel_id,
                },
            )
            ET.SubElement(programme, "title", {"lang": "es"}).text = (
                f"Identificaci\u00f3n incorrecta del proveedor: {entry['provider_name']} "
                f"({channel_id}; identidad {identity_token})"
            )
            ET.SubElement(programme, "desc", {"lang": "es"}).text = (
                f"Contenido observado: {entry['observed_content']}. {entry['reason']}. "
                "La programaci\u00f3n real de este canal no est\u00e1 disponible. Este aviso es informativo "
                "y no representa una emisi\u00f3n real."
            )
            root.append(programme)


def prune_configured_display_name_conflicts(
    root, aliases: dict[str, list[str]], entries: dict, clone_map: dict[str, str] | None = None
) -> None:
    """Remove explicitly configured misleading names from authentic guide identities."""
    exclusions: dict[str, set[str]] = {}
    for entry in entries.values():
        for channel_id, names in entry.get("exclude_display_names", {}).items():
            exclusions.setdefault(channel_id, set()).update(names)
    for channel_id, names in exclusions.items():
        related_ids = {channel_id}
        related_ids.update(alias_id for alias_id, original_id in (clone_map or {}).items() if original_id == channel_id)
        for channel in root.findall("channel"):
            if channel.get("id") in related_ids:
                for node in list(channel.findall("display-name")):
                    if (node.text or "").strip() in names:
                        channel.remove(node)
        if channel_id in aliases:
            aliases[channel_id] = [name for name in aliases[channel_id] if name not in names]


def catalog_presence_report(entries: dict[str, dict[str, str]], rows: list[dict]) -> list[dict[str, str | bool]]:
    present_ids = {
        str(row.get("epg_id")).strip()
        for row in rows
        if row.get("epg_id") is not None and str(row.get("epg_id")).strip()
    }
    return [
        {
            "epg_id": channel_id,
            "provider_name": entry["provider_name"],
            "observed_content": entry["observed_content"],
            "reason": entry["reason"],
            "verified_at": entry["verified_at"],
            "catalog_present": channel_id in present_ids,
        }
        for channel_id, entry in sorted(entries.items())
    ]
