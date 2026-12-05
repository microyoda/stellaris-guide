"""Unit tests for Stage/War Resource Advice, Pop Growth, Smart Designations, Traditions, Relics & War Chokepoints."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts.build_web import build_web
from stellaris_guide.advice import answer_question
from stellaris_guide.chat_evidence import build_evidence_packet
from stellaris_guide.dlcs import DLC_CATALOG
from stellaris_guide.relic_guide import RELIC_GUIDE_FILE, answer_relic_opportunities, load_relic_guide
from stellaris_guide.saves import _estimate_habitability, evaluate_colony, parse_save_bytes
from stellaris_guide.strategy import compute_resource_targets, make_plan
from stellaris_guide.traditions_data import recommend_traditions_and_perks
from stellaris_guide.web_bridge import build_demo_state
from stellaris_guide.wiki_knowledge import is_valid_wiki_url

ROOT = Path(__file__).resolve().parent.parent


def _zip_save(meta: str, game: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("meta", meta)
        zf.writestr("gamestate", game)
    return buf.getvalue()


class StageAndWarResourceTests(unittest.TestCase):
    def test_early_game_prioritizes_minerals_and_checks_upstream_headroom(self):
        snap = build_demo_state("une-452")["snapshot"]
        snap["date"] = "2215.01.01"
        snap["player"]["net"]["minerals"] = 12.0
        snap["player"]["net"]["alloys"] = 10.0
        snap["player"]["net"]["food"] = 15.0
        snap["player"]["net"]["trade"] = 20.0
        for c in snap["contacts"]:
            c["wars"] = []
        targets = compute_resource_targets(snap, 2215)
        self.assertEqual(targets["mode"], "early_infrastructure")
        self.assertEqual(targets["minerals_target"], 30)

        plan = make_plan(snap, [snap], {})
        keys = [g["key"] for g in plan["goal_catalog"]]
        self.assertIn("grow:minerals", keys)
        self.assertIn("grow:alloys", keys)
        g_min = next(g for g in plan["goal_catalog"] if g["key"] == "grow:minerals")
        g_all = next(g for g in plan["goal_catalog"] if g["key"] == "grow:alloys")
        self.assertGreater(g_min["priority_score"], g_all["priority_score"])
        self.assertTrue(any("Minerals headroom" in s["action"] for s in g_all["steps"]))
        self.assertEqual(g_all["codex_concept"], "resources")

    def test_war_surge_elevates_alloys_energy_upkeep_and_frontline_chokepoint(self):
        snap = build_demo_state("une-452")["snapshot"]
        snap["date"] = "2305.01.01"
        snap["player"]["net"]["alloys"] = 80.0
        snap["player"]["net"]["energy"] = 14.0
        snap["player"]["net"]["minerals"] = 90.0
        snap["player"]["net"]["food"] = 20.0
        snap["player"]["net"]["trade"] = 30.0
        snap["player"]["naval_used"] = 140
        snap["contacts"][0]["wars"] = [{"against_player": True, "side": "attacker", "exhaustion": 12}]
        snap["border_defenses"] = {
            "status": "ready", "at_war": True, "owned_systems": 20,
            "starbase_used": 6, "starbase_capacity": 7,
            "summary": "1 frontline border chokepoint identified.",
            "chokepoints": [{
                "system_id": 42, "system": "Gomelsa", "threat": "war_front",
                "enemies": [{"name": "Commonwealth of Man", "status": "at_war"}],
                "starbase_level": "Starport", "starbase_tier": 1, "defense_modules": 1,
                "fortress_colony": "Gomelsa Prime",
                "actions": ["Upgrade Starport -> Starhold Bastion", "Fortress World: Strongholds"],
            }],
        }
        plan = make_plan(snap, [snap], {})
        self.assertEqual(plan["economy_mode"]["mode"], "war_crisis_surge")
        by_key = {g["key"]: g for g in plan["goal_catalog"]}
        self.assertIn("war:chokepoint", by_key)
        self.assertEqual(by_key["war:chokepoint"]["priority_score"], 85)
        self.assertEqual(by_key["war:chokepoint"]["codex_concept"], "starbase")
        self.assertIn("grow:alloys", by_key)
        self.assertEqual(by_key["grow:alloys"]["priority_score"], 80)
        self.assertGreaterEqual(by_key["grow:alloys"]["target"], 300)
        self.assertIn("war:energy_upkeep", by_key)
        self.assertEqual(by_key["war:energy_upkeep"]["priority_score"], 72)


class SmartDesignationAndPopGrowthTests(unittest.TestCase):
    def test_smart_designation_scores_modifiers_species_and_habitability(self):
        snap = build_demo_state("une-452")["snapshot"]
        snap["player"]["profile"]["species_traits"] = ["trait_pc_continental_preference", "trait_intelligent", "trait_thrifty"]
        snap["player"]["profile"]["climate_pref"] = "wet"
        snap["player"]["profile"]["ideal_class"] = "pc_continental"

        relic_world = {
            "id": 50, "name": "Reliquary Prime", "class": "Relic", "class_key": "pc_relic",
            "size": 15, "size_known": True, "designation": "Colony", "designation_key": "col_colony",
            "modifiers": ["wild_storms"], "deposits": {"minerals": 1, "energy": 1, "food": 0, "rare": 1},
            "stability": 65.0, "crime": 0.0, "pops": 16.0, "free_housing": 12.0, "free_amenities": 6.0,
            "jobs": [{"type": "researcher", "filled": 8.0, "capacity": 8.0, "limit": 8.0, "disabled": False}],
            "produces": {}, "upkeep": {}, "profits": {}, "building_types": [],
        }
        rec = evaluate_colony(relic_world, [relic_world], snap)
        self.assertIn("Tech-World", rec["purpose"]["recommended"])
        self.assertTrue(any("Relic World" in r for r in rec["purpose"]["reasons"]))

        harsh_world = {
            "id": 51, "name": "Frostbite", "class": "Arctic", "class_key": "pc_arctic",
            "size": 16, "size_known": True, "designation": "Colony", "designation_key": "col_colony",
            "modifiers": ["bleak"], "deposits": {},
            "stability": 60.0, "crime": 0.0, "pops": 18.0, "free_housing": 14.0, "free_amenities": 6.0,
            "jobs": [{"type": "clerk", "filled": 10.0, "capacity": 10.0, "limit": 10.0, "disabled": False}],
            "produces": {}, "upkeep": {}, "profits": {}, "building_types": [],
        }
        snap["technology"]["researched"]["tech_frontier_health"] = 1
        rec_harsh = evaluate_colony(harsh_world, [harsh_world], snap)
        self.assertEqual(rec_harsh["purpose"]["habitability"]["band"], "low")
        self.assertIn("Gene Clinics", rec_harsh["purpose"]["growth_tip"]["building"])

        young_world = {
            **relic_world, "id": 52, "name": "New Haven", "class_key": "pc_continental",
            "pops": 6.0, "free_housing": 4.0, "modifiers": [],
        }
        rec_young = evaluate_colony(young_world, [young_world], snap)
        self.assertIn("Luxury Residences", rec_young["purpose"]["growth_tip"]["building"])

    def test_chat_pop_growth_tech_clinic_vs_residence_and_smart_designation(self):
        snap = build_demo_state("une-452")["snapshot"]
        snap["technology"]["branches"]["engineering"]["alternative_ids"] = ["tech_robotic_workers"]
        tech_ans = answer_question("what is the best tech for population growth?", snap)
        self.assertIn("Robotic Workers", tech_ans)
        self.assertIn("Pick on your cards NOW", tech_ans)

        clinic_ans = answer_question("should I build luxury residence or medical center on Sirius Prime?", snap)
        self.assertIn("Luxury Residences", clinic_ans)
        self.assertIn("Sirius Prime", clinic_ans)

        desig_ans = answer_question("what is the best designation for Sirius Prime?", snap)
        self.assertIn("Smart Designation — Sirius Prime", desig_ans)
        self.assertIn("Mineral Rich", desig_ans)


class TraditionsRelicsAndBorderChokepointTests(unittest.TestCase):
    def test_traditions_war_elevation_and_slot_guardrail(self):
        snap = build_demo_state("une-452")["snapshot"]
        snap["player"]["profile"]["traditions"] = [
            "tr_discovery_adopt", "tr_expansion_adopt", "tr_prosperity_adopt",
            "tr_statecraft_adopt", "tr_harmony_adopt",
        ]
        snap["contacts"][0]["wars"] = [{"against_player": True, "side": "defender", "exhaustion": 5}]
        guide = recommend_traditions_and_perks(snap)
        self.assertTrue(guide["war_or_crisis"])
        self.assertEqual(guide["recommended_traditions"][0]["id"], "supremacy")
        self.assertIn("unyielding", [t["id"] for t in guide["recommended_traditions"]])
        self.assertIn("open Tradition tree slot", guide["slot_warning"])

    def test_relic_catalog_urls_dlcs_and_active_dig_site_warning(self):
        catalog = load_relic_guide()
        canonical_dlcs = {d["id"] for d in DLC_CATALOG}
        self.assertGreaterEqual(len(catalog), 10)
        for item in catalog:
            self.assertTrue(is_valid_wiki_url(item["wiki_url"]))
            for d in item["dlc"]:
                self.assertIn(d, canonical_dlcs)

        snap = build_demo_state("une-452")["snapshot"]
        ans = answer_relic_opportunities(snap, "which excavations give good relics?")
        self.assertIn("Kleptomaniac Rats", ans)
        self.assertIn("The Rubricator", ans)
        self.assertIn("Shard", ans)
        chat_ans = answer_question("which excavations or anomalies give good relics?", snap)
        self.assertIn("The Rubricator", chat_ans)

    def test_save_parser_species_border_chokepoints_discoveries_and_spoiler_boundary(self):
        meta = 'version="Corona Borealis v4.6.0"\ndate="2280.01.01"\nname="Terran Test"\nrequired_dlcs={\n\t"Ancient Relics Story Pack"\n}\n'
        game = (
            'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
            'species_db={\n\t5={\n\t\tclass="HUM"\n\t\ttraits={\n\t\t\ttrait="trait_pc_continental_preference"\n\t\t\ttrait="trait_industrious"\n\t\t}\n\t}\n}\n'
            'country={\n'
            '\t0={\n\t\ttype="default"\n\t\tfounder_species_ref=5\n\t\tstarbase_capacity_used=3\n\t\tstarbase_capacity=6\n'
            '\t\towned_planets={ 1 }\n'
            '\t\trelics={ "r_surveyor" }\n'
            '\t\trelations_manager={\n\t\t\trelation={\n\t\t\t\tcountry=1\n\t\t\t\tcontact=yes\n\t\t\t\tcommunications=yes\n\t\t\t\tintel=45\n\t\t\t\topinion=-85\n\t\t\t}\n\t\t}\n'
            '\t\tgovernment={\n\t\t\tauthority="auth_democratic"\n\t\t\torigin="origin_default"\n\t\t}\n'
            '\t\tethos={\n\t\t\tethic="ethic_egalitarian"\n\t\t}\n'
            '\t}\n'
            '\t1={\n\t\ttype="default"\n\t\tname={\n\t\t\tkey="Hostile Empire"\n\t\t}\n\t\tpersonality="hegemonic_imperialists"\n\t}\n'
            '\t2={\n\t\ttype="default"\n\t\tname={\n\t\t\tkey="Secret Uncontacted Empire"\n\t\t}\n\t}\n'
            '}\n'
            'war={\n\t0={\n\t\tattackers={ { country=1 } }\n\t\tdefenders={ { country=0 } }\n\t}\n}\n'
            'starbase_mgr={\n\tstarbases={\n'
            '\t\t10={\n\t\t\towner=0\n\t\t\tlevel="starbase_level_starport"\n\t\t\tmodules={ "hangar_bay" }\n\t\t}\n'
            '\t\t11={\n\t\t\towner=1\n\t\t\tlevel="starbase_level_starhold"\n\t\t}\n'
            '\t\t12={\n\t\t\towner=2\n\t\t\tlevel="starbase_level_citadel"\n\t\t}\n'
            '\t\t13={\n\t\t\towner=0\n\t\t\tlevel="starbase_level_outpost"\n\t\t}\n'
            '\t}\n}\n'
            'galactic_object={\n'
            '\t100={\n\t\tname={ key="Gomelsa" }\n\t\tstarbase=10\n\t\thyperlane={ { to=101 } }\n\t}\n'
            '\t101={\n\t\tname={ key="Enemy System" }\n\t\tstarbase=11\n\t\thyperlane={ { to=100 } }\n\t}\n'
            '\t102={\n\t\tname={ key="Quiet Edge" }\n\t\tstarbase=13\n\t\thyperlane={ { to=103 } }\n\t}\n'
            '\t103={\n\t\tname={ key="Hidden System" }\n\t\tstarbase=12\n\t\thyperlane={ { to=102 } }\n\t}\n'
            '}\n'
            'planets={\n\tplanet={\n'
            '\t\t10={\n\t\t\tname={ key="Gomelsa Prime" }\n\t\t\tcoordinate={ origin=100 }\n\t\t\tplanet_class="pc_continental"\n\t\t\tplanet_size=18\n\t\t\tcolony=1\n\t\t\ttimed_modifier={ modifier="mineral_rich" }\n\t\t}\n'
            '\t}\n}\n'
            'colony={\n\t1={\n\t\tfinal_designation="col_colony"\n\t\tstability=65\n\t\tcrime=0\n\t\tnum_sapient_pops=1600\n\t\tfree_housing=800\n\t\tfree_amenities=500\n\t}\n}\n'
            'archaeological_sites={\n\tsites={\n'
            '\t\t1={\n\t\t\ttype="site_kleptomaniac_rats"\n\t\t\tplanet=10\n\t\t\tstage=2\n\t\t\tcompleted=no\n\t\t}\n'
            '\t\t2={\n\t\t\ttype="site_secret_alien"\n\t\t\towner=2\n\t\t\tstage=1\n\t\t\tcompleted=no\n\t\t}\n'
            '\t}\n}\n'
        )
        snap = parse_save_bytes(_zip_save(meta, game), "autosave.sav")
        prof = snap["player"]["profile"]
        self.assertEqual(prof["climate_pref"], "wet")
        self.assertIn("trait_industrious", prof["species_traits"])
        self.assertIn("mineral_rich", snap["planets"][0]["modifiers"])
        self.assertIn("Mining World", snap["planets"][0]["recommendation"]["purpose"]["recommended"])

        # Owned relics & player-owned dig site parsed; uncontacted empire site excluded!
        self.assertEqual(snap["discoveries"]["owned_relics"], ["r_surveyor"])
        site_types = [s["type"] for s in snap["discoveries"]["active_sites"]]
        self.assertIn("site_kleptomaniac_rats", site_types)
        self.assertNotIn("site_secret_alien", site_types)

        # Border chokepoint detects Gomelsa vs Hostile Empire; uncontacted empire NEVER leaked!
        bd = snap["border_defenses"]
        self.assertTrue(bd["at_war"])
        self.assertEqual(len(bd["chokepoints"]), 1)
        self.assertEqual(bd["chokepoints"][0]["system"], "Gomelsa")
        self.assertEqual(bd["chokepoints"][0]["fortress_colony"], "Gomelsa Prime")
        self.assertNotIn("Secret Uncontacted Empire", json.dumps(bd))

        border_ans = answer_question("where should I build border defenses?", snap)
        self.assertIn("Gomelsa", border_ans)
        self.assertIn("Fortress World", border_ans)

    def test_relic_guide_packaging_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = build_web(Path(tmp))
            self.assertTrue((out / "py" / "stellaris_guide" / "relic_guide.py").is_file())
            self.assertTrue((out / "py" / "stellaris_guide" / "relic_guide.json").is_file())

    def test_review_regressions_raw_urls_dedup_nomads_and_war_reuse_old(self):
        # 1. Every raw URL in relic_guide.json (before fallback) must pass is_valid_wiki_url.
        raw_catalog = json.loads(RELIC_GUIDE_FILE.read_text(encoding="utf-8"))
        for entry in raw_catalog["relics"]:
            self.assertTrue(is_valid_wiki_url(entry.get("wiki_url")), f"Invalid raw wiki_url for {entry.get('id')}: {entry.get('wiki_url')}")

        # 2. Nomad make_plan & recommend_traditions_and_perks never crash when purpose is None
        #    and do not suggest planetary Mining Districts or Force of Will to Nomads.
        nomad_state = build_demo_state("nomads-452")
        nomad_snap = nomad_state["snapshot"]
        nomad_snap["player"]["net"]["minerals"] = 5.0
        nomad_snap["player"]["net"]["alloys"] = 10.0
        nomad_plan = make_plan(nomad_snap, [nomad_snap], {})
        alloy_goal = next((g for g in nomad_plan["goal_catalog"] if g["key"] == "grow:alloys"), None)
        if alloy_goal:
            self.assertFalse(any("Minerals headroom" in s["action"] for s in alloy_goal["steps"]))
        nomad_guide = recommend_traditions_and_perks(nomad_snap)
        self.assertNotIn("force_of_will", [p["id"] for p in nomad_guide["recommended_perks"]])

        # 3. Year 2300 war: zero duplicate traditions or perks, and +20% Fleet Command Limit copy.
        snap = build_demo_state("une-452")["snapshot"]
        snap["date"] = "2300.01.01"
        snap["player"]["profile"]["traditions"] = []
        snap["player"]["profile"]["ascension_perks"] = ["ap_technological_ascendancy", "ap_imperial_prerogative"]
        snap["contacts"][0]["wars"] = [{"against_player": True, "side": "attacker", "exhaustion": 10}]
        guide = recommend_traditions_and_perks(snap)
        trad_ids = [t["id"] for t in guide["recommended_traditions"]]
        perk_ids = [p["id"] for p in guide["recommended_perks"]]
        self.assertEqual(len(trad_ids), len(set(trad_ids)))
        self.assertEqual(len(perk_ids), len(set(perk_ids)))
        gfp = next((p for p in guide["recommended_perks"] if p["id"] == "galactic_force_projection"), None)
        self.assertIsNotNone(gfp)
        self.assertIn("+20% Fleet Command Limit", gfp["why"])

        # 4. Peacetime stored alloy goal upgrades target when War breaks out (reuse_old must not downgrade).
        campaign_id = snap["campaign"]["id"]
        stored = {
            f"{campaign_id}|grow:alloys": {
                "campaign": campaign_id, "baseline": 20.0, "target": 45,
                "due": 2305, "status": "active",
            }
        }
        snap["player"]["net"]["alloys"] = 40.0
        war_plan = make_plan(snap, [snap], stored)
        g_war_alloy = next(g for g in war_plan["goal_catalog"] if g["key"] == "grow:alloys")
        self.assertGreaterEqual(g_war_alloy["target"], 300)

    def test_review_regressions_chat_routes_habitability_and_evidence(self):
        snap = build_demo_state("une-452")["snapshot"]
        # Fortress world (post-slang normalization) -> border defense
        fw_ans = answer_question("should I build a fortress world on my border?", snap)
        self.assertIn("First Wall", fw_ans)

        # Specific relic aliases without exact full title
        rub_ans = answer_question("how to get rubricator?", snap)
        self.assertIn("The Rubricator", rub_ans)
        self.assertIn("Shard", rub_ans)
        wf_ans = answer_question("how do I get the war forge?", snap)
        self.assertIn("Cybrex War Forge", wf_ans)
        et_ans = answer_question("what does eternal throne do?", snap)
        self.assertIn("The Eternal Throne", et_ans)

        # General questions must NOT trigger missing_name colony errors
        for q, expected in (
            ("best tech for growing pops?", "Population Growth"),
            ("gene clinics on low habitability planets?", "Gene Clinics"),
            ("luxury residence or gene clinic for my capital?", "Luxury Residences"),
            ("best designation for a mineral rich planet?", "Colony"),
        ):
            ans = answer_question(q, snap)
            self.assertNotIn("was not found in this save", ans, f"False missing_name on: {q}")
            self.assertIn(expected, ans)

        # None-safe clinic_vs_residence answer when planet metrics are missing
        snap["planets"][0]["pops"] = None
        snap["planets"][0]["free_housing"] = None
        snap["planets"][0]["free_amenities"] = None
        none_ans = answer_question(f"luxury residence or gene clinic on {snap['planets'][0]['name']}?", snap)
        self.assertIn("unknown", none_ans)

        # Habitability: Aquatic on Ocean = 100%; Lithoid on Tomb = 50% (not 100%)
        aq_hab = _estimate_habitability(
            {"class": "Ocean", "class_key": "pc_ocean", "modifiers": []},
            {"climate_pref": "wet", "ideal_class": "pc_ocean", "species_traits": ["trait_aquatic"]},
        )
        self.assertEqual(aq_hab["pct_est"], 100)
        lith_tomb = _estimate_habitability(
            {"class": "Tomb", "class_key": "pc_nuked", "modifiers": []},
            {"climate_pref": "dry", "ideal_class": "pc_desert", "species_class": "LITHOID", "species_traits": ["trait_lithoid"]},
        )
        self.assertEqual(lith_tomb["pct_est"], 50)
        # Individualist Machine gets Machine Assembly Plant advice
        ind_machine_snap = build_demo_state("une-452")["snapshot"]
        ind_machine_snap["player"]["profile"]["is_machine"] = False
        ind_machine_snap["player"]["profile"]["species_class"] = "MACHINE"
        rec_ind = evaluate_colony(ind_machine_snap["planets"][0], ind_machine_snap["planets"], ind_machine_snap)
        self.assertIn("Machine Assembly", rec_ind["purpose"]["growth_tip"]["building"])

        # Chat evidence packet includes spoiler-safe border chokepoints and discoveries
        snap_ev = build_demo_state("une-452")["snapshot"]
        snap_ev["border_defenses"] = {
            "status": "ready", "at_war": True,
            "chokepoints": [{"system": "Gomelsa", "threat": "war_front", "starbase_level": "Starport", "defense_modules": 1, "enemies": [], "actions": []}],
        }
        pkt_war = build_evidence_packet(snap_ev, {}, "how do I fortify my border?", "ships")
        self.assertTrue(any(v.get("kind") == "border_chokepoint" for v in pkt_war["references"].values()))
        pkt_exp = build_evidence_packet(snap_ev, {}, "which relics and dig sites do I have?", "main")
        self.assertTrue(any(v.get("kind") == "discoveries" for v in pkt_exp["references"].values()))

    def test_real_4x_starbases_unquoted_modules_uncolonized_dig_site_and_malformed_sections(self):
        meta = 'version="Corona Borealis v4.6.0"\ndate="2275.01.01"\nname="Cygnus 4x"\n'
        game = (
            'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
            'country={\n'
            '\t0={\n\t\ttype="default"\n\t\tstarbase_capacity_used=2\n\t\tstarbase_capacity=6\n'
            '\t\towned_planets={ 1 }\n'
            '\t\trelations_manager={\n\t\t\trelation={\n\t\t\t\tcountry=1\n\t\t\t\tcontact=yes\n\t\t\t\trelation_current=-85\n\t\t\t}\n\t\t}\n'
            '\t\tintel_manager={\n\t\t\tintel={\n\t\t\t\t{ 1 { intel=40 } }\n\t\t\t}\n\t\t}\n'
            '\t}\n'
            '\t1={\n\t\ttype="default"\n\t\tname={ key="Hostile Neighbor" }\n\t\tpersonality="hegemonic_imperialists"\n\t}\n'
            '}\n'
            'starbase_mgr={\n\tstarbases={\n'
            '\t\t99={\n\t\t\towner=0\n\t\t\tlevel="orbital_ring_tier_1"\n\t\t}\n'
            '\t\t10={\n\t\t\towner=0\n\t\t\tlevel="starbase_level_starhold"\n\t\t\tmodules={ 0=hangar_bay 1=missile_battery }\n\t\t}\n'
            '\t\t11={\n\t\t\towner=1\n\t\t\tlevel="starbase_level_starport"\n\t\t}\n'
            '\t}\n}\n'
            'galactic_object={\n'
            '\t100={\n\t\tname={ key="Bastion Gate" }\n\t\tstarbases={ 99 10 }\n\t\tplanet=10\n\t\tplanet=19\n\t\thyperlane={ { to=101 } }\n\t}\n'
            '\t101={\n\t\tname={ key="Hostile Reach" }\n\t\tstarbases={ 11 }\n\t\thyperlane={ { to=100 } }\n\t}\n'
            '}\n'
            'planets={\n\tplanet={\n'
            '\t\t10={\n\t\t\tname={ key="Gate Prime" }\n\t\t\tcoordinate={ origin=100 }\n\t\t\tplanet_class="pc_ocean"\n\t\t\tplanet_size=16\n\t\t\tcolony=1\n\t\t\tmodifiers={ "lush_planet" }\n\t\t}\n'
            '\t}\n}\n'
            'colony={\n\t1={\n\t\tfinal_designation="col_colony"\n\t\tstability=70\n\t\tcrime=0\n\t\tnum_sapient_pops=1400\n\t\tfree_housing=1000\n\t\tfree_amenities=600\n\t}\n}\n'
            'archaeological_sites={\n\tsites={\n'
            '\t\t7={\n\t\t\ttype="site_kleptomaniac_rats"\n\t\t\tplanet=19\n\t\t\tcurrent_stage=3\n\t\t\tcompleted=no\n\t\t}\n'
            '\t\t8={\n\t\t\ttype="site_foreign_dig"\n\t\t\towner=1\n\t\t\tplanet=19\n\t\t\tcurrent_stage=1\n\t\t\tcompleted=no\n\t\t}\n'
            '\t}\n}\n'
        )
        snap = parse_save_bytes(_zip_save(meta, game), "real4x.sav")
        bd = snap["border_defenses"]
        self.assertEqual(bd["status"], "ready")
        self.assertFalse(bd["at_war"])
        self.assertEqual(len(bd["chokepoints"]), 1)
        cp = bd["chokepoints"][0]
        self.assertEqual(cp["system"], "Bastion Gate")
        self.assertEqual(cp["threat"], "hostile_border")
        self.assertEqual(cp["starbase_level"], "Starhold")
        self.assertEqual(cp["defense_modules"], 2)
        self.assertIn("lush_planet", snap["planets"][0]["modifiers"])

        # Uncolonized planet=19 dig site inside player system 100 is detected with current_stage=3;
        # foreign-owned site=8 on same planet is excluded!
        active = snap["discoveries"]["active_sites"]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["type"], "site_kleptomaniac_rats")
        self.assertEqual(active[0]["stage"], 3)
        self.assertEqual(active[0]["location"], "Bastion Gate")

        # Truncated/malformed optional deposit & archaeological_sites blocks degrade gracefully without crashing.
        broken_game = game + 'deposit={\n\t1={ type="d_rich_mountain" \n'
        snap_broken = parse_save_bytes(_zip_save(meta, broken_game), "broken_optional.sav")
        self.assertEqual(snap_broken["empire"], "Cygnus 4x")


if __name__ == "__main__":
    unittest.main()
