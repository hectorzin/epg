#!/usr/bin/env python3
"""Collapse configured XMLTV compatibility clones into their stable channel IDs."""

from __future__ import annotations

import argparse
import copy
import json
import sys
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from es_xtream_policy import (  # noqa: E402
    denied_xtream_clone_ids,
    filter_denied_xtream_aliases,
    invalid_display_names,
    prune_loop_panel_display_names,
    purge_denied_clone_channels,
)
from xmltv_gzip import read_xmltv_bytes  # noqa: E402


class NormalizationError(ValueError):
    pass


def load_clone_map(epg_dir: Path = ROOT / "epg") -> dict[str, str]:
    """Combine regional clone maps, rejecting contradictory evidence and cycles."""
    pairs: dict[str, set[str]] = defaultdict(set)
    for path in sorted(epg_dir.glob("xtream-aliases*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise NormalizationError(f"cannot read {path.name}: {exc}") from exc
        if not isinstance(data, dict):
            raise NormalizationError(f"{path.name} must contain an object")
        for alias, canonical in data.items():
            if not isinstance(alias, str) or not isinstance(canonical, str) or not alias or not canonical:
                raise NormalizationError(f"{path.name} contains an invalid clone mapping")
            if alias == canonical:
                continue
            pairs[alias].add(canonical)

    conflicts = {alias: sorted(targets) for alias, targets in pairs.items() if len(targets) > 1}
    if conflicts:
        raise NormalizationError(f"contradictory clone mappings: {conflicts}")
    mapping = {alias: next(iter(targets)) for alias, targets in pairs.items()}
    mapping = filter_denied_xtream_aliases(mapping, denied_xtream_clone_ids())

    flattened: dict[str, str] = {}
    for alias in mapping:
        target = mapping[alias]
        seen = {alias}
        while target in mapping:
            if target in seen:
                raise NormalizationError(f"clone mapping cycle involving {alias}")
            seen.add(target)
            target = mapping[target]
        if alias != target:
            flattened[alias] = target
    return flattened


def load_display_aliases(epg_dir: Path = ROOT / "epg") -> dict[str, list[str]]:
    aliases: dict[str, list[str]] = defaultdict(list)
    for path in sorted(epg_dir.glob("aliases*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise NormalizationError(f"cannot read {path.name}: {exc}") from exc
        if not isinstance(data, dict):
            raise NormalizationError(f"{path.name} must contain an object")
        for channel_id, names in data.items():
            if not isinstance(channel_id, str) or not isinstance(names, list):
                raise NormalizationError(f"{path.name} contains invalid display aliases")
            for name in names:
                if not isinstance(name, str) or not name.strip():
                    raise NormalizationError(f"{path.name} contains an empty display alias")
                if name not in aliases[channel_id]:
                    aliases[channel_id].append(name)
    return dict(aliases)


def node_identity(node: ET.Element) -> tuple[str, tuple[tuple[str, str], ...], str]:
    return node.tag, tuple(sorted(node.attrib.items())), node.text or ""


def merge_channel_metadata(target: ET.Element, source: ET.Element) -> None:
    """Merge useful XMLTV channel children without duplicating metadata."""
    known = {node_identity(child) for child in target}
    for child in source:
        identity = node_identity(child)
        if identity in known:
            continue
        known.add(identity)
        target.append(copy.deepcopy(child))


def programme_key(programme: ET.Element) -> tuple[str, str, str]:
    return (
        programme.get("start", ""),
        programme.get("stop", ""),
        (programme.findtext("title") or "").strip().casefold(),
    )


def timestamp_seconds(value: str) -> int | None:
    """Parse an XMLTV timestamp to UTC seconds; malformed times are left untouched."""
    try:
        from datetime import datetime, timedelta, timezone

        parts = value.split()
        when = datetime.strptime(parts[0], "%Y%m%d%H%M%S")
        zone = parts[1] if len(parts) > 1 else "+0000"
        if zone == "Z":
            zone = "+0000"
        sign = 1 if zone[0] == "+" else -1
        offset = timezone(sign * timedelta(hours=int(zone[1:3]), minutes=int(zone[3:5])))
        return int(when.replace(tzinfo=offset).astimezone(timezone.utc).timestamp())
    except (ValueError, IndexError, OverflowError):
        return None


def merge_programmes(
    root: ET.Element,
    aliases_by_target: dict[str, list[str]],
) -> tuple[int, int, int, int]:
    """Move clone schedules to the canonical ID, preferring its existing schedule on clashes."""
    programmes = root.findall("programme")
    by_channel: dict[str, list[ET.Element]] = defaultdict(list)
    for programme in programmes:
        by_channel[programme.get("channel", "")].append(programme)

    removed = 0
    added = 0
    duplicates = 0
    overlaps = 0
    interval_cache: dict[ET.Element, tuple[int | None, int | None]] = {}

    def interval(programme: ET.Element) -> tuple[int | None, int | None]:
        if programme not in interval_cache:
            interval_cache[programme] = (
                timestamp_seconds(programme.get("start", "")),
                timestamp_seconds(programme.get("stop", "")),
            )
        return interval_cache[programme]

    for target, aliases in aliases_by_target.items():
        primary = by_channel[target]
        accepted = list(primary)
        seen_keys = {programme_key(p) for p in accepted}
        programme_for_key = {programme_key(p): p for p in accepted}
        intervals: list[tuple[int, int]] = []
        for programme in accepted:
            start, stop = interval(programme)
            if start is None or stop is None or stop <= start:
                continue
            intervals.append((start, stop))
        intervals.sort()
        starts = [start for start, _ in intervals]
        prefix_max_stops: list[int] = []
        for _, stop in intervals:
            prefix_max_stops.append(max(stop, prefix_max_stops[-1] if prefix_max_stops else -1))
        for alias in aliases:
            for programme in by_channel[alias]:
                candidate = copy.deepcopy(programme)
                interval_cache[candidate] = interval(programme)
                candidate.set("channel", target)
                key = programme_key(candidate)
                start, stop = interval(candidate)
                duplicate = key in seen_keys
                overlap = False
                if not duplicate and start is not None and stop is not None and stop > start:
                    index = bisect_left(starts, stop) - 1
                    overlap = index >= 0 and prefix_max_stops[index] > start
                removed += 1
                if duplicate:
                    merge_channel_metadata(programme_for_key[key], candidate)
                    duplicates += 1
                    continue
                if overlap:
                    overlaps += 1
                    continue
                root.append(candidate)
                accepted.append(candidate)
                seen_keys.add(key)
                programme_for_key[key] = candidate
                added += 1
                if start is not None and stop is not None and stop > start:
                    index = bisect_right(starts, start)
                    starts.insert(index, start)
                    prefix_max_stops.insert(index, stop)
                    for pos in range(index, len(prefix_max_stops)):
                        previous_max = prefix_max_stops[pos - 1] if pos else -1
                        prefix_max_stops[pos] = max(prefix_max_stops[pos], previous_max)
    alias_ids = {alias for aliases in aliases_by_target.values() for alias in aliases}
    root[:] = [
        node for node in root
        if node.tag != "programme" or node.get("channel", "") not in alias_ids
    ]
    return removed, added, duplicates, overlaps


def normalize(
    root: ET.Element,
    clone_map: dict[str, str],
    display_aliases: dict[str, list[str]] | None = None,
) -> dict[str, int]:
    if root.tag != "tv":
        raise NormalizationError("XMLTV root must be <tv>")
    input_channel_count = len(root.findall("channel"))
    input_programme_count = len(root.findall("programme"))
    denied_channel_ids = denied_xtream_clone_ids()
    purge_denied_clone_channels(root, denied_channel_ids)
    denied_channels_removed = input_channel_count - len(root.findall("channel"))
    denied_programmes_removed = input_programme_count - len(root.findall("programme"))
    channels: dict[str, ET.Element] = {}
    for channel in root.findall("channel"):
        channel_id = channel.get("id")
        if not channel_id or channel_id in channels:
            raise NormalizationError("input contains missing or duplicate channel IDs")
        channels[channel_id] = channel
    for programme in root.findall("programme"):
        if programme.get("channel") not in channels:
            raise NormalizationError("input programme references a missing channel")

    invalid_names_removed = prune_loop_panel_display_names(root, invalid_display_names())

    applicable: dict[str, str] = {}
    for alias, target in clone_map.items():
        if alias not in channels or target not in channels:
            continue
        if alias in clone_map.values():
            raise NormalizationError(f"configured clone {alias} is also used as a canonical ID")
        applicable[alias] = target

    grouped: dict[str, list[str]] = defaultdict(list)
    for alias, target in applicable.items():
        grouped[target].append(alias)

    for target, aliases in grouped.items():
        for alias in sorted(aliases):
            merge_channel_metadata(channels[target], channels[alias])

    for channel_id, names in (display_aliases or {}).items():
        target = applicable.get(channel_id, channel_id)
        if target not in channels:
            continue
        channel = channels[target]
        known = {node_identity(node) for node in channel.findall("display-name")}
        for name in names:
            node = ET.Element("display-name")
            node.text = name
            identity = node_identity(node)
            if identity not in known:
                channel.append(node)
                known.add(identity)

    invalid_names_removed += prune_loop_panel_display_names(root, invalid_display_names())

    before_programmes = len(root.findall("programme"))
    removed_programmes, added_programmes, duplicate_programmes, overlap_programmes = merge_programmes(
        root, grouped
    )
    for alias in applicable:
        root.remove(channels[alias])
    for programme in list(root.findall("programme")):
        alias = programme.get("channel", "")
        if alias in applicable:
            programme.set("channel", applicable[alias])

    remaining = {channel.get("id") for channel in root.findall("channel")}
    if any(programme.get("channel") not in remaining for programme in root.findall("programme")):
        raise NormalizationError("normalized guide contains a programme with no channel")
    return {
        "input_channels": input_channel_count,
        "output_channels": len(remaining),
        "clones_removed": len(applicable),
        "denied_channels_removed": denied_channels_removed,
        "denied_programmes_removed": denied_programmes_removed,
        "input_programmes": input_programme_count,
        "output_programmes": len(root.findall("programme")),
        "clone_programmes_removed": removed_programmes,
        "clone_programmes_added": added_programmes,
        "duplicate_clone_programmes_dropped": duplicate_programmes,
        "overlapping_clone_programmes_dropped": overlap_programmes,
        "invalid_display_names_removed": invalid_names_removed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--epg-dir", type=Path, default=ROOT / "epg")
    args = parser.parse_args()
    if args.output.resolve() == args.input.resolve():
        parser.error("output must differ from input")
    try:
        source = ET.fromstring(read_xmltv_bytes(args.input))
        stats = normalize(
            source,
            load_clone_map(args.epg_dir),
            load_display_aliases(args.epg_dir),
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(source, space="  ")
        ET.ElementTree(source).write(args.output, encoding="utf-8", xml_declaration=True)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(stats, ensure_ascii=False, sort_keys=True))
    except (OSError, ET.ParseError, NormalizationError, ValueError) as exc:
        print(f"XMLTV normalization failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
