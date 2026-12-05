"""Unit tests for the Stellaris 4.6 Wiki Knowledge Base & Interactive Concept Graph."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from scripts.build_web import build_web
from stellaris_guide.advice import answer_question, chat_wiki_meta
from stellaris_guide.dlcs import DLC_CATALOG
from stellaris_guide.ui_menus import load_bundled_menus
from stellaris_guide.web_bridge import ask_builtin, build_demo_state, web_wiki_graph
from stellaris_guide.wiki_knowledge import (
    WIKI_GRAPH_FILE,
    WIKI_URL_PREFIX,
    answer_wiki_concept,
    build_save_context,
    get_wiki_graph_payload,
    is_definitional_query,
    is_valid_wiki_url,
    load_wiki_graph,
    lookup_concept,
)

ROOT = Path(__file__).resolve().parent.parent


def _une_snapshot() -> dict:
    snap = build_demo_state("une-452")["snapshot"]
    snap["planets"] = [
        *snap.get("planets", []),
        {
            "id": 99,
            "name": "Vestallus Prime",
            "stability": 55.0,
            "crime": 0.0,
            "free_amenities": 4.2,
            "free_housing": 8.0,
            "pops": 11.2,
            "designation": "Industrial World",
            "jobs": [],
            "recommendation": {"level": "stable", "title": "Monitor stability", "action": "Check factions", "reason": "Stable."},
        },
        {
            "id": 100,
            "name": "Sanctuary",
            "stability": 68.0,
            "crime": 2.0,
            "free_amenities": 6.0,
            "free_housing": 10.0,
            "pops": 18.0,
            "designation": "Research World",
            "jobs": [],
            "recommendation": {"level": "stable", "title": "No urgent build", "action": "Keep scaling research", "reason": "Healthy colony."},
        },
    ]
    return snap


class WikiKnowledgeGraphSchemaTests(unittest.TestCase):
    def test_all_13_categories_106_concepts_valid_edges_and_canonical_dlcs(self):
        raw = json.loads(WIKI_GRAPH_FILE.read_text(encoding="utf-8"))
        graph = load_wiki_graph()
        menus = load_bundled_menus()
        canonical_dlcs = {d["id"] for d in DLC_CATALOG}

        self.assertEqual(len(graph["categories"]), 13)
        self.assertEqual(len(graph["concepts"]), 106)
        self.assertEqual(len(raw["concepts"]), len(graph["concepts"]))

        raw_edge_count = sum(len(c.get("edges") or []) for c in raw["concepts"])
        clean_edge_count = sum(len(c["edges"]) for c in graph["concepts"])
        self.assertEqual(raw_edge_count, clean_edge_count, "Found dangling or duplicate edges in wiki_knowledge_graph.json")
        self.assertGreaterEqual(clean_edge_count, 250)

        for cat in graph["categories"]:
            self.assertRegex(cat["color"], r"^#[0-9a-fA-F]{6}$")

        for node in graph["concepts"]:
            self.assertTrue(is_valid_wiki_url(node["wiki_url"]), f"Invalid URL on {node['id']}: {node['wiki_url']}")
            self.assertTrue(node["summary"], f"Empty summary on {node['id']}")
            self.assertTrue(node["mechanics"], f"Empty mechanics on {node['id']}")
            for dlc_id in node["dlc"]:
                self.assertIn(dlc_id, canonical_dlcs, f"Non-canonical DLC id {dlc_id!r} on {node['id']}")
            if node["in_game_menu"]:
                self.assertIn(node["in_game_menu"], menus, f"Unknown ui_menus key {node['in_game_menu']} on {node['id']}")

    def test_url_validation_rejects_unsafe_schemes_control_chars_and_injections(self):
        self.assertTrue(is_valid_wiki_url("https://stellaris.paradoxwikis.com/Ethics#Xenophobe_-_Xenophile"))
        for bad in (
            "",
            None,
            WIKI_URL_PREFIX,
            "http://stellaris.paradoxwikis.com/Ethics",
            "javascript:alert(1)",
            "https://evil.example.com/stellaris.paradoxwikis.com/Ethics",
            "https://stellaris.paradoxwikis.com/Ethics\" onclick=\"alert(1)",
            "https://stellaris.paradoxwikis.com/Ethics <script>",
            "https://stellaris.paradoxwikis.com/Ethics\nfoo",
            "https://stellaris.paradoxwikis.com/Ethics\x00bar",
            "https://stellaris.paradoxwikis.com/Ethics\x1fbar",
            "https://stellaris.paradoxwikis.com/Ethics\x7fbar",
        ):
            self.assertFalse(is_valid_wiki_url(bad), f"Should reject URL: {bad!r}")

    def test_malformed_missing_and_structurally_corrupt_json_fails_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.json"
            self.assertEqual(load_wiki_graph(missing)["concepts"], [])

            corrupt = Path(tmp) / "corrupt.json"
            corrupt.write_text("{not valid json", encoding="utf-8")
            self.assertEqual(load_wiki_graph(corrupt)["concepts"], [])

            bad_struct = Path(tmp) / "bad_struct.json"
            bad_struct.write_text(json.dumps({
                "schema": "bad",
                "edge_types": ["not-a-dict"],
                "categories": [{"id": "c1", "label": "Cat 1", "color": '"><svg onload=alert(1)>'}],
                "concepts": [
                    {"id": "a", "title": "Alpha", "category": "c1", "aliases": 123, "edges": "nope"},
                    {"id": "a", "title": "Duplicate", "category": "c1", "edges": [{"to": "b", "type": "affects"}]},
                ],
            }), encoding="utf-8")
            loaded = load_wiki_graph(bad_struct)
            self.assertEqual(loaded["schema"], 1)
            self.assertEqual(loaded["categories"][0]["color"], "#58ded7")
            self.assertEqual(len(loaded["concepts"]), 1)
            self.assertEqual(loaded["concepts"][0]["title"], "Alpha")
            self.assertEqual(loaded["concepts"][0]["aliases"], [])
            self.assertEqual(loaded["concepts"][0]["edges"], [])


class WikiLookupAndChatTests(unittest.TestCase):
    def test_term_lookups_slash_ask_and_typo_tolerance(self):
        snap = _une_snapshot()
        cases = [
            ("what is xenophobia", "xenophobe"),
            ("/ask what is xenophobia", "xenophobe"),
            ("/ask what is ftl", "ftl"),
            ("what is xenofobia?", "xenophobe"),
            ("Rise of Xenophobia on Vestallus Prime", "xenophobe"),
            ("/ask Rise of Xenophobia on Vestallus Prime", "xenophobe"),
            ("Xenophobia gaining traction on Vestallus Prime", "xenophobe"),
            ("What is Console Commands?", "console_commands"),
            ("explain the shroud", "the_shroud"),
            ("what are holdings?", "holdings"),
            ("tell me about l-cluster", "l_cluster"),
            ("what are offensive mutations", "offensive_mutations"),
            ("define waystation", "waystation"),
            ("enclaves", "enclaves"),
            ("caravaneers", "caravaneers"),
            ("unity ambitions", "ambition"),
            ("situations", "situations"),
        ]
        for query, expected_id in cases:
            hit = lookup_concept(query, snap)
            self.assertIsNotNone(hit, f"Expected match for {query!r}")
            self.assertEqual(hit["id"], expected_id, f"Wrong match for {query!r}")

        self.assertIsNone(lookup_concept("", snap))
        self.assertIsNone(lookup_concept("xyzzyplugh qqqqqq", snap))
        # Stripping a colony named Sanctuary must not fall back to matching "sanctuary" as Unique Systems.
        self.assertIsNone(lookup_concept("what is happening on Sanctuary", snap))

    def test_definitional_detector_protects_save_specific_questions(self):
        self.assertTrue(is_definitional_query("what is xenophobia"))
        self.assertTrue(is_definitional_query("/ask what is xenophobia"))
        self.assertTrue(is_definitional_query("Rise of Xenophobia on Vestallus Prime"))
        self.assertTrue(is_definitional_query("/ask Rise of Xenophobia on Vestallus Prime"))
        self.assertTrue(is_definitional_query("Xenophobia gaining traction on Vestallus Prime"))
        self.assertTrue(is_definitional_query("Explain the Shroud"))
        self.assertFalse(is_definitional_query("What is my energy income?"))
        self.assertFalse(is_definitional_query("What should I build on my colonies?"))
        self.assertFalse(is_definitional_query("Which colony needs attention first?"))
        self.assertFalse(is_definitional_query("What is wrong with Earth?"))

    def test_save_aware_context_and_spoiler_boundary(self):
        snap = _une_snapshot()
        snap["contacts"] = [
            {
                "id": 77,
                "name": "Hidden Syndicate",
                "military": 999999,
                "hidden": {"secret_token": "DO_NOT_LEAK_999"},
                "wars": [],
            }
        ]
        res = answer_wiki_concept("Rise of Xenophobia on Vestallus Prime", snap)
        self.assertIsNotNone(res)
        self.assertEqual(res["concept_id"], "xenophobe")
        self.assertIn("Xenophile", res["answer"])
        self.assertIn("Vestallus Prime", res["answer"])
        self.assertIn("Stability 55%", res["answer"])
        self.assertIn("https://stellaris.paradoxwikis.com/Ethics#Xenophobe_-_Xenophile", res["answer"])
        self.assertNotIn("DO_NOT_LEAK_999", res["answer"])
        self.assertNotIn("999999", res["answer"])
        self.assertIsNone(build_save_context(lookup_concept("xenophobia"), None))

    def test_chat_integration_and_review_regressions(self):
        snap = _une_snapshot()
        ans = answer_question("what is xenophobia", snap)
        self.assertNotIn("I do not have a reliable answer", ans)
        self.assertIn("Xenophobe (Xenophobia)", ans)
        self.assertIn("https://stellaris.paradoxwikis.com/Ethics#Xenophobe_-_Xenophile", ans)

        # Review regressions 4a, 4b, 4c, 4d:
        traction_ans = answer_question("Xenophobia gaining traction on Vestallus Prime", snap)
        self.assertIn("Xenophobe (Xenophobia)", traction_ans)
        self.assertIn("Vestallus Prime", traction_ans)

        slash_rise = answer_question("/ask Rise of Xenophobia on Vestallus Prime", snap)
        self.assertIn("Xenophobe (Xenophobia)", slash_rise)
        self.assertIn("Vestallus Prime", slash_rise)

        cmd_ans = answer_question("What is Console Commands?", snap)
        self.assertIn("Console Commands", cmd_ans)
        self.assertNotIn("Leader Capacity", cmd_ans)

        # Colony named "Sanctuary" must NOT be hijacked into Unique Systems Wiki card.
        sanc_ans = answer_question("what is happening on Sanctuary", snap)
        self.assertIn("Sanctuary", sanc_ans)
        self.assertNotIn("Unique Systems", sanc_ans)
        sanc_explain = answer_question("explain Sanctuary", snap)
        self.assertIn("Sanctuary", sanc_explain)
        self.assertNotIn("Unique Systems", sanc_explain)

        # Existing save-specific questions still route to their dedicated handlers.
        econ = answer_question("What's my economy looking like?", snap)
        self.assertNotIn("Wiki source", econ)
        col_ans = answer_question("Which colony needs attention first?", snap)
        self.assertNotIn("Wiki source", col_ans)

        # Unknown gibberish still returns the honest fallback.
        gib = answer_question("florbledorf zzzqqq", snap)
        self.assertIn("I do not have a reliable answer", gib)

        # Web bridge returns wiki_concept metadata for graph jump button.
        web_res = ask_builtin("what is xenophobia", snap, {})
        self.assertEqual(web_res["wiki_concept"]["id"], "xenophobe")
        self.assertTrue(is_valid_wiki_url(web_res["wiki_concept"]["wiki_url"]))
        self.assertEqual(chat_wiki_meta("/ask what is empire size", snap)["id"], "empire_size")

    def test_graph_payload_packaging_parity_and_temp_web_build(self):
        payload = get_wiki_graph_payload()
        self.assertEqual(len(payload["concepts"]), 106)
        xeno = next(c for c in payload["concepts"] if c["id"] == "xenophobe")
        self.assertIn("Society Management", xeno["ui_path"])
        self.assertEqual(len(web_wiki_graph()["concepts"]), 106)

        # Verify packaging parity across all 5 manifests (independent of gitignored dist-web/).
        build_web_txt = (ROOT / "scripts" / "build_web.py").read_text(encoding="utf-8")
        worker_txt = (ROOT / "static" / "web-worker.js").read_text(encoding="utf-8")
        spec_txt = (ROOT / "StellarisGuide.spec").read_text(encoding="utf-8")
        bat_txt = (ROOT / "build_windows.bat").read_text(encoding="utf-8")
        wf_txt = (ROOT / ".github" / "workflows" / "release-windows.yml").read_text(encoding="utf-8")

        for fname in ("wiki_knowledge.py", "wiki_knowledge_graph.json"):
            self.assertIn(fname, build_web_txt)
            self.assertIn(fname, worker_txt)
        for manifest in (spec_txt, bat_txt, wf_txt):
            self.assertIn("wiki_knowledge_graph.json", manifest)
        self.assertIn("stellaris_guide.wiki_knowledge", wf_txt)

        # Build into an isolated temp directory (safe in clean CI checkouts).
        with tempfile.TemporaryDirectory() as tmp:
            out = build_web(Path(tmp))
            self.assertTrue((out / "knowledge-graph.js").is_file())
            self.assertTrue((out / "knowledge-graph.css").is_file())
            self.assertTrue((out / "py" / "stellaris_guide" / "wiki_knowledge_graph.json").is_file())
            resolved_web = json.loads((out / "wiki-graph.json").read_text(encoding="utf-8"))
            self.assertEqual(len(resolved_web["concepts"]), 106)
            web_xeno = next(c for c in resolved_web["concepts"] if c["id"] == "xenophobe")
            self.assertIn("Society Management", web_xeno["ui_path"])
            self.assertTrue(web_xeno["hotkey"])


if __name__ == "__main__":
    unittest.main()
