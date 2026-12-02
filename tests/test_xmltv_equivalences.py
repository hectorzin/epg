import importlib.util
import gzip
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("process_epg", ROOT / "scripts" / "process-epg.py")
epg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(epg)

MERGE_SPEC = importlib.util.spec_from_file_location(
    "merge_national_guides", ROOT / "scripts" / "merge-national-guides.py"
)
national_merge = importlib.util.module_from_spec(MERGE_SPEC)
MERGE_SPEC.loader.exec_module(national_merge)

GZIP_SPEC = importlib.util.spec_from_file_location("xmltv_gzip", ROOT / "scripts" / "xmltv_gzip.py")
xmltv_gzip = importlib.util.module_from_spec(GZIP_SPEC)
GZIP_SPEC.loader.exec_module(xmltv_gzip)


def sample():
    channels = "".join(
        f'<channel id="ch{i}"><display-name>Channel {i}</display-name></channel>'
        for i in range(120)
    )
    programmes = "".join(
        f'<programme start="20261128000000 +0000" stop="20261128010000 +0000" '
        f'channel="ch{i % 120}"><title>Show {i}</title></programme>'
        for i in range(3000)
    )
    return f'<?xml version="1.0"?><tv>{channels}{programmes}</tv>'.encode()


class XmltvEquivalenceTests(unittest.TestCase):
    def test_clone_equivalence_uses_ignored_comments_and_is_idempotent(self):
        mapping = {"la1.es": "ch0", "other.clone": "ch0"}
        first, channels, programmes = epg.merge(sample(), {}, xtream_aliases=mapping)
        root = epg.parse_xml(first, "first")
        expected = {"ch0", "la1.es", "other.clone"}
        for channel_id in expected:
            channel = root.find(f"channel[@id='{channel_id}']")
            comments = [node.text or "" for node in channel if node.tag is epg.ET.Comment]
            payload = next(
                comment[len(epg.EQUIVALENCE_COMMENT_PREFIX):]
                for comment in comments
                if comment.startswith(epg.EQUIVALENCE_COMMENT_PREFIX)
            )
            actual = set(json.loads(bytes.fromhex(payload).decode("utf-8")))
            self.assertEqual(actual, expected)
        self.assertEqual((channels, programmes), (120, 3000))
        self.assertEqual(len(root.findall("programme")), 3050)
        second, _, _ = epg.merge(first, {}, xtream_aliases=mapping)
        self.assertEqual(first, second)

    def test_equivalences_survive_global_merge_and_gzip(self):
        merged_national, _, _ = epg.merge(
            sample(), {}, xtream_aliases={"la1.es": "ch0", "other.clone": "ch0"}
        )
        with tempfile.TemporaryDirectory() as directory:
            national_path = Path(directory) / "guide-es.xml"
            national_path.write_bytes(merged_national)
            merged_global = national_merge.merge(
                [national_path],
                reference=datetime(2026, 11, 28, 12, tzinfo=ZoneInfo("Europe/Madrid")),
                trim_tomorrow_metadata=False,
            )
            global_xml = ET.tostring(merged_global, encoding="utf-8", xml_declaration=True)
            global_path = Path(directory) / "global.xml"
            gzip_path = Path(directory) / "guide.xml.gz"
            global_path.write_bytes(global_xml)
            xmltv_gzip.pack_verified(global_path, gzip_path)

            marker = (
                epg.EQUIVALENCE_COMMENT_PREFIX
                + json.dumps(
                    ["ch0", "la1.es", "other.clone"],
                    ensure_ascii=True,
                    separators=(",", ":"),
                ).encode("utf-8").hex()
            ).encode("ascii")
            self.assertIn(marker, global_xml)
            self.assertIn(marker, gzip.decompress(gzip_path.read_bytes()))
            self.assertEqual(len(merged_global.findall("programme")), 3050)

    def test_real_spanish_clone_catalog_declares_confirmed_pairs(self):
        catalog = json.loads((ROOT / "epg" / "xtream-aliases.json").read_text(encoding="utf-8"))
        expected = {
            "tve": {"la1.es"}, "la2": {"la2.es"}, "t5": {"telecinco.es"},
            "etb1": {"cima.es.etb1"}, "extre": {"cima.es.extremadura"},
            "a3": {"antena3.es"},
        }
        for original, clones in expected.items():
            self.assertEqual({clone for clone, target in catalog.items() if target == original}, clones)
        self.assertEqual(catalog.get("cima.es.indie"), "mindi")
        self.assertEqual(catalog.get("mlaliga2.es"), "mlig1")


if __name__ == "__main__":
    unittest.main()
