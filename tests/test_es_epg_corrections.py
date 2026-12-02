"""Regression tests for Spanish loop-channel EPG and FAST alias policy."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
POLICY = ROOT / "epg" / "es-xtream-policy.json"
ALIASES = ROOT / "epg" / "aliases.json"
XTREAM = ROOT / "epg" / "xtream-aliases.json"

SPEC = importlib.util.spec_from_file_location("process_epg", SCRIPTS / "process-epg.py")
epg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(epg)

POLICY_SPEC = importlib.util.spec_from_file_location("es_xtream_policy", SCRIPTS / "es_xtream_policy.py")
policy_mod = importlib.util.module_from_spec(POLICY_SPEC)
POLICY_SPEC.loader.exec_module(policy_mod)

MERGE_SPEC = importlib.util.spec_from_file_location(
    "merge_national_guides", SCRIPTS / "merge-national-guides.py"
)
national_merge = importlib.util.module_from_spec(MERGE_SPEC)
MERGE_SPEC.loader.exec_module(national_merge)


class SpanishLoopEpgTests(unittest.TestCase):
    def test_skysho_not_used_as_xtream_bucket(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        self.assertNotIn("skysho", aliases)
        self.assertNotIn("M+ Acción 2", aliases.get("cpacci", []))
        self.assertNotIn("M+ Drama 2", aliases.get("cpcole", []))

    def test_owner_configured_aliases_are_restored_without_xtream_clones(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        expected = {
            "mv1": ["M+ Estrenos 2", "M+ Cine", "M+ Cine Selecci\u00f3n"],
            "dcesp": ["M+ Cine Espa\u00f1ol 2", "M+ Cine Espa\u00f1ol 3"],
            "cpacci": ["M+ Acci\u00f3n 3"], "cpcome": ["M+ Comedia 2"],
            "cpcole": ["M+ Drama 3"], "mclas": ["M+ Cl\u00e1sicos 2", "M+ Cl\u00e1sicos 3", "M+ CL.SICOS", "M+ CL.SICOS 4K"],
            "mindi": ["M+ Indie 2"],
            "mellav": ["M+ VAMOS 3 HD", "M+VAMOS 3 4K", "M+ VAMOS 3 FULL HD"],
            "tvg2": ["TVG 2 Internacional"],
            "cima.es.a3cine": ["Atrescine Internacional"],
            "csurOrange": ["Canal Sur Internacional"],
        }
        for channel_id, names in expected.items():
            for name in names:
                with self.subTest(channel_id=channel_id, name=name):
                    self.assertIn(name, aliases[channel_id])
        invalid = policy_mod.invalid_display_names()
        restored_names = {n for values in expected.values() for n in values}
        self.assertFalse(restored_names & invalid)
        self.assertFalse(restored_names & policy_mod.loop_panel_display_names())
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        for clone_id in ("movistarestrenos.es", "movistaraccion.es", "TVG2.es@SD"):
            self.assertNotIn(clone_id, xtream)
        self.assertIn("Atrescine 2", aliases["cima.es.a3cine"])

    def test_explicitly_separate_channels_remain_separate(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        self.assertNotIn("M+ Drama 2", aliases["cpcole"])
        self.assertNotIn("M+ Acci\u00f3n 2", aliases["cpacci"])
        self.assertNotIn("Canal Sur 2", aliases["csurOrange"])
        self.assertNotIn("TVG", aliases["tvg2"])
        self.assertIn("TVG", aliases["ElPais.36"])
        self.assertNotIn("M+ Terror", [name for names in aliases.values() for name in names])
        self.assertIn("Dark", aliases["Dark.es"])

    def test_restored_names_survive_spanish_and_global_xmltv_generation(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        ids = (
            "mv1", "dcesp", "cpacci", "cpcome", "cpcole", "mclas", "mindi",
            "mellav", "tvg2", "cima.es.a3cine", "csurOrange",
        )
        expected = {
            "M+ Estrenos 2", "M+ Cine", "M+ Cine Selección", "M+ Cine Español 2",
            "M+ Cine Español 3", "M+ Acción 3", "M+ Comedia 2", "M+ Drama 3",
            "M+ Clásicos 2", "M+ Clásicos 3", "M+ Indie 2", "M+ VAMOS 3 HD",
            "M+VAMOS 3 4K", "M+ VAMOS 3 FULL HD", "TVG 2 Internacional",
            "Atrescine Internacional", "Canal Sur Internacional",
        }
        channels = "".join(
            f'<channel id="{channel_id}"><display-name>Base {channel_id}</display-name></channel>'
            for channel_id in ids
        )
        programme = (
            '<programme start="20261130100000 +0100" stop="20261130110000 +0100" '
            'channel="mv1"><title>Test programme</title></programme>'
        )
        source = f'<?xml version="1.0"?><tv>{channels}{programme}</tv>'.encode("utf-8")
        selected_aliases = {channel_id: aliases[channel_id] for channel_id in ids}
        spanish, _, _ = epg.merge(
            source, selected_aliases, min_channels=0, min_programmes=0, alias_mode="relaxed"
        )
        spanish_root = ET.fromstring(spanish)
        spanish_names = {element.text for element in spanish_root.findall("channel/display-name")}
        self.assertTrue(expected <= spanish_names)

        with tempfile.TemporaryDirectory() as directory:
            national_path = Path(directory) / "guide-es.xml"
            national_path.write_bytes(spanish)
            global_root = national_merge.merge(
                [national_path],
                reference=datetime(2026, 11, 30, 12, tzinfo=ZoneInfo("Europe/Madrid")),
                trim_tomorrow_metadata=False,
            )
            national_merge.apply_global_channel_policy(global_root)
        global_names = {element.text for element in global_root.findall("channel/display-name")}
        self.assertTrue(expected <= global_names)

    def test_virtual_panel_ids_are_blocked_from_resolution(self):
        blocked = policy_mod.denied_xtream_epg_resolve_ids()
        self.assertIn("fox.es.cinesur", blocked)
        self.assertIn("fox.es.accion2", blocked)
        self.assertNotIn("cima.es.a3cine", blocked)
        self.assertNotIn("cima.es.iberian", blocked)
        self.assertIn("fox.es.skyshowtime1", blocked)

    def test_atrescine_and_iberian_xtream_aliases(self):
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertEqual(xtream.get("cima.es.a3cine"), "cima.es.a3cine")
        self.assertEqual(xtream.get("cima.es.iberian"), "SundanceTV.es")

    def test_movistarplus_xtream_targets_discovered_ids(self):
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertEqual(xtream.get("movistarplus.es"), "MovistarPlus.freeli")
        self.assertEqual(xtream.get("cima.es.bbchistory"), "MovistarPlus.bbhis")
        self.assertNotIn("cima.es.tvg", xtream)
        self.assertEqual(xtream.get("cima.es.indie"), "mindi")
        self.assertNotIn("TVG2.es@SD", xtream)
        self.assertIn("TVG2.es@SD", policy_mod.denied_xtream_clone_ids())
        self.assertIn("cima.es.tvg", policy_mod.denied_xtream_clone_ids())

    def test_confirmed_movistar_variant_aliases_and_clones(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertIn("M+DEPORTES 2", aliases["arthur"])
        self.assertEqual(xtream.get("mdeportes2.es"), "arthur")
        self.assertNotIn("M+ DEPORTES", aliases["arthur"])
        self.assertEqual(xtream.get("mlaliga2.es"), "mlig1")
        self.assertIn("M+ LaLigaTV 2 4K", aliases["mlig1"])
        self.assertIn("M+ LaLigaTV 2", aliases["mlig1"])
        self.assertNotIn("Movistar Plus+2 HD", aliases.get("mplus2", []))
        self.assertIn("Movistar Plus+2 HD", aliases["MovistarPlus.vam2sd"])
        self.assertIn("Movistar Plus+2", aliases["MovistarPlus.vam2sd"])

    def test_confirmed_movistar_catalog_names_resolve_to_configured_channels(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        channels = "".join(
            f'<channel id="{channel_id}"><display-name>{name}</display-name></channel>'
            for channel_id, name in (
                ("mindi", "M+ Indie"),
                ("arthur", "M+ Deportes 2"),
                ("mlig1", "M+ LaLigaTV 2"),
                ("MovistarPlus.vam2sd", "M+ VAMOS 2"),
                ("mplus2", "Movistar Plus+ 2"),
            )
        )
        channels = channels.replace(
            '<channel id="mplus2"><display-name>Movistar Plus+ 2</display-name></channel>',
            '<channel id="mplus2"><display-name>Movistar Plus+ 2</display-name>'
            '<display-name>Movistar Plus+2 HD</display-name></channel>',
        )
        root = epg.parse_xml(
            (f"<?xml version='1.0'?><tv>{channels}</tv>").encode("utf-8"), "catalog fixture"
        )
        scoped_names = policy_mod.invalid_display_names_by_channel()
        self.assertEqual(
            scoped_names["mplus2"],
            frozenset({"Movistar Plus+ 2", "Movistar Plus+2 HD", "Movistar Plus+2"}),
        )
        aliases["mplus2"] = ["Movistar Plus+2 HD", "Movistar Plus+2", "Movistar Plus+ 2"]
        policy_mod.prune_invalid_display_names(
            root, policy_mod.invalid_display_names(), scoped_names, aliases
        )
        self.assertEqual(aliases["mplus2"], [])
        self.assertIn("Movistar Plus+2 HD", aliases["MovistarPlus.vam2sd"])
        self.assertIn("Movistar Plus+2", aliases["MovistarPlus.vam2sd"])
        mplus2 = root.find("channel[@id='mplus2']")
        self.assertFalse(
            {node.text for node in mplus2.findall("display-name")} & scoped_names["mplus2"]
        )
        catalog = [
            {"epg_id": "cima.es.indie", "name": "M+ Indie 2", "category": "[ES] CINE"},
            {"epg_id": "mdeportes2.es", "name": "M+DEPORTES 2", "category": "[ES] DEPORTES"},
            {"epg_id": "mlaliga2.es", "name": "M+ LaLigaTV 2 4K", "category": "[ES] DEPORTES"},
            {"epg_id": "301", "name": "Movistar Plus+2 HD", "category": "[ES] DEPORTES"},
            {"epg_id": "302", "name": "Movistar Plus+2", "category": "[ES] DEPORTES"},
        ]
        configured = {
            key: value for key, value in xtream.items()
            if key in {"cima.es.indie", "mdeportes2.es", "mlaliga2.es"}
        }
        configured.update({"301": "MovistarPlus.vam2sd", "302": "MovistarPlus.vam2sd"})
        resolved, summary = epg.resolve_xtream_catalog(root, catalog, aliases, configured)
        self.assertEqual(resolved, configured)
        self.assertEqual(summary["configured_alias_channels"], 5)

    def test_runtime_cine_pluto_id_is_curated(self):
        runtime_id = "6086d3f420fc8500075f8dbf"
        pluto = ET.parse(ROOT / "epg" / "es-pluto.channels.xml").getroot()
        ids = {ch.get("xmltv_id") for ch in pluto.findall("channel")}
        self.assertIn(runtime_id, ids)
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertIn("Runtime Cine", aliases[runtime_id])
        self.assertNotIn("Runtime Acción", aliases[runtime_id])
        self.assertEqual(xtream.get(runtime_id), runtime_id)

    def test_documentales_and_caza_pesca_display_aliases_are_configured(self):
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertIn("M+Documentales", aliases["mdoc"])
        self.assertIn("M+Documentales 4K", aliases["mdoc"])
        self.assertIn("M+ Documentales", aliases["mdoc"])
        self.assertEqual(xtream.get("cima.es.mdocumentales"), "mdoc")
        self.assertIn("CAZAyPESCA", aliases["cazpes"])
        self.assertIn("CAZAyPESCA 4K", aliases["cazpes"])
        self.assertIn("Caza y Pesca", aliases["cazpes"])
        self.assertEqual(xtream.get("cazapesca.es"), "cazpes")

    def test_moviestardrama_no_longer_cloned_to_drama2(self):
        xtream = json.loads(XTREAM.read_text(encoding="utf-8"))
        self.assertNotIn("moviestardrama.es", xtream)

    def test_cinesur_does_not_inherit_skyshowtime_programming(self):
        xml = (
            b'<?xml version="1.0"?><tv>'
            b'<channel id="skysho"><display-name>SkyShowtime 1</display-name></channel>'
            b'<channel id="mv1"><display-name>M+ Estrenos</display-name><display-name>M+ Cine</display-name></channel>'
            b'<programme start="20261115000000 +0000" stop="20261115010000 +0000" channel="skysho">'
            b"<title>Blaze y los Monster Machines</title></programme>"
            b'<programme start="20261115000000 +0000" stop="20261115010000 +0000" channel="mv1">'
            b"<title>Estreno real</title></programme></tv>"
        )
        catalog = [{"epg_id": "fox.es.cinesur", "name": "M+ Cinesur", "category": "[ES] CINE"}]
        aliases = json.loads(ALIASES.read_text(encoding="utf-8"))
        root = epg.parse_xml(xml, "src")
        resolved, _ = epg.resolve_xtream_catalog(
            root,
            catalog,
            aliases,
            {},
            denied_epg_resolve=policy_mod.denied_xtream_epg_resolve_ids(),
        )
        self.assertNotIn("fox.es.cinesur", resolved)

    def test_fast_channel_lists_exist(self):
        expected = {
            "es-pluto.channels.xml": 37,
            "es-samsung.channels.xml": 4,
            "es-rakuten.channels.xml": 8,
        }
        for name, count in expected.items():
            path = ROOT / "epg" / name
            self.assertTrue(path.is_file(), name)
            root = ET.parse(path).getroot()
            self.assertEqual(len(root.findall("channel")), count, name)


if __name__ == "__main__":
    unittest.main()
