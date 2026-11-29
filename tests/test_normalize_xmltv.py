import importlib.util
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("normalize_xmltv", ROOT / "scripts" / "normalize-xmltv.py")
normalizer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(normalizer)


def guide() -> ET.Element:
    root = ET.Element("tv")
    for channel_id, name in (("primary", "Primary"), ("clone", "Compatibility name"), ("regional", "Regional")):
        channel = ET.SubElement(root, "channel", {"id": channel_id})
        ET.SubElement(channel, "display-name").text = name
    for channel_id, start, stop, title in (
        ("primary", "20261129080000 +0000", "20261129090000 +0000", "Same"),
        ("clone", "20261129080000 +0000", "20261129090000 +0000", "Same"),
        ("clone", "20261129090000 +0000", "20261129100000 +0000", "Next"),
        ("clone", "20261129083000 +0000", "20261129103000 +0000", "Conflict"),
        ("regional", "20261129080000 +0000", "20261129090000 +0000", "Same"),
    ):
        programme = ET.SubElement(root, "programme", {"channel": channel_id, "start": start, "stop": stop})
        ET.SubElement(programme, "title").text = title
    return root


class NormalizeXmltvTests(unittest.TestCase):
    def test_collapses_clone_metadata_and_nonconflicting_schedule(self):
        root = guide()
        clone_duplicate = next(
            p for p in root.findall("programme")
            if p.get("channel") == "clone" and p.findtext("title") == "Same"
        )
        ET.SubElement(clone_duplicate, "desc").text = "Useful schedule detail"
        stats = normalizer.normalize(root, {"clone": "primary"})
        channels = {node.get("id"): node for node in root.findall("channel")}
        self.assertEqual(set(channels), {"primary", "regional"})
        self.assertEqual(
            [node.text for node in channels["primary"].findall("display-name")],
            ["Primary", "Compatibility name"],
        )
        primary_programmes = [p for p in root.findall("programme") if p.get("channel") == "primary"]
        self.assertEqual([p.findtext("title") for p in primary_programmes], ["Same", "Next"])
        self.assertEqual(primary_programmes[0].findtext("desc"), "Useful schedule detail")
        self.assertEqual(stats["clones_removed"], 1)
        self.assertEqual(stats["clone_programmes_added"], 1)
        self.assertEqual(stats["duplicate_clone_programmes_dropped"], 1)
        self.assertEqual(stats["overlapping_clone_programmes_dropped"], 1)
        self.assertTrue(all(p.get("channel") in channels for p in root.findall("programme")))

    def test_idempotent_and_standard_xmltv(self):
        root = guide()
        normalizer.normalize(root, {"clone": "primary"})
        first = ET.tostring(root, encoding="unicode")
        normalizer.normalize(root, {"clone": "primary"})
        self.assertEqual(ET.tostring(root, encoding="unicode"), first)
        self.assertFalse(any(isinstance(node.tag, str) is False for node in root))

    def test_compatibility_document_keeps_clone_ids(self):
        compatibility = guide()
        normalized = guide()
        normalizer.normalize(normalized, {"clone": "primary"})
        self.assertIn("clone", {node.get("id") for node in compatibility.findall("channel")})
        self.assertNotIn("clone", {node.get("id") for node in normalized.findall("channel")})

    def test_display_aliases_are_added_to_the_configured_canonical_id(self):
        root = guide()
        stats = normalizer.normalize(root, {"clone": "primary"}, {"clone": ["Alternate"]})
        channel = next(node for node in root.findall("channel") if node.get("id") == "primary")
        self.assertIn("Alternate", [node.text for node in channel.findall("display-name")])
        self.assertNotIn("clone", {node.get("id") for node in root.findall("channel")})
        self.assertGreater(stats["output_programmes"], 0)

    def test_compatibility_mapping_targets_are_present_for_confirmed_groups(self):
        aliases = normalizer.load_clone_map()
        confirmed = {
            "la1.es": "tve",
            "la2.es": "la2",
            "telecinco.es": "t5",
            "antena3.es": "a3",
            "cima.es.etb1": "etb1",
            "cima.es.extremadura": "extre",
        }
        self.assertEqual({key: aliases.get(key) for key in confirmed}, confirmed)

    def test_contradictory_maps_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "xtream-aliases-a.json").write_text(json.dumps({"clone": "one"}), encoding="utf-8")
            (base / "xtream-aliases-b.json").write_text(json.dumps({"clone": "two"}), encoding="utf-8")
            with self.assertRaises(normalizer.NormalizationError):
                normalizer.load_clone_map(base)

    def test_questionable_panel_aliases_are_not_configured(self):
        aliases = json.loads((ROOT / "epg" / "aliases.json").read_text(encoding="utf-8"))
        invalid = json.loads((ROOT / "epg" / "es-xtream-policy.json").read_text(encoding="utf-8"))[
            "invalid_display_names"
        ]
        configured_names = {name for names in aliases.values() for name in names}
        self.assertTrue(configured_names.isdisjoint(invalid))

    def test_invalid_alias_names_are_removed_from_existing_public_metadata(self):
        root = guide()
        primary = next(node for node in root.findall("channel") if node.get("id") == "primary")
        ET.SubElement(primary, "display-name").text = "M+ Acción 3"
        stats = normalizer.normalize(root, {})
        self.assertEqual(stats["invalid_display_names_removed"], 1)
        self.assertNotIn("M+ Acción 3", [node.text for node in primary.findall("display-name")])

    def test_unverified_clone_is_not_counted_as_a_valid_equivalence(self):
        root = ET.Element("tv")
        for channel_id in ("mindi", "cima.es.indie", "tvg2", "TVG2.es@SD", "cima.es.tvg"):
            channel = ET.SubElement(root, "channel", {"id": channel_id})
            ET.SubElement(channel, "display-name").text = channel_id
            programme = ET.SubElement(
                root,
                "programme",
                {
                    "channel": channel_id,
                    "start": "20261129080000 +0000",
                    "stop": "20261129090000 +0000",
                },
            )
            ET.SubElement(programme, "title").text = "Same cloned fixture"

        stats = normalizer.normalize(root, {})

        self.assertEqual(stats["clones_removed"], 0)
        self.assertEqual(stats["denied_channels_removed"], 3)
        self.assertEqual(stats["denied_programmes_removed"], 3)
        self.assertEqual(
            {channel.get("id") for channel in root.findall("channel")}, {"mindi", "tvg2"}
        )


if __name__ == "__main__":
    unittest.main()
