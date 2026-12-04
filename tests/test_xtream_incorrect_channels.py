from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import xtream_incorrect_channels as incorrect

SPEC = importlib.util.spec_from_file_location("process_epg", ROOT / "scripts" / "process-epg.py")
epg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(epg)


class IncorrectXtreamChannelsTests(unittest.TestCase):
    def test_inventory_creates_isolated_xmltv_identities_and_information(self):
        entries = incorrect.load_incorrect_channels()
        root = ET.fromstring(
            b"<tv><channel id='cpdep'><display-name>M+ Deportes</display-name></channel>"
            b"<channel id='cima.es.genre.sport'><display-name>source bad</display-name></channel>"
            b"<channel id='cima.es.genre.documentaires'><display-name>source bad</display-name></channel>"
            b"<programme start='20261202000000 +0100' stop='20261202010000 +0100' "
            b"channel='cima.es.genre.sport'><title>Fake cine schedule</title></programme>"
            b"<programme start='20261202000000 +0100' stop='20261202010000 +0100' "
            b"channel='cpdep'><title>Deporte real</title></programme></tv>"
        )
        incorrect.add_informational_channels(root, entries, today=date(2026, 12, 2))
        channels = {node.get("id"): node for node in root.findall("channel")}
        self.assertEqual(len(channels), 3)
        self.assertEqual(channels["cpdep"].findtext("display-name"), "M+ Deportes")
        self.assertEqual(set(entries), {
            "cima.es.genre.sport",
            "cima.es.genre.documentaires",
        })
        for channel_id, entry in entries.items():
            self.assertIn(channel_id, channels)
            self.assertIn(channel_id, channels[channel_id].findtext("display-name"))
            programmes = root.findall(f"programme[@channel='{channel_id}']")
            self.assertEqual(len(programmes), 2)
            for programme in programmes:
                self.assertIn(channel_id, programme.findtext("title"))
                self.assertIn(entry["observed_content"], programme.findtext("desc"))
                self.assertIn("no est\u00e1 disponible", programme.findtext("desc"))
                self.assertIn("no representa una emisi\u00f3n real", programme.findtext("desc"))
        epg.validate_tree(root, "incorrect-channel fixture")
        sport_title = root.findtext("programme[@channel='cima.es.genre.sport']/title")
        docs_title = root.findtext("programme[@channel='cima.es.genre.documentaires']/title")
        self.assertNotEqual(epg.normalize_channel_name(sport_title), epg.normalize_channel_name(docs_title))

    def test_schedule_dates_are_runtime_dates_not_manual_verification_dates(self):
        class FixedRuntime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2031, 4, 5, 12, tzinfo=tz)

        root = ET.Element("tv")
        with patch.object(incorrect, "datetime", FixedRuntime):
            incorrect.add_informational_channels(root, incorrect.load_incorrect_channels())
        starts = sorted({p.get("start")[:8] for p in root.findall("programme")})
        self.assertEqual(starts, ["20310405", "20310406"])

    def test_identity_titles_stay_distinct_when_provider_ids_normalize_the_same(self):
        fields = {
            "provider_name": "Unknown channel",
            "observed_content": "Unknown",
            "reason": "Provider identity is incorrect",
            "verified_at": "2026-12-02",
        }
        entries = incorrect.validate_incorrect_channels({
            "feed.one": fields,
            "feed-one": fields,
        })
        root = ET.Element("tv")
        incorrect.add_informational_channels(root, entries, today=date(2026, 12, 2))
        titles = [p.findtext("title") for p in root.findall("programme") if p.get("start", "").startswith("20261202")]
        self.assertEqual(len(titles), 2)
        self.assertNotEqual(epg.normalize_channel_name(titles[0]), epg.normalize_channel_name(titles[1]))

    def test_configured_ids_are_denied_for_resolution_and_cloning_only_while_configured(self):
        entries = incorrect.load_incorrect_channels()
        aliases = {"cima.es.genre.sport": "cpdep", "cima.es.genre.documentaires": "mdoc"}
        kept = {key: value for key, value in aliases.items() if key not in entries}
        self.assertEqual(kept, {})
        sample = {
            "cima.es.genre.sport": entries["cima.es.genre.sport"],
        }
        self.assertEqual(set(incorrect.validate_incorrect_channels(sample)), set(sample))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.json"
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(incorrect.load_incorrect_channels(path), {})

    def test_removing_inventory_entry_restores_normal_source_processing(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "source.xml"
            output = base / "output.xml"
            config = base / "incorrect.json"
            config.write_text("{}", encoding="utf-8")
            source.write_text(
                "<?xml version='1.0'?><tv>"
                "<channel id='cima.es.genre.sport'><display-name>Provider channel</display-name></channel>"
                "<programme start='20261202000000 +0100' stop='20261202010000 +0100' "
                "channel='cima.es.genre.sport'><title>Source schedule</title></programme></tv>",
                encoding="utf-8",
            )
            import subprocess
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "process-epg.py"),
                 "--input", str(source), "--output", str(output), "--incorrect-channels", str(config),
                 "--min-channels", "0", "--min-programmes", "0"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            root = ET.parse(output).getroot()
            self.assertEqual(len(root.findall("channel[@id='cima.es.genre.sport']")), 1)
            self.assertEqual(root.findtext("programme/title"), "Source schedule")

    def test_process_epg_emits_inventory_channels_without_authentic_schedule_leak(self):
        entries = incorrect.load_incorrect_channels()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "source.xml"
            output = base / "output.xml"
            config = base / "incorrect.json"
            clones = base / "clones.json"
            config.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
            clones.write_text(json.dumps({
                "movistardeportes.es": "cpdep",
                "cima.es.mdocumentales": "mdoc",
                "cima.es.genre.sport": "cpdep",
                "false.clone": "cima.es.genre.sport",
            }), encoding="utf-8")
            source.write_text(
                "<?xml version='1.0'?><tv>"
                "<channel id='cpdep'><display-name>M+ Deportes</display-name></channel>"
                "<channel id='mdoc'><display-name>M+ Documentales</display-name></channel>"
                "<channel id='cima.es.genre.sport'><display-name>M+ Deporte</display-name></channel>"
                "<channel id='cima.es.genre.documentaires'><display-name>M+ Documentales</display-name></channel>"
                "<programme start='20261202000000 +0100' stop='20261202010000 +0100' channel='cpdep'>"
                "<title>Authentic sports</title></programme>"
                "<programme start='20261202000000 +0100' stop='20261202010000 +0100' channel='mdoc'>"
                "<title>Authentic documentaries</title></programme>"
                "<programme start='20261202000000 +0100' stop='20261202010000 +0100' channel='cima.es.genre.sport'>"
                "<title>Provider source data</title></programme></tv>",
                encoding="utf-8",
            )
            result = __import__("subprocess").run(
                [sys.executable, str(ROOT / "scripts" / "process-epg.py"),
                 "--input", str(source), "--output", str(output), "--incorrect-channels", str(config),
                 "--xtream-aliases", str(clones),
                 "--min-channels", "0", "--min-programmes", "0"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            root = ET.parse(output).getroot()
            channels = {node.get("id"): node for node in root.findall("channel")}
            self.assertEqual(len(channels), len(root.findall("channel")))
            self.assertTrue({"cpdep", "mdoc", *entries} <= set(channels))
            self.assertTrue({"movistardeportes.es", "cima.es.mdocumentales"} <= set(channels))
            self.assertNotIn("false.clone", channels)
            self.assertIn("M+DEPORTES 4K", [n.text for n in channels["cpdep"].findall("display-name")])
            self.assertIn("M+Documentales", [n.text for n in channels["mdoc"].findall("display-name")])
            self.assertNotIn("M+ Deporte", [n.text for n in channels["cpdep"].findall("display-name")])
            for channel_id in entries:
                titles = [p.findtext("title") for p in root.findall(f"programme[@channel='{channel_id}']")]
                self.assertEqual(len(titles), 2)
                self.assertNotIn("Provider source data", titles)
                self.assertTrue(all(channel_id in title for title in titles))
            self.assertEqual(root.findtext("programme[@channel='cpdep']/title"), "Authentic sports")
            self.assertEqual(root.findtext("programme[@channel='mdoc']/title"), "Authentic documentaries")
            for channel_id in entries:
                self.assertFalse(any(node.tag is ET.Comment for node in channels[channel_id]))
            epg.validate_tree(root, "processed incorrect-channel guide")
            global_output = base / "global.xml"
            reference_date = datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()
            global_result = __import__("subprocess").run(
                [sys.executable, str(ROOT / "scripts" / "merge-national-guides.py"),
                 "--output", str(global_output), "--reference-date", reference_date, str(output)],
                capture_output=True, text=True,
            )
            self.assertEqual(global_result.returncode, 0, global_result.stderr)
            global_root = ET.parse(global_output).getroot()
            global_ids = {node.get("id") for node in global_root.findall("channel")}
            self.assertTrue(set(entries) <= global_ids)
            tomorrow = (date.fromisoformat(reference_date) + timedelta(days=1)).strftime("%Y%m%d")
            for channel_id in entries:
                programmes = global_root.findall(f"programme[@channel='{channel_id}']")
                self.assertEqual(len(programmes), 2)
                tomorrow_programme = next(p for p in programmes if p.get("start", "").startswith(tomorrow))
                self.assertIsNone(tomorrow_programme.find("desc"))

            collision_guide = base / "collision.xml"
            collision_root = ET.Element("tv")
            for channel_id in entries:
                ET.SubElement(collision_root, "channel", {"id": channel_id})
                for programme in root.findall(f"programme[@channel='{channel_id}']"):
                    collision_programme = ET.Element("programme", dict(programme.attrib))
                    ET.SubElement(collision_programme, "title").text = "Unrelated national schedule"
                    collision_root.append(collision_programme)
            ET.ElementTree(collision_root).write(collision_guide, encoding="utf-8", xml_declaration=True)
            collision_output = base / "global-with-collision.xml"
            collision_result = __import__("subprocess").run(
                [sys.executable, str(ROOT / "scripts" / "merge-national-guides.py"),
                 "--output", str(collision_output), "--reference-date", reference_date,
                 str(output), str(collision_guide)],
                capture_output=True, text=True,
            )
            self.assertEqual(collision_result.returncode, 0, collision_result.stderr)
            collision_global = ET.parse(collision_output).getroot()
            for channel_id in entries:
                programmes = collision_global.findall(f"programme[@channel='{channel_id}']")
                self.assertEqual(len(programmes), 2)
                self.assertFalse(any("Unrelated national schedule" in p.findtext("title") for p in programmes))

    def test_disney_provider_ids_clone_squirrel_programming(self):
        configured = json.loads((ROOT / "epg" / "xtream-aliases.json").read_text(encoding="utf-8"))
        self.assertEqual(configured["disneychannel.es"], "MovistarPlus.squi")
        self.assertEqual(configured["disneyjunior.es"], "MovistarPlus.squi")
        self.assertNotIn("dev.yt.85059.es", configured)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "source.xml"
            output = base / "output.xml"
            clones = base / "clones.json"
            clones.write_text(json.dumps({
                "disneychannel.es": "MovistarPlus.squi",
                "disneyjunior.es": "MovistarPlus.squi",
            }), encoding="utf-8")
            source.write_text(
                "<?xml version='1.0'?><tv>"
                "<channel id='MovistarPlus.squi'><display-name>Squirrel</display-name></channel>"
                "<programme start='20261202090000 +0100' stop='20261202100000 +0100' "
                "channel='MovistarPlus.squi'><title>Squirrel morning</title></programme>"
                "</tv>",
                encoding="utf-8",
            )
            result = __import__("subprocess").run(
                [sys.executable, str(ROOT / "scripts" / "process-epg.py"),
                 "--input", str(source), "--output", str(output),
                 "--xtream-aliases", str(clones),
                 "--min-channels", "0", "--min-programmes", "0"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            root = ET.parse(output).getroot()
            expected_ids = {
                "MovistarPlus.squi",
                "disneychannel.es",
                "disneyjunior.es",
            }
            channels = {node.get("id") for node in root.findall("channel")}
            self.assertTrue(expected_ids <= channels)
            expected_programme = [("20261202090000 +0100", "20261202100000 +0100", "Squirrel morning")]
            for channel_id in expected_ids:
                actual = [
                    (p.get("start"), p.get("stop"), p.findtext("title"))
                    for p in root.findall(f"programme[@channel='{channel_id}']")
                ]
                self.assertEqual(actual, expected_programme)
            self.assertNotIn("Disney Junior España", [
                node.text for node in root.findall("channel/display-name")
            ])

    def test_catalog_presence_is_reported_without_claiming_correction(self):
        entries = incorrect.load_incorrect_channels()
        rows = [{"epg_id": "cima.es.genre.sport"}]
        result = {row["epg_id"]: row["catalog_present"] for row in incorrect.catalog_presence_report(entries, rows)}
        self.assertTrue(result["cima.es.genre.sport"])
        self.assertFalse(result["cima.es.genre.documentaires"])

    def test_ext_null_and_empty_provider_epg_ids_remain_unresolved(self):
        root = ET.fromstring(
            "<tv><channel id='mdoc'><display-name>M+ Documentales</display-name></channel></tv>"
        )
        catalog = [
            {"xtream_id": "1", "name": "M+ Documentales", "epg_id": "ext", "category": "[ES] CINE"},
            {"xtream_id": "2", "name": "M+ Documentales", "epg_id": "NULL", "category": "[ES] CINE"},
            {"xtream_id": "3", "name": "M+ Documentales", "epg_id": None, "category": "[ES] CINE"},
            {"xtream_id": "4", "name": "M+ Documentales", "epg_id": "", "category": "[ES] CINE"},
        ]
        resolved, summary = epg.resolve_xtream_catalog(root, catalog, {"mdoc": ["M+ Documentales"]}, {})
        self.assertEqual(resolved, {})
        self.assertEqual(summary["pending_no_epg_id"], 4)
        self.assertEqual(summary["pending_name_matches"], 4)

    def test_invalid_configuration_is_rejected(self):
        invalid_configs = [
            [],
            {"null": {}},
            {"bad id": {"provider_name": "x"}},
            {"id": {"provider_name": "x", "observed_content": "y", "reason": "z", "verified_at": "2026-99-99"}},
            {"id": {"provider_name": "x", "observed_content": "y", "reason": "z", "verified_at": "2026-01-01", "exclude_display_names": {"target": []}}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            for config in invalid_configs:
                path.write_text(json.dumps(config), encoding="utf-8")
                with self.subTest(config=config), self.assertRaises(ValueError):
                    incorrect.load_incorrect_channels(path)

    def test_authentic_xtream_and_documentary_aliases_remain(self):
        aliases = json.loads((ROOT / "epg" / "aliases.json").read_text(encoding="utf-8"))
        clones = json.loads((ROOT / "epg" / "xtream-aliases.json").read_text(encoding="utf-8"))
        self.assertEqual(clones["movistardeportes.es"], "cpdep")
        self.assertIn("M+DEPORTES 4K", aliases["cpdep"])
        self.assertEqual(clones["cima.es.mdocumentales"], "mdoc")
        self.assertIn("M+Documentales", aliases["mdoc"])
        self.assertIn("M+ Documentales", aliases["mdoc"])
        self.assertIn("M+Documentales 4K", aliases["mdoc"])


if __name__ == "__main__":
    unittest.main()
