"""Regression: Spanish Xtream collision policy and AquaPlay resolve on generated XMLTV."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("process_epg", SCRIPTS / "process-epg.py")
epg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(epg)
policy = importlib.import_module("es_xtream_policy")
xmltv_gzip = importlib.import_module("xmltv_gzip")
incorrect_channels = importlib.import_module("xtream_incorrect_channels")

SIM = ROOT / "temp" / "simulate_es_mapping_fix.py"


class EsXtreamPolicyTests(unittest.TestCase):
    def test_scoped_invalid_display_names_are_limited_to_configured_channel(self):
        root = ET.fromstring(
            "<tv>"
            '<channel id="target"><display-name>Shared Name</display-name></channel>'
            '<channel id="other"><display-name>Shared Name</display-name></channel>'
            "</tv>"
        )
        configured = policy.validate_invalid_display_names_by_channel(
            {"target": ["Shared Name"]}
        )
        aliases = {"target": ["Shared Name"], "other": ["Shared Name"]}
        removed = policy.prune_invalid_display_names(root, frozenset(), configured, aliases)
        channels = {channel.get("id"): channel for channel in root.findall("channel")}
        self.assertEqual(removed, 1)
        self.assertEqual(channels["target"].findall("display-name"), [])
        self.assertEqual(channels["other"].findtext("display-name"), "Shared Name")
        self.assertEqual(aliases, {"target": [], "other": ["Shared Name"]})

    def test_invalid_display_name_policy_validation_and_legacy_compatibility(self):
        self.assertEqual(policy.validate_invalid_display_names_by_channel({}), {})
        original_loader = policy.load_es_xtream_policy
        try:
            policy.load_es_xtream_policy = lambda: {"invalid_display_names": ["Legacy Name"]}
            self.assertEqual(policy.invalid_display_names_by_channel(), {})
            self.assertEqual(policy.invalid_display_names(), frozenset({"Legacy Name"}))
        finally:
            policy.load_es_xtream_policy = original_loader
        for invalid in (
            [],
            {"bad id": ["Name"]},
            {" channel ": ["Name"]},
            {"channel": "Name"},
            {"channel": []},
            {"channel": [""]},
            {"channel": ["Name", "Name"]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                policy.validate_invalid_display_names_by_channel(invalid)

    def test_global_invalid_display_names_still_apply_to_every_channel(self):
        root = ET.fromstring(
            "<tv>"
            '<channel id="one"><display-name>Global Bad Name</display-name></channel>'
            '<channel id="two"><display-name>Global Bad Name</display-name></channel>'
            "</tv>"
        )
        removed = policy.prune_invalid_display_names(
            root, frozenset({"Global Bad Name"}), policy.validate_invalid_display_names_by_channel({})
        )
        self.assertEqual(removed, 2)
        self.assertFalse(root.findall("channel/display-name"))

    def test_profile_scoped_invalid_names_load_from_global_policy(self):
        original = policy.load_global_xtream_policy
        try:
            policy.load_global_xtream_policy = lambda: {
                "invalid_display_names_by_channel": {
                    "de": {"BabyTV.de@SD": ["Baby TV"]},
                }
            }
            self.assertEqual(
                policy.profile_invalid_display_names_by_channel("de"),
                {"BabyTV.de@SD": frozenset({"Baby TV"})},
            )
            self.assertEqual(policy.profile_invalid_display_names_by_channel("fr"), {})
        finally:
            policy.load_global_xtream_policy = original

    def test_denied_clones_absent_from_xtream_json(self):
        xtream = json.loads((ROOT / "epg" / "xtream-aliases.json").read_text(encoding="utf-8"))
        denied = policy.denied_xtream_clone_ids()
        overlap = denied & set(xtream)
        self.assertEqual(overlap, set(), f"denied ids still mapped: {sorted(overlap)}")

    def test_documentales_and_caza_pesca_catalog_policy_and_clone_schedules(self):
        aliases = json.loads((ROOT / "epg" / "aliases.json").read_text(encoding="utf-8"))
        configured = epg.load_xtream_aliases(ROOT / "epg" / "xtream-aliases.json")
        denied_clones = policy.denied_xtream_clone_ids()
        denied_resolve = policy.denied_xtream_epg_resolve_ids()
        invalid_id = "cima.es.genre.documentaires"

        configured_incorrect = incorrect_channels.load_incorrect_channels()
        self.assertIn(invalid_id, configured_incorrect)
        self.assertNotIn(invalid_id, denied_clones)
        self.assertNotIn(invalid_id, denied_resolve)
        self.assertNotIn(invalid_id, configured)
        self.assertEqual(configured["cima.es.mdocumentales"], "mdoc")
        self.assertEqual(configured["cazapesca.es"], "cazpes")
        configured = policy.filter_denied_xtream_aliases(configured, denied_clones)
        configured = {
            key: value for key, value in configured.items()
            if key in {"cima.es.mdocumentales", "cazapesca.es"}
        }

        source = (
            b'<?xml version="1.0"?><tv>'
            b'<channel id="mdoc"><display-name>M+ Documentales</display-name></channel>'
            b'<channel id="cazpes"><display-name>Caza y Pesca</display-name></channel>'
            b'<channel id="cima.es.genre.documentaires">'
            b'<display-name>M+ Documentales</display-name></channel>'
            b'<programme start="20261201000000 +0100" stop="20261201010000 +0100" '
            b'channel="mdoc"><title>Documentales</title></programme>'
            b'<programme start="20261201000000 +0100" stop="20261201010000 +0100" '
            b'channel="cazpes"><title>Caza y Pesca</title></programme>'
            b'<programme start="20261201000000 +0100" stop="20261201010000 +0100" '
            b'channel="cima.es.genre.documentaires"><title>RTVE</title></programme>'
            b'</tv>'
        )
        root = epg.parse_xml(source, "Spanish alias policy fixture")
        derived_denied = denied_clones | frozenset(configured_incorrect)
        epg.purge_denied_clone_channels(root, derived_denied)
        epg.purge_denied_epg_resolve_channels(root, denied_resolve | frozenset(configured_incorrect))
        incorrect_channels.add_informational_channels(root, {invalid_id: configured_incorrect[invalid_id]})
        catalog = [
            {
                "xtream_id": "100", "name": "M+ Documentales", "epg_id": invalid_id,
                "category": "[ES] CINE",
            },
            {
                "xtream_id": "101", "name": "M+Documentales",
                "epg_id": "cima.es.mdocumentales", "category": "[ES] CULTURA",
            },
            {
                "xtream_id": "102", "name": "M+Documentales 4K",
                "epg_id": "cima.es.mdocumentales", "category": "[ES] 4K",
            },
            {
                "xtream_id": "103", "name": "CAZAyPESCA", "epg_id": "cazapesca.es",
                "category": "[ES] NATURALEZA",
            },
            {
                "xtream_id": "104", "name": "CAZAyPESCA 4K", "epg_id": "cazapesca.es",
                "category": "[ES] 4K",
            },
        ]
        resolved, _ = epg.resolve_xtream_catalog(
            root, catalog, aliases, configured,
            denied_epg_resolve=denied_resolve | frozenset(configured_incorrect),
        )
        self.assertNotIn(invalid_id, resolved)
        self.assertEqual(resolved["cima.es.mdocumentales"], "mdoc")
        self.assertEqual(resolved["cazapesca.es"], "cazpes")

        merged, _, _ = epg.merge(
            ET.tostring(root, encoding="utf-8"),
            aliases,
            xtream_aliases=resolved,
            min_channels=0,
            min_programmes=0,
            alias_mode="tolerant",
            denied_xtream_clones=denied_clones,
        )
        published = epg.parse_xml(merged, "Spanish alias policy output")
        channel_ids = {channel.get("id") for channel in published.findall("channel")}
        self.assertIn(invalid_id, channel_ids)
        self.assertEqual(len(published.findall(f"programme[@channel='{invalid_id}']")), 2)
        valid_clones = (("cima.es.mdocumentales", "mdoc"), ("cazapesca.es", "cazpes"))
        for clone_id, original_id in valid_clones:
            self.assertIn(clone_id, channel_ids)
            original_schedule = [
                (node.get("start"), node.get("stop"), node.findtext("title"))
                for node in published.findall(f"programme[@channel='{original_id}']")
            ]
            clone_schedule = [
                (node.get("start"), node.get("stop"), node.findtext("title"))
                for node in published.findall(f"programme[@channel='{clone_id}']")
            ]
            self.assertEqual(clone_schedule, original_schedule)

    def test_aliases_use_stable_canal_sur_id(self):
        aliases = json.loads((ROOT / "epg" / "aliases.json").read_text(encoding="utf-8"))
        self.assertIn("csurOrange", aliases)
        self.assertNotIn("CanalSur.es", aliases)
        self.assertNotIn("HBO Max 1", aliases.get("13tv", []))
        self.assertIn("Andalucía TV", aliases.get("andatv", []))

    def test_process_epg_purges_denied_clones_and_renames(self):
        guide = ROOT / "guides" / "guide-es.xml"
        if not guide.is_file():
            self.skipTest("guide-es.xml not present locally")
        source_root = ET.parse(guide).getroot()
        for channel_id in ("disneychannel.es", "disneyjunior.es"):
            for channel in list(source_root.findall("channel")):
                if channel.get("id") == channel_id:
                    source_root.remove(channel)
            for programme in list(source_root.findall("programme")):
                if programme.get("channel") == channel_id:
                    source_root.remove(programme)
        source = ROOT / "temp" / "guide-es.policy-test-input.xml"
        ET.ElementTree(source_root).write(source, encoding="utf-8", xml_declaration=True)
        out = ROOT / "temp" / "guide-es.after.xml"
        rc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "process-epg.py"),
                "--input",
                str(source),
                "--output",
                str(out),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(rc.returncode, 0, rc.stderr)
        root = ET.parse(out).getroot()
        ids = {ch.get("id") for ch in root.findall("channel")}
        denied = policy.denied_xtream_clone_ids()
        self.assertFalse(ids & denied)
        self.assertIn("csurOrange", ids)
        self.assertNotIn("CanalSur.es", ids)
        renames = policy.channel_renames()
        if any(cid in ids for cid in renames):
            for old, new in renames.items():
                if new in ids:
                    self.assertNotIn(old, ids)

    def test_aquaplay_simulation_after_generated_guide(self):
        if not SIM.is_file():
            self.skipTest("simulate_es_mapping_fix.py missing")
        after_es = ROOT / "temp" / "guide-es.after.xml"
        after_gl = ROOT / "temp" / "guide.after.xml"
        if not after_es.is_file():
            self.skipTest("generated guide-es.after.xml missing")
        proc = subprocess.run(
            [sys.executable, str(SIM)],
            capture_output=True,
            text=True,
            env={
                **__import__("os").environ,
                "SIM_GUIDE_ES_AFTER": str(after_es),
                "SIM_GUIDE_GLOBAL_AFTER": (
                    str(after_gl)
                    if after_gl.is_file()
                    else str(xmltv_gzip.published_global_guide(ROOT))
                ),
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
