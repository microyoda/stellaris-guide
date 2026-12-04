"""Unit tests for the Willpower DLC-gated Ideology guide, ethic builder, and save parser."""
from __future__ import annotations

import io
import unittest
import zipfile
from unittest import mock

from stellaris_guide.saves import parse_save_bytes
from stellaris_guide.web_bridge import build_demo_state, load_tech_graph, public_history_snapshot
from stellaris_guide.willpower_ideology import (
    WILLPOWER_TECHS,
    detect_focus_ethic,
    evaluate_ideology,
    load_ideology_catalog,
    willpower_dlc_active,
)


def _zip_save(meta: str, gamestate: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("meta", meta)
        zf.writestr("gamestate", gamestate)
    return buf.getvalue()


class WillpowerIdeologyTests(unittest.TestCase):
    def test_catalog_integrity_and_verified_tech_ids(self):
        catalog = load_ideology_catalog()
        rules, _, _, _ = load_tech_graph()
        ethics = {e["id"]: e for e in catalog["ethics"]}
        chambers = {c["id"]: c for c in catalog["chambers"]}
        self.assertEqual(len(ethics), 9)
        for eid, e in ethics.items():
            for cid in e["recommended_chambers"]:
                self.assertIn(cid, chambers, f"Unknown chamber {cid} in {eid}")
            opp = e.get("opposes")
            if opp:
                self.assertIn(opp, ethics)
                self.assertEqual(ethics[opp].get("opposes"), eid)
        for tid in WILLPOWER_TECHS:
            self.assertIn(tid, rules)

    def test_strict_willpower_dlc_gate(self):
        # Default UNE / Gestalt / Nomads demos do NOT have Willpower DLC -> disabled.
        for preset in ("une-452", "gestalt-452", "nomads-452"):
            snap = build_demo_state(preset)["snapshot"]
            self.assertFalse(willpower_dlc_active(snap))
            self.assertEqual(snap["ideology_guide"], {"enabled": False})

        # Willpower demo HAS Willpower DLC -> enabled.
        wil_snap = build_demo_state("willpower-460")["snapshot"]
        self.assertTrue(willpower_dlc_active(wil_snap))
        self.assertTrue(wil_snap["ideology_guide"]["enabled"])
        self.assertEqual(wil_snap["ideology_guide"]["detected_ethic"], "spiritualist")
        self.assertEqual(wil_snap["ideology_guide"]["strength"], 340.0)
        self.assertEqual(wil_snap["ideology_guide"]["unlocked_hall_slots"], 1)

        # Unchecking Willpower DLC on willpower-460 immediately disables Ideology guide.
        wil_off = build_demo_state("willpower-460", enabled_dlc_ids=["Overlord", "BioGenesis"])["snapshot"]
        self.assertFalse(wil_off["ideology_guide"]["enabled"])

        # Enabling Willpower DLC on UNE immediately enables Ideology guide.
        une_on = build_demo_state("une-452", enabled_dlc_ids=["Willpower"])["snapshot"]
        self.assertTrue(une_on["ideology_guide"]["enabled"])
        self.assertEqual(une_on["ideology_guide"]["detected_ethic"], "egalitarian")

    def test_ethic_detection_and_progression_stages(self):
        self.assertEqual(detect_focus_ethic({"player": {"profile": {"is_gestalt": True, "is_machine": True}}})[0], "gestalt")
        self.assertEqual(detect_focus_ethic({"player": {"profile": {"ethics": ["ethic_xenophile", "ethic_fanatic_materialist"]}}})[0], "materialist")
        self.assertEqual(detect_focus_ethic({"player": {"profile": {"ethics": ["ethic_absolute_pacifist"]}}})[0], "pacifist")
        self.assertEqual(detect_focus_ethic({})[0], "egalitarian")

        # Pre-founding stage (0 Strength).
        pre_snap = {
            "campaign": {"dlc_summary": {"active_ids": ["willpower"]}},
            "player": {"stock": {"unity": 600, "influence": 120}, "net": {"unity": 25}, "profile": {"ethics": ["ethic_fanatic_militarist"]}},
            "contacts": [{"id": 2}],
            "technology": {"researched": {}, "branches": {}},
        }
        ev_pre = evaluate_ideology(pre_snap)
        self.assertTrue(ev_pre["enabled"])
        self.assertFalse(ev_pre["founded"])
        self.assertIn("Advocate", ev_pre["next_action"]["title"])
        self.assertEqual(ev_pre["unlocked_hall_slots"], 0)

        # Late-game 780 Strength & 80% share with Projection II -> 3 Hall slots & Absolute Ethic ready.
        late_snap = {
            "campaign": {"dlc_summary": {"active_ids": ["willpower"]}},
            "player": {"stock": {"unity": 5000, "influence": 400}, "net": {"unity": 300, "trade": 90}, "profile": {"ethics": ["ethic_fanatic_spiritualist"], "ascension_perks": ["ap_one_vision", "ap_technological_ascendancy", "ap_transcendence"]}},
            "ideology": {"active": True, "name": "Solar Faith", "ethic": "spiritualist", "strength": 780.0, "strength_share": 80.0, "momentum": 22.0, "is_authority": True},
            "technology": {"researched": {"tech_galactic_halls": 1, "tech_ideology_projection_1": 1, "tech_ideology_projection_2": 1}, "branches": {}},
        }
        ev_late = evaluate_ideology(late_snap)
        self.assertEqual(ev_late["unlocked_hall_slots"], 3)
        self.assertIn("Absolute Spiritualist", ev_late["next_action"]["title"])

        # Nomad + Willpower switches guidance to Arkship/Waystation modules.
        nomad_snap = {
            "campaign": {"dlc_summary": {"active_ids": ["willpower", "nomads"]}},
            "player": {"profile": {"is_nomad": True, "ethics": ["ethic_fanatic_materialist"]}},
            "ideology": {"active": True, "strength": 310.0, "strength_share": 60.0},
            "technology": {"researched": {"tech_galactic_halls": 1}, "branches": {}},
        }
        ev_nomad = evaluate_ideology(nomad_snap)
        self.assertTrue(ev_nomad["is_nomad"])
        self.assertIn("Arkship", ev_nomad["next_action"]["detail"])

    def test_save_parsing_willpower_ideology_and_failure_resilience(self):
        meta = (
            'version="Corona Borealis v4.6.0"\n'
            'name="Dawn Accord"\n'
            'date="2290.01.01"\n'
            'required_dlcs={\n\t"Willpower"\n}\n'
        )
        game = (
            'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
            'ideologies={\n'
            '\t5={\n\t\tname={ key="NAME_Solar_Accord" }\n\t\tethic="ethic_fanatic_egalitarian"\n'
            '\t\tstrength=420\n\t\tstrength_share=0.62\n\t\tmomentum=12.5\n\t\tauthority=0\n'
            '\t\ttenets={ "tenet_personal_accountability" }\n\t}\n'
            '\t9={\n\t\tname={ key="NAME_Foreign_Creed" }\n\t\tethic="ethic_xenophobe"\n\t\tstrength=999\n\t}\n'
            '}\n'
            'country={\n\t0={\n\t\ttype="default"\n\t\towned_planets={ }\n\t\tideology=5\n'
            '\t\tgovernment={\n\t\t\tauthority="auth_democratic"\n\t\t}\n'
            '\t\tethos={\n\t\t\tethic="ethic_fanatic_egalitarian"\n\t\t}\n'
            '\t\tresource_stockpile={ unity=1500 influence=250 }\n\t}\n}\n'
        )
        snap = parse_save_bytes(_zip_save(meta, game), "autosave.sav")
        self.assertTrue(snap["ideology"]["active"])
        self.assertEqual(snap["ideology"]["name"], "Solar Accord")
        self.assertEqual(snap["ideology"]["strength"], 420.0)
        self.assertEqual(snap["ideology"]["strength_share"], 62.0)
        self.assertEqual(snap["ideology"]["momentum"], 12.5)
        self.assertTrue(snap["ideology"]["is_authority"])
        self.assertEqual(snap["ideology"]["tenets"], ["Personal Accountability"])
        self.assertTrue(snap["ideology_guide"]["enabled"])
        # History snapshots strip static ideology_guide payload.
        self.assertNotIn("ideology_guide", public_history_snapshot(snap))

        # Corrupt / missing willpower_ideology.json does not crash evaluate_ideology().
        with mock.patch("stellaris_guide.willpower_ideology.load_ideology_catalog",
                        return_value={"thresholds": [], "tenet_slots": [], "chambers": [], "ethics": []}):
            res = evaluate_ideology(snap)
            self.assertTrue(res["enabled"])

    def test_review_regressions_sentinels_null_metrics_gestalt_and_server_history(self):
        from stellaris_guide import server
        meta = (
            'version="Corona Borealis v4.6.0"\n'
            'name="Sentinel Test"\n'
            'date="2230.01.01"\n'
            'required_dlcs={\n\t"Willpower"\n}\n'
        )
        # 1. ideology=0 and ideology=4294967295 sentinels must NOT resolve foreign ideologies={ 0={ ... } }.
        for sentinel in ("0", "4294967295"):
            game = (
                'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
                'ideologies={\n'
                '\t0={\n\t\tname={ key="NAME_Foreign_Zero" }\n\t\tethic="ethic_xenophobe"\n\t\tstrength=888\n\t}\n'
                '}\n'
                f'country={{\n\t0={{\n\t\ttype="default"\n\t\towned_planets={{ }}\n\t\tideology={sentinel}\n'
                '\t\tgovernment={\n\t\t\tauthority="auth_democratic"\n\t\t}\n'
                '\t\tethos={\n\t\t\tethic="ethic_fanatic_xenophile"\n\t\t}\n'
                '\t}\n}\n'
            )
            snap = parse_save_bytes(_zip_save(meta, game), "autosave.sav")
            self.assertFalse(snap["ideology"]["active"])
            self.assertIsNone(snap["ideology"]["name"])
            self.assertIsNone(snap["ideology"]["strength"])

        # 2. Founded ideology with strength=None / share=None must NOT prematurely claim Endgame Ready.
        unknown_metrics = {
            "campaign": {"dlc_summary": {"active_ids": ["willpower"]}},
            "player": {"profile": {"ethics": ["ethic_fanatic_materialist"]}},
            "ideology": {"active": True, "strength": None, "strength_share": None, "momentum": None},
            "technology": {"researched": {"tech_galactic_halls": 1, "tech_ideology_projection_1": 1}, "branches": {}},
        }
        ev_unk = evaluate_ideology(unknown_metrics)
        self.assertNotIn("Ready for Absolute", ev_unk["next_action"]["title"])
        self.assertIn("750+", ev_unk["next_action"]["title"])

        # 3. Gestalt + Willpower uses Gestalt copy without "Fanatic Faction".
        gestalt_snap = {
            "campaign": {"dlc_summary": {"active_ids": ["willpower"]}},
            "player": {"profile": {"is_gestalt": True, "is_machine": True}},
            "factions": [{"approval": "bad"}],  # malformed faction dict does not crash
            "technology": {"researched": {}, "branches": {}},
        }
        ev_g = evaluate_ideology(gestalt_snap)
        self.assertEqual(ev_g["detected_ethic"], "gestalt")
        self.assertNotIn("Fanatic", ev_g["next_action"]["title"])
        self.assertNotIn("Faction", ev_g["next_action"]["title"])

        # 4. server.public_history_snapshot strips ideology_guide too.
        wil = build_demo_state("willpower-460")["snapshot"]
        self.assertNotIn("ideology_guide", server.public_history_snapshot(wil))


if __name__ == "__main__":
    unittest.main()
