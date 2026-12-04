"""Tests for Layer 1 game rules, profile/species tightening, Nomad separation, outcomes, feedback & demos."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from stellaris_guide.dlcs import active_dlcs
from stellaris_guide.game_rules import (
    check_eligibility,
    diff_rules,
    empire_type_tag,
    installed_game_rules,
    load_bundled_game_rules,
    suggest_action,
)
from stellaris_guide.playbooks import load_playbooks, match_playbook
from stellaris_guide.saves import parse_save_bytes, planet_recommendation
from stellaris_guide.server import record_feedback
from stellaris_guide.strategy import make_plan, resource_steps
from stellaris_guide.ui_menus import (
    apply_partial_patch,
    installed_sidebar_shortcuts,
    load_menu_graph,
    resolve_menu_path,
)
from stellaris_guide.web_bridge import (
    build_demo_state,
    generate_static_demo_bundle,
    list_demo_presets,
    list_selectable_dlcs,
)


def _zip_save(meta: str, game: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("meta", meta)
        zf.writestr("gamestate", game)
    return buf.getvalue()


META_452 = 'version="Cygnus v4.5.2"\ndate="2250.01.01"\nname="Test Empire"\nrequired_dlcs={\n\t"Apocalypse"\n\t"Overlord"\n}\n'


class ProfileSpeciesAndNomadTests(unittest.TestCase):
    def test_individualist_machine_and_lithoid_species_detection(self):
        for sp_class in ("MACHINE", "LITHOID"):
            game = (
                'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
                f'species_db={{\n\t7={{\n\t\tclass="{sp_class}"\n\t}}\n}}\n'
                'country={\n\t0={\n\t\ttype="default"\n\t\tfounder_species_ref=7\n'
                '\t\tgovernment={\n\t\t\tauthority="auth_democratic"\n\t\t\torigin="origin_default"\n\t\t}\n'
                '\t\tethos={\n\t\t\tethic="ethic_egalitarian"\n\t\t}\n'
                '\t}\n}\n'
            )
            snap = parse_save_bytes(_zip_save(META_452, game), "autosave.sav")
            prof = snap["player"]["profile"]
            self.assertEqual(prof["species_class"], sp_class)
            self.assertEqual(prof["profile_confidence"], "verified")
            self.assertFalse(prof["is_gestalt"])
            self.assertFalse(prof["uses_food"])
            self.assertTrue(prof["uses_consumer_goods"])

    def test_missing_authority_and_malformed_species_falls_back_to_unknown(self):
        game = (
            'player={\n\t0={\n\t\tcountry=0\n\t}\n}\n'
            'species_db={\n\t99={}\n}\n'
            'country={\n\t0={\n\t\ttype="default"\n\t\tfounder_species_ref=7\n\t}\n}\n'
        )
        snap = parse_save_bytes(_zip_save(META_452, game), "autosave.sav")
        prof = snap["player"]["profile"]
        self.assertIsNone(prof["species_class"])
        self.assertEqual(prof["profile_confidence"], "unknown")

    def test_planet_recommendation_profile_variants_and_nomad_separation(self):
        colony = {"id": 1, "name": "Sirius", "free_amenities": -8.0, "free_housing": 4.0,
                  "stability": 44.0, "designation_key": "col_colony"}
        ind_snap = {"player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                               "profile": {"is_gestalt": False, "is_machine": False, "is_hive": False, "is_nomad": False}},
                    "campaign": {"required_dlcs": [], "mods": []},
                    "technology": {"researched_status": "complete", "researched": {}}}
        ind_rec = planet_recommendation(colony, {}, snapshot=ind_snap)
        self.assertIn("Holo-Theatres", ind_rec["action"])
        self.assertIn("Sirius", ind_rec["ui_path"])
        self.assertEqual(ind_rec["eligibility"]["status"], "ready")

        mach_snap = {"player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                                "profile": {"is_gestalt": True, "is_machine": True, "is_hive": False, "is_nomad": False}},
                     "campaign": {"required_dlcs": [], "mods": []},
                     "technology": {"researched_status": "complete", "researched": {}}}
        mach_rec = planet_recommendation(colony, {}, snapshot=mach_snap)
        self.assertIn("Maintenance Depot", mach_rec["action"])
        self.assertNotIn("faction", mach_rec["action"].lower())

        hive_snap = {"player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                                "profile": {"is_gestalt": True, "is_machine": False, "is_hive": True, "is_nomad": False}},
                     "campaign": {"required_dlcs": [], "mods": []},
                     "technology": {"researched_status": "complete", "researched": {}}}
        hive_rec = planet_recommendation(colony, {}, snapshot=hive_snap)
        self.assertIn("Hive Warren", hive_rec["action"])

        nomad_snap = build_demo_state("nomads-452")["snapshot"]
        nomad_snap["planets"] = [{**colony, "recommendation": {"level": "urgent", "title": "Urgent", "action": "x", "reason": "y"}}]
        nomad_plan = make_plan(nomad_snap, [nomad_snap], {})
        self.assertFalse(any(g["key"].startswith("colony:") for g in nomad_plan["goals"]))
        steps = resource_steps(nomad_snap, "energy")
        self.assertTrue(any("Arkship" in s["action"] for s in steps))


class Layer1GameRulesTests(unittest.TestCase):
    def test_bundled_rules_and_preflight_states(self):
        rules = load_bundled_game_rules()
        self.assertIn("building_holo_theatres", rules)
        self.assertIn("district_mining", rules)
        self.assertIn("capacity_subsidies", rules)
        self.assertIn("arkship_weapon_preference", rules)

        base_snap = {
            "campaign": {"required_dlcs": ["Apocalypse"], "mods": []},
            "player": {
                "stock": {"minerals": 600}, "stock_known": {"minerals": True},
                "profile": {"is_gestalt": False, "is_machine": False, "is_hive": False, "is_nomad": False},
            },
            "technology": {"researched_status": "complete", "researched": {}},
        }
        self.assertEqual(check_eligibility("building_holo_theatres", base_snap)["status"], "ready")
        self.assertEqual(check_eligibility("building_maintenance_depot", base_snap)["status"], "blocked_profile")
        self.assertEqual(check_eligibility("capacity_subsidies", base_snap)["status"], "blocked_tech")
        self.assertEqual(check_eligibility("unknown_rule_xyz", base_snap)["status"], "unverified")

        poor_snap = {**base_snap, "player": {**base_snap["player"], "stock": {"minerals": 120}}}
        poor = check_eligibility("building_holo_theatres", poor_snap)
        self.assertEqual(poor["status"], "insufficient_resources")
        self.assertEqual(poor["shortfall"]["minerals"], 280.0)

        nomad_no_dlc = {
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"stock": {}, "stock_known": {}, "profile": {"is_nomad": True}},
            "technology": {"researched_status": "complete", "researched": {}},
        }
        self.assertEqual(check_eligibility("arkship_weapon_preference", nomad_no_dlc)["status"], "blocked_dlc")

        modded = {**base_snap, "campaign": {"required_dlcs": ["Apocalypse"], "mods": ["some_mod"]}}
        self.assertTrue(check_eligibility("building_holo_theatres", modded)["mod_caveat"])

    def test_local_install_extractor_and_failure_guards(self):
        installed_game_rules.cache_clear()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bdir = root / "common" / "buildings"
            bdir.mkdir(parents=True)
            (bdir / "07_amenity.txt").write_text(
                'building_holo_theatres = {\n'
                '  resources = {\n    cost = { minerals = 450 }\n    upkeep = { energy = 3 }\n  }\n'
                '  prerequisites = { "tech_holo_entertainment" }\n'
                '}\n',
                encoding="utf-8",
            )
            extracted = installed_game_rules(str(root))
            self.assertEqual(extracted["building_holo_theatres"]["cost"]["minerals"], 450.0)
            self.assertEqual(extracted["building_holo_theatres"]["requires_tech"], ["tech_holo_entertainment"])

            snap = {
                "campaign": {"required_dlcs": [], "mods": []},
                "player": {"stock": {"minerals": 500}, "stock_known": {"minerals": True},
                           "profile": {"is_gestalt": False, "is_nomad": False}},
                "technology": {"researched_status": "complete", "researched": {}},
            }
            elig = check_eligibility("building_holo_theatres", snap, game_dir=str(root))
            self.assertEqual(elig["status"], "blocked_tech")
            self.assertEqual(elig["source"], "local_install")

            # Oversized file must fail closed.
            (bdir / "huge.txt").write_bytes(b"a" * 1_100_000)
            installed_game_rules.cache_clear()
            self.assertEqual(installed_game_rules(str(root)), {})

        # Non-existent path returns empty cleanly.
        self.assertEqual(installed_game_rules("Z:/definitely/does/not/exist"), {})

        report = diff_rules(
            {"a": {"cost": {"minerals": 400}}, "b": {"cost": {}}},
            {"a": {"cost": {"minerals": 500}}, "c": {"cost": {}}},
        )
        self.assertEqual(report["added"], ["c"])
        self.assertEqual(report["removed"], ["b"])
        self.assertEqual(report["changed"], [{"id": "a", "fields": ["cost"]}])

    def test_graph_traversal_tech_route_link(self):
        snap = {
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                       "profile": {"is_nomad": True}},
            "technology": {"researched_status": "complete", "researched": {}},
        }
        action = suggest_action("energy", snap, planet=None)
        self.assertIsNotNone(action)
        self.assertEqual(action["tech_route_target"], "tech_power_hub_1")


class PlaybooksOutcomesFeedbackAndDemoTests(unittest.TestCase):
    def test_playbook_ui_path_variants_and_validation(self):
        records = {r["id"]: r for r in load_playbooks()}
        une = build_demo_state("une-452")["snapshot"]
        gestalt = build_demo_state("gestalt-452")["snapshot"]
        nomad = build_demo_state("nomads-452")["snapshot"]

        pb_une = match_playbook(records["unstable-colony"], une, {"key": "colony:2"})
        self.assertIn("Holo-Theatres", pb_une["ui_path"])
        pb_ges = match_playbook(records["unstable-colony"], gestalt, {"key": "colony:2"})
        self.assertIn("Maintenance Depot", pb_ges["ui_path"])
        pb_nom = match_playbook(records["nomad-arkship-fleet"], nomad, {"key": "fleet"})
        self.assertIn("Arkship", pb_nom["ui_path"])

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad_playbooks.json"
            bad_record = {**records["unstable-colony"], "ui_paths": {"invalid_key": "x"}}
            bad.write_text(json.dumps([bad_record]), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_playbooks(bad)

    def test_autosave_outcome_tracking_resolves_and_expires(self):
        stored = {}
        snap1 = build_demo_state("une-452")["snapshot"]
        snap1["date"] = "2277.01.01"
        plan1 = make_plan(snap1, [snap1], stored)
        self.assertGreater(plan1["outcome_summary"]["active"], 0)
        self.assertEqual(plan1["outcome_summary"]["resolved"], 0)

        # Next autosave: food & trade deficits resolved.
        snap2 = json.loads(json.dumps(snap1))
        snap2["date"] = "2278.01.01"
        snap2["player"]["net"]["food"] = 15.0
        snap2["player"]["net"]["trade"] = 20.0
        plan2 = make_plan(snap2, [snap1, snap2], stored)
        self.assertGreaterEqual(plan2["outcome_summary"]["resolved"], 2)
        self.assertIn("resource-deficit-recovery", plan2["outcome_summary"]["by_playbook"])

    def test_per_card_feedback_accepts_and_rejects_invalid_fields(self):
        snap = build_demo_state("une-452")["snapshot"]
        with tempfile.TemporaryDirectory() as tmp:
            from stellaris_guide import server as srv
            orig = srv.FEEDBACK_PATH
            try:
                srv.FEEDBACK_PATH = Path(tmp) / "feedback.json"
                res = record_feedback({
                    "rating": "not_useful",
                    "reason": "not_clickable",
                    "card_key": "colony:2",
                    "playbook_id": "unstable-colony",
                    "playbook_rev": 1,
                    "view": "main",
                }, snap)
                self.assertTrue(res["ok"])
                saved = json.loads(srv.FEEDBACK_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved[-1]["playbook_id"], "unstable-colony")
                self.assertEqual(saved[-1]["card_key"], "colony:2")
                self.assertEqual(saved[-1]["profile_tag"], "settled:individualist")

                with self.assertRaises(ValueError):
                    record_feedback({"rating": "useful", "playbook_id": "BAD ID!"}, snap)
            finally:
                srv.FEEDBACK_PATH = orig

    def test_four_demos_gestalt_contacts_and_dlc_impact(self):
        presets = list_demo_presets()
        ids = [p["id"] for p in presets]
        self.assertEqual(ids, ["une-452", "nomads-452", "willpower-460", "gestalt-452"])
        for preset in presets:
            self.assertTrue(preset["tags"])
            self.assertTrue(preset["spotlights"])
            state = build_demo_state(preset["id"])
            self.assertGreaterEqual(len(state["snapshot"]["contacts"]), 2)
            for item in state["snapshot"]["campaign"]["dlc_summary"]["display"]:
                self.assertTrue(item.get("impact"))
                self.assertTrue(item.get("group"))

        gestalt = build_demo_state("gestalt-452")
        self.assertTrue(gestalt["snapshot"]["player"]["profile"]["is_gestalt"])
        self.assertFalse(gestalt["snapshot"]["player"]["profile"]["uses_consumer_goods"])
        self.assertFalse(gestalt["snapshot"]["player"]["profile"]["uses_food"])
        grid01 = next(p for p in gestalt["snapshot"]["planets"] if p["name"] == "Grid-01")
        self.assertIn("Maintenance Depot", grid01["recommendation"]["action"])

        selectable = list_selectable_dlcs()
        self.assertTrue(all(d.get("group") and d.get("impact") for d in selectable))

        bundle = generate_static_demo_bundle()
        self.assertIn("gestalt-452", bundle["states"])
        summary = active_dlcs(["Overlord"], "Cygnus v4.5.2")
        overlord = next(d for d in summary["display"] if d["id"] == "overlord")
        self.assertIn("Vassal", overlord["impact"])

    def test_review_regressions_worker_sync_comments_negation_and_reopened_goals(self):
        # 1. static/web-worker.js PYTHON_FILES must stay synced with scripts/build_web.py.
        import re as _re
        from scripts.build_web import WEB_PYTHON_FILES
        worker_src = Path("static/web-worker.js").read_text(encoding="utf-8")
        m = _re.search(r"const PYTHON_FILES\s*=\s*\[(.*?)\];", worker_src, _re.S)
        self.assertIsNotNone(m)
        worker_files = tuple(_re.findall(r"'([^']+)'", m.group(1)))
        self.assertEqual(worker_files, WEB_PYTHON_FILES)

        # 2. Commented braces/quotes, edict has_technology, and negated empire triggers.
        installed_game_rules.cache_clear()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            edir = root / "common" / "edicts"
            edir.mkdir(parents=True)
            (edir / "00_edicts.txt").write_text(
                '# commented brace { and "unclosed quote\n'
                'capacity_subsidies = {\n'
                '  potential = {\n'
                '    has_technology = tech_power_hub_1\n'
                '    NOT = { is_machine_empire = yes }\n'
                '  }\n'
                '}\n',
                encoding="utf-8",
            )
            extracted = installed_game_rules(str(root))
            self.assertEqual(extracted["capacity_subsidies"]["requires_tech"], ["tech_power_hub_1"])
            self.assertNotEqual(extracted["capacity_subsidies"].get("empire_types"), ["machine"])

        # 3. Generic Gestalt & unknown profiles never default to Individualist buildings.
        self.assertEqual(empire_type_tag({"is_gestalt": True}), "gestalt")
        self.assertEqual(empire_type_tag({"profile_confidence": "unknown"}), "unknown")
        unknown_snap = {
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                       "profile": {"profile_confidence": "unknown"}},
            "technology": {"researched_status": "complete", "researched": {}},
        }
        self.assertEqual(check_eligibility("building_holo_theatres", unknown_snap)["status"], "blocked_profile")

        # 4. Growth planet recommendations keep cautious wording while keeping metadata.
        gen_colony = {"id": 3, "name": "Sol III", "free_amenities": 10.0, "free_housing": 6.0,
                      "stability": 75.0, "designation_key": "col_generator"}
        ind_snap = {
            "campaign": {"required_dlcs": [], "mods": []},
            "player": {"stock": {"minerals": 600}, "stock_known": {"minerals": True},
                       "profile": {"is_gestalt": False, "is_nomad": False}},
            "technology": {"researched_status": "complete", "researched": {}},
        }
        growth_rec = planet_recommendation(gen_colony, {"energy": 5}, snapshot=ind_snap)
        self.assertTrue(growth_rec["action"].startswith("Check "))
        self.assertEqual(growth_rec["eligibility"]["status"], "ready")

        # 5. Urgent trade deficit says Sell surplus (not Buy trade).
        trade_snap = build_demo_state("une-452")["snapshot"]
        trade_snap.pop("resource_runway", None)
        trade_snap["player"]["stock"]["trade"] = 50.0
        trade_snap["player"]["net"]["trade"] = -25.0
        tsteps = resource_steps(trade_snap, "trade")
        self.assertTrue(any("Sell surplus" in s["action"] for s in tsteps))

        # 6. Re-opened goal after resolved gets fresh deadline instead of stale expiry.
        stored = {}
        s1 = build_demo_state("une-452")["snapshot"]
        s1["date"] = "2277.01.01"
        make_plan(s1, [s1], stored)
        s2 = json.loads(json.dumps(s1))
        s2["date"] = "2278.01.01"
        s2["player"]["net"]["food"] = 10.0
        make_plan(s2, [s1, s2], stored)
        s3 = json.loads(json.dumps(s1))
        s3["date"] = "2285.01.01"
        s3["player"]["net"]["food"] = -12.0
        make_plan(s3, [s1, s2, s3], stored)
        food_key = f"{s1['campaign']['id']}|deficit:food"
        self.assertEqual(stored[food_key]["status"], "active")
        self.assertEqual(stored[food_key]["due"], 2288)
        self.assertIsNone(stored[food_key]["resolved_date"])

        # 7. Invalid card_key rejected by record_feedback.
        with self.assertRaises(ValueError):
            record_feedback({"rating": "useful", "card_key": "BAD KEY!\n"}, s1)

    def test_ui_menu_graph_local_defines_partial_patch_and_alloys_fix(self):
        # Baseline menu resolution verified against Stellaris 4.5/4.6 sidebar screenshot:
        # Market has NO default hotkey; Government is F2; Technology is F4; Fleet Management is F9; Contacts is F10.
        mkt = resolve_menu_path("market", target="Buy Minerals")
        self.assertEqual(mkt["ui_path"], "Left Sidebar → Market → Buy Minerals")
        self.assertEqual(mkt["hotkey"], "Left Sidebar → Market (no hotkey)")
        self.assertNotIn("F4", mkt["ui_path"])
        self.assertNotIn("F3", mkt["hotkey"])

        ed = resolve_menu_path("edicts", target="Capacity Subsidies")
        self.assertIn("Government", ed["ui_path"])
        self.assertIn("Edicts (C)", ed["ui_path"])
        self.assertEqual(ed["hotkey"], "Default F2 + C (sidebar)")
        self.assertEqual(resolve_menu_path("technology")["hotkey"], "Default F4 (sidebar)")
        self.assertEqual(resolve_menu_path("fleet_manager")["hotkey"], "Default F9 (sidebar)")
        self.assertEqual(resolve_menu_path("contacts")["hotkey"], "Default F10 (sidebar)")

        # Local defines extraction: positional with empty "" slots, pair syntax, oversized guard & stale subtab clearing.
        installed_sidebar_shortcuts.cache_clear()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ddir = root / "common" / "defines"
            ddir.mkdir(parents=True)
            (ddir / "00_defines.txt").write_text(
                'NInterface = {\n'
                '  TOPBAR_BUTTONS_PRIORITY = { "contacts" "situation" "market" "edicts" }\n'
                '  TOPBAR_BUTTONS_SHORTCUTS = { "F1" "" "F3" "F7" }\n'
                '}\n',
                encoding="utf-8",
            )
            local = installed_sidebar_shortcuts(str(root))
            self.assertEqual(local["contacts"], "F1")
            self.assertNotIn("situation", local)
            self.assertEqual(local["market"], "F3")
            self.assertEqual(local["edicts"], "F7")
            resolved_local = resolve_menu_path("edicts", target="Mining Subsidies", game_dir=str(root))
            self.assertEqual(resolved_local["hotkey_source"], "local_defines")
            self.assertEqual(resolved_local["hotkey"], "F7")
            self.assertEqual(resolved_local["ui_path"], "Left Sidebar → Edicts → Mining Subsidies")

            # Key-value pair syntax also supported.
            (ddir / "00_defines.txt").write_text(
                'NInterface = { TOPBAR_BUTTONS_SHORTCUTS = { "market" "F4" "policies" "F6" } }\n',
                encoding="utf-8",
            )
            installed_sidebar_shortcuts.cache_clear()
            pair_local = installed_sidebar_shortcuts(str(root))
            self.assertEqual(pair_local["market"], "F4")
            self.assertEqual(pair_local["policies"], "F6")

            # Oversized defines file fails closed cleanly.
            (ddir / "99_huge.txt").write_bytes(b"a" * 2_100_000)
            installed_sidebar_shortcuts.cache_clear()
            self.assertEqual(installed_sidebar_shortcuts(str(root)), {})

            # Partial runtime override patches only one node, handles unhashable parent safely, and lets child hotkey win.
            g = load_menu_graph(overrides={
                "market": {"hotkey": "F4", "parent": ["bad"]},
                "government": {"hotkey": "F1"},
                "edicts": {"hotkey": "F7"},
            })
            self.assertEqual(g["market"]["hotkey"], "F4")
            self.assertEqual(g["market"]["hotkey_source"], "override")
            self.assertEqual(g["contacts"]["hotkey"], "F10")
            child_win = resolve_menu_path("edicts", overrides={"government": {"hotkey": "F2"}, "edicts": {"hotkey": "F7"}})
            self.assertTrue(child_win["hotkey"].startswith("F7"))

            # Partial file patch updates a single node and rejects invalid/cyclic inputs.
            copy_json = root / "ui_menus.json"
            copy_json.write_text(Path("stellaris_guide/ui_menus.json").read_text(encoding="utf-8"), encoding="utf-8")
            apply_partial_patch({"policies": {"default_hotkey": "F6", "parent": "left_sidebar"}}, path=copy_json)
            patched = json.loads(copy_json.read_text(encoding="utf-8"))
            self.assertEqual(patched["menus"]["policies"]["default_hotkey"], "F6")
            self.assertIsNone(patched["menus"]["market"]["default_hotkey"])
            with self.assertRaises(ValueError):
                apply_partial_patch({"unknown_menu": {"default_hotkey": "F1"}}, path=copy_json)
            with self.assertRaises(ValueError):
                apply_partial_patch({"market": {"default_hotkey": "INVALID_KEY"}}, path=copy_json)
            with self.assertRaises(ValueError):
                apply_partial_patch({"government": {"parent": "edicts"}}, path=copy_json)
            with self.assertRaises(ValueError):
                apply_partial_patch({"market": {"parent": "market"}}, path=copy_json)
            with self.assertRaises(ValueError):
                apply_partial_patch({"market": {"hotkey_fixed": "false"}}, path=copy_json)
            with self.assertRaises(ValueError):
                apply_partial_patch({"market": {"sidebar_id": "BAD ID!"}}, path=copy_json)

        # Colony playbook substitutes actual colony name instead of "target colony".
        records = {r["id"]: r for r in load_playbooks()}
        gestalt = build_demo_state("gestalt-452")["snapshot"]
        pb_ges = match_playbook(records["unstable-colony"], gestalt, {"key": "colony:2"})
        self.assertIn("Grid-01", pb_ges["ui_path"])

        # Gradual Alloys fix must NEVER point to Subsidies edicts or wrong F4/F3 shortcuts.
        alloy_snap = build_demo_state("une-452")["snapshot"]
        alloy_snap.pop("resource_runway", None)
        alloy_snap["player"]["stock"]["alloys"] = 1200.0
        alloy_snap["player"]["net"]["alloys"] = -15.0
        asteps = resource_steps(alloy_snap, "alloys")
        grad = next(s for s in asteps if "gradual alloys" in s["action"].lower())
        self.assertNotIn("Subsidies", grad["ui_path"])
        self.assertNotIn("F4 (Economy)", grad["ui_path"])
        self.assertIn("Alloy Foundries", grad["ui_path"])
        self.assertIn("Economic Policy", grad["ui_path"])


if __name__ == "__main__":
    unittest.main()
