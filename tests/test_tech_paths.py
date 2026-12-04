"""Unit tests for Gameplay Tech Paths, Ascension overlays, dynamic T1-T5 gates, and /api/tech-plan."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from stellaris_guide import server
from stellaris_guide.tech_paths import (
    detect_gameplay_profile,
    evaluate_tech_plan,
    frontier_tier_gates,
    load_tech_paths,
)
from stellaris_guide.technology import focus_path
from stellaris_guide.web_bridge import build_demo_state, load_tech_graph, web_tech_plan


class TechPathsTests(unittest.TestCase):
    def test_all_tech_paths_ids_exist_in_bundled_graph(self):
        rules, _, _, _ = load_tech_graph()
        data = load_tech_paths()
        self.assertGreaterEqual(len(data["playstyles"]), 9)
        self.assertGreaterEqual(len(data["ascensions"]), 6)
        for ps in data["playstyles"]:
            for m in ps["milestones"]:
                self.assertIn(m["id"], rules, f"Missing milestone {m['id']} in {ps['id']}")
                if m.get("fallback"):
                    self.assertIn(m["fallback"], rules, f"Missing fallback {m['fallback']} in {ps['id']}")
            for area, tids in ps["priority_techs"].items():
                for tid in tids:
                    self.assertIn(tid, rules, f"Missing priority {tid} in {ps['id']}:{area}")
        for asc in data["ascensions"]:
            for m in asc["milestones"]:
                self.assertIn(m["id"], rules, f"Missing ascension milestone {m['id']}")
                if m.get("machine_alt"):
                    self.assertIn(m["machine_alt"], rules)
            for tid in asc["priority_techs"]:
                self.assertIn(tid, rules)

    def test_detect_gameplay_profile_across_archetypes(self):
        cases = [
            ({"player": {"profile": {"is_nomad": True}}}, "nomad"),
            ({"player": {"profile": {"shipset_kind": "biological"}}}, "bio_fleet"),
            ({"player": {"profile": {"ascension_perks": ["ap_cosmogenesis"]}}}, "crisis"),
            ({"player": {"profile": {"ascension_perks": ["ap_master_builders"]}}}, "megastructures"),
            ({"player": {"profile": {"ideology_active": "willpower"}}}, "trade_ideology"),
            ({"player": {"profile": {"ethics": ["ethic_fanatic_militarist"]}}}, "military"),
            ({"player": {"colonies": 9, "profile": {}}}, "wide_economy"),
            ({"player": {"colonies": 3, "profile": {"ethics": ["ethic_materialist"]}}}, "tall_tech"),
            ({"player": {"colonies": 4, "profile": {}}}, "balanced"),
        ]
        for snap, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(detect_gameplay_profile(snap)["playstyle"], expected)

        # Ascension detection checks.
        self.assertEqual(detect_gameplay_profile({"player": {"profile": {"ethics": ["ethic_spiritualist"]}}})["ascension"], "psionic")
        self.assertEqual(detect_gameplay_profile({"player": {"profile": {"is_machine": True}}})["ascension"], "synthetic")
        self.assertEqual(detect_gameplay_profile({"player": {"profile": {"ascension_perks": ["ap_the_flesh_is_weak"]}}})["ascension"], "cybernetic")
        self.assertEqual(detect_gameplay_profile({"player": {"profile": {"is_hive": True}}})["ascension"], "biological")

    def test_dynamic_frontier_tier_gates_advance_from_t2_to_t5(self):
        rules, gates, _, _ = load_tech_graph()
        t1_phy = [k for k, v in rules.items() if v.get("area") == "physics" and v.get("tier") == 1][:6]
        t2_phy = [k for k, v in rules.items() if v.get("area") == "physics" and v.get("tier") == 2][:6]
        t3_phy = [k for k, v in rules.items() if v.get("area") == "physics" and v.get("tier") == 3][:2]

        snap_t2 = {"technology": {"researched": {k: 1 for k in t1_phy[:3]}, "branches": {"physics": {"alternative_ids": [t1_phy[4]]}}}}
        g2 = frontier_tier_gates(snap_t2, rules, gates)["physics"]
        self.assertEqual(g2["tier"], 2)
        self.assertEqual(g2["status"], "closed")
        self.assertEqual(g2["count"], 3)
        self.assertEqual(g2["on_cards"][0]["id"], t1_phy[4])

        # Once 6 T1 and 6 T2 are researched, frontier advances to Tier 4 (tracking T3 count = 2 / 6)!
        snap_t4 = {"technology": {"researched": {k: 1 for k in (t1_phy + t2_phy + t3_phy)}, "branches": {"physics": {"alternative_ids": []}}}}
        g4 = frontier_tier_gates(snap_t4, rules, gates)["physics"]
        self.assertEqual(g4["tier"], 4)
        self.assertEqual(g4["prev_tier"], 3)
        self.assertEqual(g4["count"], 2)
        self.assertEqual(g4["status"], "closed")

        # Modded save marks gate status as unverified.
        snap_mod = {**snap_t4, "campaign": {"mods": ["custom_tech"]}}
        self.assertEqual(frontier_tier_gates(snap_mod, rules, gates)["physics"]["status"], "unverified")

    def test_crisis_dlc_fallback_bio_ship_and_nomad_scoring(self):
        rules, gates, _, _ = load_tech_graph()
        # 1. Crisis without Machine Age uses base/Apocalypse fallbacks; with Machine Age keeps Cosmogenesis.
        snap_no_ma = {
            "version": "Corona Borealis v4.6.0",
            "campaign": {"required_dlcs": ["Apocalypse"], "mods": []},
            "player": {"net": {"energy": 40, "minerals": 40, "food": 20, "alloys": 30}, "profile": {}},
            "technology": {"researched_status": "complete", "researched": {}, "branches": {
                "physics": {"alternative_ids": ["tech_zero_point_power", "tech_lasers_3"]},
                "society": {"alternative_ids": ["tech_colonial_centralization", "tech_doctrine_navy_size_2"]},
                "engineering": {"alternative_ids": ["tech_alloys_2", "tech_autocannons_2"]},
            }},
        }
        plan_no_ma = evaluate_tech_plan(snap_no_ma, rules, gates, playstyle="crisis", ascension="psionic")
        rm_ids = [m["id"] for m in plan_no_ma["roadmap"]]
        self.assertIn("tech_colossus", rm_ids)
        self.assertNotIn("tech_cosmogenesis_world", rm_ids)
        self.assertNotIn("tech_cosmogenesis_battlecruiser", rm_ids)
        self.assertIn("tech_precognition_interface", rm_ids)
        self.assertTrue(any(m["is_ascension"] for m in plan_no_ma["roadmap"]))

        snap_with_ma = {**snap_no_ma, "campaign": {"required_dlcs": ["The Machine Age"], "mods": []}}
        plan_with_ma = evaluate_tech_plan(snap_with_ma, rules, gates, playstyle="crisis", ascension="none")
        ma_ids = [m["id"] for m in plan_with_ma["roadmap"]]
        self.assertIn("tech_cosmogenesis_world", ma_ids)
        self.assertIn("tech_cosmogenesis_battlecruiser", ma_ids)

        # 2. Bio-Ship penalizes mechanical destroyers and boosts Harbingers in Society.
        bio_snap = {
            "version": "Cygnus v4.5.2",
            "campaign": {"required_dlcs": ["BioGenesis"], "mods": []},
            "player": {"net": {"energy": 30, "minerals": 30, "food": 40}, "profile": {"shipset_kind": "biological", "is_hive": True, "is_gestalt": True, "uses_consumer_goods": False}},
            "technology": {"researched_status": "complete", "researched": {"tech_weavers": 1}, "branches": {
                "physics": {"alternative_ids": ["tech_antimatter_power"]},
                "society": {"alternative_ids": ["tech_harbingers", "tech_gene_tailoring"]},
                "engineering": {"alternative_ids": ["tech_starbase_4", "tech_destroyers"]},
            }},
        }
        bio_plan = evaluate_tech_plan(bio_snap, rules, gates, playstyle="auto", ascension="auto")
        self.assertEqual(bio_plan["active_playstyle"], "bio_fleet")
        eng_scores = {c["id"]: c for c in bio_plan["card_scores"]["engineering"]}
        self.assertTrue(eng_scores["tech_destroyers"]["dilute"])
        self.assertTrue(eng_scores["tech_starbase_4"]["recommended"])
        soc_scores = {c["id"]: c for c in bio_plan["card_scores"]["society"]}
        self.assertTrue(soc_scores["tech_harbingers"]["recommended"])

        # 3. Nomad penalizes settled tech_colonial_centralization and prioritizes Arkship Tier 2.
        nomad_snap = {
            "version": "Cygnus v4.5.2",
            "campaign": {"required_dlcs": ["Nomads"], "mods": []},
            "player": {"net": {"energy": 30, "minerals": 30}, "profile": {"is_nomad": True}},
            "technology": {"researched_status": "complete", "researched": {"tech_arkship_construction": 1}, "branches": {
                "physics": {"alternative_ids": ["tech_science_arkship"]},
                "society": {"alternative_ids": ["tech_civilian_arkship", "tech_colonial_centralization"]},
                "engineering": {"alternative_ids": ["tech_arkship_tier_2", "tech_housing_2"]},
            }},
        }
        nomad_plan = evaluate_tech_plan(nomad_snap, rules, gates)
        self.assertEqual(nomad_plan["active_playstyle"], "nomad")
        soc_nomad = {c["id"]: c for c in nomad_plan["card_scores"]["society"]}
        self.assertTrue(soc_nomad["tech_colonial_centralization"]["dilute"])
        self.assertTrue(soc_nomad["tech_civilian_arkship"]["recommended"])

        # 4. Machine Gestalt skips Food techs and uses Machine Ascension alternates.
        mach_snap = {
            "version": "Cygnus v4.5.2",
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"net": {"food": -30, "energy": 30}, "profile": {"is_machine": True, "is_gestalt": True, "uses_food": False, "uses_consumer_goods": False}},
            "technology": {"researched_status": "complete", "researched": {}, "branches": {
                "physics": {"alternative_ids": []},
                "society": {"alternative_ids": ["tech_food_processing_1", "tech_colonial_centralization"]},
                "engineering": {"alternative_ids": []},
            }},
        }
        mach_plan = evaluate_tech_plan(mach_snap, rules, gates, playstyle="tall_tech", ascension="synthetic")
        self.assertIn("tech_robomodding_m", [m["id"] for m in mach_plan["roadmap"]])
        soc_mach = {c["id"]: c for c in mach_plan["card_scores"]["society"]}
        self.assertTrue(soc_mach["tech_food_processing_1"]["dilute"])

        # 5. Failure / malformed input falls back gracefully without crashing.
        bad_plan = evaluate_tech_plan({}, rules, gates, playstyle="nonexistent", ascension="bogus")
        self.assertEqual(bad_plan["selected_playstyle"], "auto")
        self.assertEqual(bad_plan["selected_ascension"], "auto")

    def test_focus_path_places_bio_ships_in_society(self):
        fake_tree = {
            "tech_maulers": (),
            "tech_weavers": ("tech_maulers",),
            "tech_harbingers": ("tech_weavers",),
            "tech_starbase_3": (),
        }
        with mock.patch("stellaris_guide.technology.definitions", return_value=fake_tree):
            soc = focus_path("synthetic", "society", {"tech_maulers"}, "", ["tech_weavers"], {},
                             profile={"shipset_kind": "biological"})
            eng = focus_path("synthetic", "engineering", set(), "", ["tech_starbase_3"], {},
                             profile={"shipset_kind": "biological"})
        self.assertEqual(soc["target_id"], "tech_weavers")
        self.assertEqual(eng["target_id"], "tech_starbase_3")

    def test_demo_states_and_web_tech_plan_expose_gameplay_plan(self):
        from stellaris_guide.web_bridge import public_snapshot
        for preset in ("une-452", "willpower-460", "gestalt-452", "nomads-452"):
            state = build_demo_state(preset)
            self.assertEqual(state["demo_preset"], preset)
            plan = state["snapshot"]["technology"]["overview"]["plan"]
            self.assertTrue(plan["roadmap"])
            self.assertIn("card_scores", plan)
            # Raw vs public_snapshot must not drift in auto-detected playstyle (spoiler safety).
            recomputed = web_tech_plan(public_snapshot(state["snapshot"], spoilers_active=False))
            self.assertEqual(recomputed["plan"]["detected_playstyle"], plan["detected_playstyle"])
        une = build_demo_state("une-452")["snapshot"]
        switched = web_tech_plan(une, playstyle="megastructures", ascension="cybernetic")
        self.assertEqual(switched["plan"]["active_playstyle"], "megastructures")
        self.assertEqual(switched["plan"]["active_ascension"], "cybernetic")

    def test_review_regressions_spoiler_capstones_dilute_modded_and_corrupt_json(self):
        rules, gates, _, _ = load_tech_graph()
        # 1. Hidden rival military power does NOT leak into detect_gameplay_profile; active war DOES trigger military.
        hidden_rival = {
            "player": {"colonies": 3, "military": 1000, "profile": {"ethics": ["ethic_materialist"]}},
            "contacts": [{"id": 2, "military": 99999, "relation": {"hostile": True}, "wars": []}],
        }
        self.assertEqual(detect_gameplay_profile(hidden_rival)["playstyle"], "tall_tech")
        active_war = {
            **hidden_rival,
            "contacts": [{"id": 2, "relation": {"hostile": True}, "wars": [{"against_player": True}]}],
        }
        self.assertEqual(detect_gameplay_profile(active_war)["playstyle"], "military")

        # 2. Capstones (tech_mega_engineering & 3rd ascension tech_synthetic_workers) stay visible via smart windowing.
        mega_snap = {
            "version": "Corona Borealis v4.6.0",
            "campaign": {"required_dlcs": ["The Machine Age"], "mods": []},
            "player": {"net": {"energy": 40, "minerals": 40}, "profile": {"ethics": ["ethic_materialist"]}},
            "technology": {"researched_status": "complete", "researched": {"tech_zero_point_power": 1, "tech_droid_workers": 1}, "branches": {}},
        }
        mega_plan = evaluate_tech_plan(mega_snap, rules, gates, playstyle="megastructures", ascension="synthetic")
        rm_map = {m["id"]: m for m in mega_plan["roadmap"]}
        self.assertIn("tech_mega_engineering", rm_map)
        self.assertIn("tech_synthetic_workers", rm_map)
        # tech_mega_engineering has unmet one_of gateways even with Zero-Point Power researched -> state == "blocked".
        self.assertEqual(rm_map["tech_mega_engineering"]["state"], "blocked")

        # 3. Dilute cards can NEVER be marked recommended: True simultaneously.
        nomad_cyber = {
            "version": "Cygnus v4.5.2",
            "campaign": {"required_dlcs": ["Nomads"], "mods": []},
            "player": {"net": {"energy": 40}, "profile": {"is_nomad": True}},
            "technology": {"researched_status": "complete", "researched": {}, "branches": {
                "society": {"alternative_ids": ["tech_colonial_centralization"]},
            }},
        }
        nc_plan = evaluate_tech_plan(nomad_cyber, rules, gates, playstyle="nomad", ascension="cybernetic")
        soc_c = nc_plan["card_scores"]["society"][0]
        self.assertTrue(soc_c["dilute"])
        self.assertFalse(soc_c["recommended"])

        # 4. Weapon-line deck dilution flags unrelated weapon line when player has active focus.
        wep_snap = {
            "version": "Cygnus v4.5.2",
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"net": {"energy": 40, "minerals": 40, "alloys": 40}, "profile": {}},
            "technology": {
                "researched_status": "complete",
                "researched": {"tech_missiles_1": 1, "tech_missiles_2": 1, "tech_missiles_3": 1},
                "branches": {"engineering": {"alternative_ids": ["tech_autocannons_2", "tech_alloys_2"]}},
            },
        }
        wep_plan = evaluate_tech_plan(wep_snap, rules, gates, playstyle="military", ascension="none")
        eng_w = {c["id"]: c for c in wep_plan["card_scores"]["engineering"]}
        self.assertTrue(eng_w["tech_autocannons_2"]["dilute"])
        self.assertFalse(eng_w["tech_autocannons_2"]["recommended"])
        self.assertTrue(eng_w["tech_alloys_2"]["recommended"])

        # 5. Modded frontier tier gate tracks real frontier tier past Tier 2 while keeping status="unverified".
        t1_phy = [k for k, v in rules.items() if v.get("area") == "physics" and v.get("tier") == 1][:6]
        t2_phy = [k for k, v in rules.items() if v.get("area") == "physics" and v.get("tier") == 2][:6]
        mod_snap = {"campaign": {"mods": ["mod_a"]}, "technology": {"researched": {k: 1 for k in (t1_phy + t2_phy)}, "branches": {}}}
        mod_gate = frontier_tier_gates(mod_snap, rules, gates)["physics"]
        self.assertEqual(mod_gate["tier"], 4)
        self.assertEqual(mod_gate["status"], "unverified")

        # 6. Missing / corrupt tech_paths.json does not crash evaluate_tech_plan().
        with mock.patch("stellaris_guide.tech_paths.load_tech_paths", return_value={"playstyles": [], "ascensions": [], "weapon_lines": {}}):
            empty_plan = evaluate_tech_plan({}, rules, gates)
            self.assertEqual(empty_plan["active_playstyle"], "balanced")
            self.assertEqual(empty_plan["active_ascension"], "none")

    def test_server_tech_plan_endpoint_auth_validation_and_persistence(self):
        cid = "0123456789abcdef"
        snap = build_demo_state("une-452")["snapshot"]
        snap["campaign"]["id"] = cid

        def post(body, token=None, local=True):
            replies = []
            headers = {"Host": "127.0.0.1:1234", "X-Guide-Token": token or ""}
            req = SimpleNamespace(
                path="/api/tech-plan", headers=headers, host_is_local=lambda: local,
                read_body=lambda: body,
                send_json=lambda payload, status=200: replies.append((status, payload)),
            )
            server.Handler.do_POST(req)
            return replies[-1]

        with tempfile.TemporaryDirectory() as folder:
            prefs_file = Path(folder) / "tech-prefs.json"
            with mock.patch.dict(server.STATE, {"snapshot": snap}), \
                 mock.patch.object(server, "CONFIG_DIR", Path(folder)), \
                 mock.patch.object(server, "TECH_PREFS_PATH", prefs_file):
                # Missing token or non-local host -> 403.
                self.assertEqual(post({"campaign_id": cid, "playstyle": "crisis", "ascension": "psionic"})[0], 403)
                self.assertEqual(post({"campaign_id": cid, "playstyle": "crisis"}, token=server.TOKEN, local=False)[0], 403)
                # Wrong campaign / invalid playstyle / invalid ascension / non-string values -> 400.
                self.assertEqual(post({"campaign_id": "fedcba9876543210", "playstyle": "crisis"}, token=server.TOKEN)[0], 400)
                self.assertEqual(post({"campaign_id": cid, "playstyle": "invalid_mode"}, token=server.TOKEN)[0], 400)
                self.assertEqual(post({"campaign_id": cid, "playstyle": "crisis", "ascension": "invalid_asc"}, token=server.TOKEN)[0], 400)
                self.assertEqual(post({"campaign_id": cid, "playstyle": [], "ascension": False}, token=server.TOKEN)[0], 400)
                # Pre-seed 155 entries -> LRU cap strictly <= 150.
                seeded = {f"{i:016x}": {"playstyle": "balanced", "ascension": "auto"} for i in range(155)}
                prefs_file.write_text(json.dumps(seeded), encoding="utf-8")
                # Valid update -> 200 & persisted within 150-entry cap.
                status, payload = post({"campaign_id": cid, "playstyle": "crisis", "ascension": "psionic"}, token=server.TOKEN)
                self.assertEqual(status, 200)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["overview"]["plan"]["active_playstyle"], "crisis")
                self.assertEqual(payload["overview"]["plan"]["active_ascension"], "psionic")
                self.assertEqual(server.tech_prefs_for(snap), {"playstyle": "crisis", "ascension": "psionic"})
                saved_disk = json.loads(prefs_file.read_text(encoding="utf-8"))
                self.assertLessEqual(len(saved_disk), 150)
                self.assertIn(cid, saved_disk)


if __name__ == "__main__":
    unittest.main()
