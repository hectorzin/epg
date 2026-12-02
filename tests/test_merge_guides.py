import importlib.util
import tempfile
import contextlib
import io
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "merge-guides.py"
SPEC = importlib.util.spec_from_file_location("merge_guides", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def guide(channels, programmes):
    root = ET.Element("tv")
    for cid, name in channels:
        ch = ET.SubElement(root, "channel", id=cid)
        ET.SubElement(ch, "display-name").text = name
    for cid, start, stop, title in programmes:
        p = ET.SubElement(root, "programme", channel=cid, start=start, stop=stop)
        ET.SubElement(p, "title").text = title
    return root


class MergeTests(unittest.TestCase):
    def test_adjacent_date_duplicate_keeps_longest_same_start_record_once(self):
        main = guide(
            [("MovistarPlus.mbalct", "M+ Baloncesto")],
            [
                ("MovistarPlus.mbalct", "20261115230000 +0000", "20261116010000 +0000", "M+ Baloncesto"),
                ("MovistarPlus.mbalct", "20261115230000 +0000", "20261116070000 +0000", "M+ Baloncesto"),
            ],
        )
        out, *_ = mod.merge(main, None, None)
        programmes = out.findall("programme[@channel='MovistarPlus.mbalct']")
        self.assertEqual(len(programmes), 1)
        self.assertEqual(programmes[0].get("stop"), "20261116070000 +0000")

    def test_primary_fallback_interval_stops_at_next_page_programme(self):
        main = guide(
            [("MovistarPlus.dazba", "DAZN Baloncesto")],
            [
                ("MovistarPlus.dazba", "20261115043000 +0000", "20261115063000 +0000", "Programa anterior"),
                ("MovistarPlus.dazba", "20261115050000 +0000", "20261115053000 +0000", "Programa siguiente"),
            ],
        )
        out, *_ = mod.merge(main, None, None)
        programmes = sorted(out.findall("programme[@channel='MovistarPlus.dazba']"), key=lambda p: p.get("start"))
        self.assertEqual(programmes[0].get("stop"), "20261115050000 +0000")
        self.assertEqual(programmes[1].get("start"), programmes[0].get("stop"))

    def test_orange_replaces_only_overlapping_generic_dazn_schedule(self):
        main = guide(
            [("MovistarPlus.dazb2", "DAZN Baloncesto 2")],
            [("MovistarPlus.dazb2", "20261115090000 +0000", "20261115120000 +0000", "DAZN Baloncesto 2")],
        )
        orange = guide(
            [("Orange.11232", "DAZN Baloncesto 2")],
            [("Orange.11232", "20261115100000 +0000", "20261115110000 +0000", "Liga Endesa: Equipo A - Equipo B")],
        )
        out, _, added, completed, skipped = mod.merge(main, orange, None)
        programmes = sorted(out.findall("programme[@channel='MovistarPlus.dazb2']"), key=lambda p: p.get("start"))
        self.assertEqual([(p.get("start"), p.get("stop"), p.findtext("title")) for p in programmes], [
            ("20261115090000 +0000", "20261115100000 +0000", "DAZN Baloncesto 2"),
            ("20261115100000 +0000", "20261115110000 +0000", "Liga Endesa: Equipo A - Equipo B"),
            ("20261115110000 +0000", "20261115120000 +0000", "DAZN Baloncesto 2"),
        ])
        self.assertEqual(added["orange"], 1)
        self.assertEqual(completed["orange"], {"MovistarPlus.dazb2"})
        self.assertEqual(skipped["overlap"], 0)

    def test_orange_does_not_replace_specific_movistar_programmes(self):
        main = guide(
            [("MovistarPlus.dazb2", "DAZN Baloncesto 2")],
            [("MovistarPlus.dazb2", "20261115090000 +0000", "20261115110000 +0000", "Partido importante")],
        )
        orange = guide(
            [("Orange.11232", "DAZN Baloncesto 2")],
            [("Orange.11232", "20261115100000 +0000", "20261115120000 +0000", "Otro partido")],
        )
        out, _, added, _, skipped = mod.merge(main, orange, None)
        programmes = sorted(out.findall("programme[@channel='MovistarPlus.dazb2']"), key=lambda p: p.get("start"))
        self.assertEqual([p.findtext("title") for p in programmes], ["Partido importante", "Otro partido"])
        self.assertEqual(programmes[1].get("start"), "20261115110000 +0000")
        self.assertEqual(added["orange"], 1)
        self.assertEqual(skipped["overlap"], 0)

    def test_orange_keeps_uncovered_parts_around_specific_movistar_programme(self):
        main = guide(
            [("MovistarPlus.dazb2", "DAZN Baloncesto 2")],
            [
                ("MovistarPlus.dazb2", "20261115090000 +0000", "20261115100000 +0000", "DAZN Baloncesto 2"),
                ("MovistarPlus.dazb2", "20261115100000 +0000", "20261115110000 +0000", "Partido Movistar"),
                ("MovistarPlus.dazb2", "20261115110000 +0000", "20261115120000 +0000", "DAZN Baloncesto 2"),
            ],
        )
        orange = guide(
            [("Orange.11232", "DAZN Baloncesto 2")],
            [("Orange.11232", "20261115090000 +0000", "20261115120000 +0000", "Partido Orange")],
        )
        out, _, added, _, skipped = mod.merge(main, orange, None)
        programmes = sorted(out.findall("programme[@channel='MovistarPlus.dazb2']"), key=lambda p: p.get("start"))
        self.assertEqual([(p.get("start"), p.get("stop"), p.findtext("title")) for p in programmes], [
            ("20261115090000 +0000", "20261115100000 +0000", "Partido Orange"),
            ("20261115100000 +0000", "20261115110000 +0000", "Partido Movistar"),
            ("20261115110000 +0000", "20261115120000 +0000", "Partido Orange"),
        ])
        self.assertEqual(added["orange"], 2)
        self.assertEqual(skipped["overlap"], 0)

    def test_priority_new_channels_overlap_and_dazn_completion(self):
        main = guide(
            [("MovistarPlus.playdc", "Disney Junior"), ("MovistarPlus.dazb2", "DAZN 2")],
            [("MovistarPlus.playdc", "20261115090000 +0000", "20261115100000 +0000", "Disney original"),
             ("MovistarPlus.dazb2", "20261115090000 +0000", "20261115100000 +0000", "Hoops")],
        )
        orange = guide(
            [("Orange.1", "New channel"), ("MovistarPlus.playdc", "Disney Channel"), ("MovistarPlus.dazb2", "DAZN alt")],
            [("Orange.1", "20261115090000 +0000", "20261115100000 +0000", "New show"),
             ("Orange.1", "20261115093000 +0000", "20261115103000 +0000", "Overlap"),
             ("MovistarPlus.playdc", "20261115090000 +0000", "20261115100000 +0000", "Disney duplicate"),
             ("MovistarPlus.dazb2", "20261115100000 +0000", "20261115110000 +0000", "Supplement")],
        )
        ep = guide([("ElPais.5", "Another")], [("ElPais.5", "20261115090000 +0000", "20261115100000 +0000", "Else")])
        out, channels, progs, completed, skipped = mod.merge(main, orange, ep)
        self.assertEqual({c.get("id") for c in out.findall("channel")}, {"MovistarPlus.playdc", "MovistarPlus.dazb2", "Orange.1", "ElPais.5"})
        self.assertEqual(out.find("channel[@id='MovistarPlus.playdc']/display-name[2]").text, "Disney Channel")
        self.assertEqual([p.findtext("title") for p in out.findall("programme[@channel='MovistarPlus.playdc']")], ["Disney original"])
        self.assertEqual([p.findtext("title") for p in out.findall("programme[@channel='MovistarPlus.dazb2']")], ["Hoops", "Supplement"])
        self.assertIn("MovistarPlus.dazb2", completed["orange"])
        self.assertEqual(skipped["overlap"], 1)
        self.assertEqual(channels, {"orange": 1, "elpais": 1, "epgshare": 0, "fast": 0})

    def test_exact_duplicates_and_source_priority(self):
        primary = guide([("main", "Main")], [("main", "20261115090000 +0000", "20261115100000 +0000", "Primary")])
        orange = guide([("main", "Renamed"), ("new", "New")], [
            ("new", "20261115090000 +0000", "20261115100000 +0000", "New programme"),
        ])
        elpais = guide([("other", "Other")], [
            ("other", "20261115090000 +0000", "20261115100000 +0000", "Other programme"),
        ])
        out, _, _, _, skipped = mod.merge(primary, orange, elpais)
        self.assertEqual(out.find("channel[@id='main']/display-name").text, "Main")
        self.assertEqual(out.find("channel[@id='new']/display-name").text, "New")
        self.assertEqual(skipped["duplicate"], 0)

    def test_secondary_failure_keeps_primary_and_aliases(self):
        primary = guide([("main", "Main"), ("MovistarPlus.playdc", "Disney Junior")], [
            ("main", "20261115000000 +0000", "20261115010000 +0000", "Keep me"),
        ])
        orange = guide([("MovistarPlus.playdc", "Disney Channel")], [])
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            out, *_ = mod.merge(primary, orange, None)
        self.assertIn("elpais feed unavailable", stderr.getvalue())
        names = [n.text for n in out.find("channel[@id='MovistarPlus.playdc']").findall("display-name")]
        self.assertEqual(names, ["Disney Junior", "Disney Channel"])
        self.assertEqual(out.find("programme").findtext("title"), "Keep me")
        ids = {c.get("id") for c in out.findall("channel")}
        self.assertTrue(all(p.get("channel") in ids for p in out.findall("programme")))

    def test_orange_champions_fill_empty_movistar_shells_without_duplicate_ids(self):
        main = guide(
            [("MovistarPlus.chap5", "M+ Liga de Campeones 6"), ("MovistarPlus.chap12", "M+ Liga de Campeones 13")],
            [],
        )
        orange = guide(
            [("Orange.1054", "M+ Liga de Campeones 6"), ("Orange.1099", "M+ Liga de Campeones 13"), ("Orange.1", "Runtime")],
            [
                ("Orange.1054", "20261120120000 +0000", "20261120160000 +0000", "M Liga de Campeones 6"),
                ("Orange.1099", "20261120160000 +0000", "20261120200000 +0000", "M Liga de Campeones 13"),
                ("Orange.1", "20261120120000 +0000", "20261120140000 +0000", "Pelicula"),
            ],
        )
        out, channels, progs, completed, skipped = mod.merge(main, orange, None)
        ids = {c.get("id") for c in out.findall("channel")}
        self.assertEqual(ids, {"MovistarPlus.chap5", "MovistarPlus.chap12", "Orange.1"})
        self.assertEqual(out.find("programme[@channel='MovistarPlus.chap5']/title").text, "M Liga de Campeones 6")
        self.assertEqual(out.find("programme[@channel='MovistarPlus.chap12']/title").text, "M Liga de Campeones 13")
        self.assertEqual(completed["orange"], {"MovistarPlus.chap5", "MovistarPlus.chap12"})
        self.assertEqual(channels, {"orange": 1, "elpais": 0, "epgshare": 0, "fast": 0})
        self.assertEqual(progs["orange"], 3)
        self.assertEqual(skipped["unknown"], 0)

    def test_orange_amc_channels_fill_existing_public_ids(self):
        main = guide(
            [("AMC.es", "AMC"), ("492", "AMC Break"), ("691", "AMC Crime")],
            [
                ("AMC.es", "20261202000000 +0000", "20261202060000 +0000", "AMC"),
                ("492", "20261202000000 +0000", "20261202060000 +0000", "AMC Break"),
                ("691", "20261202000000 +0000", "20261202060000 +0000", "AMC Crime"),
            ],
        )
        orange = guide(
            [
                ("Orange.11011", "AMC"),
                ("Orange.11009", "AMC Break"),
                ("Orange.11042", "AMC Crime"),
            ],
            [
                ("Orange.11011", "20261202000000 +0000", "20261202060000 +0000", "28 días después"),
                ("Orange.11009", "20261202000000 +0000", "20261202060000 +0000", "Trato hecho"),
                ("Orange.11042", "20261202000000 +0000", "20261202060000 +0000", "Casos sin resolver"),
            ],
        )

        out, channels, programmes, completed, skipped = mod.merge(main, orange, None)

        ids = {channel.get("id") for channel in out.findall("channel")}
        self.assertEqual(ids, {"AMC.es", "492", "691"})
        self.assertEqual(
            {programme.get("channel"): programme.findtext("title") for programme in out.findall("programme")},
            {"AMC.es": "28 días después", "492": "Trato hecho", "691": "Casos sin resolver"},
        )
        self.assertEqual(channels["orange"], 0)
        self.assertEqual(programmes["orange"], 3)
        self.assertEqual(completed["orange"], {"AMC.es", "492", "691"})
        self.assertEqual(skipped["unknown"], 0)

    def test_orange_verified_channels_fill_existing_public_ids(self):
        mappings = [
            ("Orange.11010", "CanalHollywood.es", "Hollywood", "Armageddon"),
            ("Orange.11020", "CanalCocina.es", "Canal Cocina", "Jamie Oliver"),
            ("Orange.11053", "Dark.es", "Dark", "Barbarian"),
            ("Orange.11063", "CanalPanda.es", "En familia", "Expediente X"),
            ("Orange.11019", "Historia.es", "Historia", "Egipto"),
            ("Orange.11018", "Odisea.es", "Odisea", "El fin del mundo"),
            ("Orange.11029", "Somos.es", "Somos", "Esa pareja feliz"),
            ("Orange.11052", "SundanceTV.es", "Sundance Channel", "Secretos de un matrimonio"),
            ("Orange.12057", "XTRM.es", "XTRM", "Furia"),
            ("Orange.1033", "656", "Cazavisión", "Caza mayor"),
            ("Orange.1035", "CanalSurAndalucia.es", "Canal Sur Andalucía", "Los repobladores"),
            ("Orange.1038", "tvg", "TVG Europa", "Casa de cor"),
        ]
        start = "20261202000000 +0000"
        stop = "20261202030000 +0000"
        main = guide(
            [(target_id, public_name) for _, target_id, public_name, _ in mappings],
            [(target_id, start, stop, public_name) for _, target_id, public_name, _ in mappings],
        )
        orange = guide(
            [(source_id, public_name) for source_id, _, public_name, _ in mappings],
            [(source_id, start, stop, title) for source_id, _, _, title in mappings],
        )

        out, channels, programmes, completed, skipped = mod.merge(main, orange, None)

        public_ids = {target_id for _, target_id, _, _ in mappings}
        self.assertEqual({channel.get("id") for channel in out.findall("channel")}, public_ids)
        self.assertEqual(
            {programme.get("channel"): programme.findtext("title") for programme in out.findall("programme")},
            {target_id: title for _, target_id, _, title in mappings},
        )
        self.assertEqual(channels["orange"], 0)
        self.assertEqual(programmes["orange"], len(mappings))
        self.assertEqual(completed["orange"], public_ids)
        self.assertEqual(skipped["unknown"], 0)

    def test_orange_top_barca_is_added_as_new_channel(self):
        main = guide([("MovistarPlus.playdc", "Disney Junior")], [])
        orange = guide(
            [("Orange.11178", "Top Barça")],
            [("Orange.11178", "20261120120000 +0000", "20261120140000 +0000", "HIGHLIGHTS | Barça - Feyenoord")],
        )
        out, channels, progs, completed, skipped = mod.merge(main, orange, None)
        self.assertIn("Orange.11178", {c.get("id") for c in out.findall("channel")})
        self.assertEqual(out.find("channel[@id='Orange.11178']/display-name").text, "Top Barça")
        self.assertEqual(
            out.find("programme[@channel='Orange.11178']/title").text,
            "HIGHLIGHTS | Barça - Feyenoord",
        )
        self.assertEqual(channels["orange"], 1)
        self.assertEqual(progs["orange"], 1)
        self.assertEqual(completed["orange"], set())
        self.assertEqual(skipped["unknown"], 0)

    def test_epgshare_rally_is_added_as_new_channel(self):
        main = guide([("MovistarPlus.playdc", "Disney Junior")], [])
        epgshare = guide(
            [("Rally.TV.de", "Rally TV")],
            [("Rally.TV.de", "20261120100000 +0000", "20261120105200 +0000", "Season Review - WRC 2026")],
        )
        out, channels, progs, completed, skipped = mod.merge(main, None, None, epgshare)
        self.assertIn("Rally.TV.de", {c.get("id") for c in out.findall("channel")})
        self.assertEqual(out.find("channel[@id='Rally.TV.de']/display-name").text, "Rally TV")
        self.assertEqual(
            out.find("programme[@channel='Rally.TV.de']/title").text,
            "Season Review - WRC 2026",
        )
        self.assertEqual(channels["epgshare"], 1)
        self.assertEqual(progs["epgshare"], 1)
        self.assertEqual(completed["epgshare"], set())
        self.assertEqual(skipped["unknown"], 0)

    def test_partial_total_failures_and_references(self):
        primary = guide([("main", "Main")], [("main", "20261115000000 +0000", "20261115010000 +0000", "Keep")])
        out, *_ = mod.merge(primary, None, None)
        self.assertEqual(len(out.findall("programme")), 1)
        self.assertEqual({p.get("channel") for p in out.findall("programme")}, {c.get("id") for c in out.findall("channel")})


if __name__ == "__main__":
    unittest.main()
