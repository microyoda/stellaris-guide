"""Gameplay-driven Stellaris tech path engine, dynamic T1-T5 frontier gates, and card scoring.

Pure stdlib module shared by Desktop (server.py / tech_route.py) and Web (Pyodide web_bridge.py).
All milestone IDs are defined declaratively in tech_paths.json so playstyles can be updated
partially without modifying parser or UI logic.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from .dlcs import dlc_status_list, parse_release_tuple
from .saves import pretty_tech

TECH_PATHS_FILE = Path(__file__).with_name("tech_paths.json")
AREAS = ("physics", "society", "engineering")


@lru_cache(maxsize=2)
def load_tech_paths(path: Path = TECH_PATHS_FILE) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {"playstyles": [], "ascensions": [], "weapon_lines": {}}


def valid_playstyle_ids() -> set[str]:
    return {item["id"] for item in load_tech_paths().get("playstyles", []) if isinstance(item, dict) and item.get("id")}


def valid_ascension_ids() -> set[str]:
    return {item["id"] for item in load_tech_paths().get("ascensions", []) if isinstance(item, dict) and item.get("id")}


def _tech_name(tech_id: str, rules: dict) -> str:
    rule = rules.get(tech_id)
    if isinstance(rule, dict) and rule.get("name"):
        return str(rule["name"])
    return pretty_tech(tech_id)


def _dlc_available(tech_id: str, rules: dict, saved_dlcs: list[str] | None, save_version: str | None) -> tuple[bool, list[dict]]:
    rule = rules.get(tech_id) or {}
    req = list(rule.get("required_dlc") or [])
    if not req:
        return True, []
    statuses = dlc_status_list(req, saved_dlcs, save_version)
    # Treat present or unknown (older save without DLC list) as potentially usable; only hard-skip known not_listed.
    missing = any(item.get("status") == "not_listed" for item in statuses)
    return (not missing), statuses


def detect_gameplay_profile(snapshot: dict) -> dict:
    """Auto-detect the best-fit Playstyle & Ascension Track from save signals."""
    player = (snapshot or {}).get("player") or {}
    profile = player.get("profile") or {}
    ethics = {str(e).lower() for e in (profile.get("ethics") or [])}
    traditions = {str(t).lower() for t in (profile.get("traditions") or [])}
    perks = {str(p).lower() for p in (profile.get("ascension_perks") or [])}
    colonies = int(player.get("colonies") or len((snapshot or {}).get("planets") or []) or 0)
    contacts = (snapshot or {}).get("contacts") or []
    # Use only player-visible war state (never hidden rival military power) so
    # detection never leaks spoilers or drifts between raw and public snapshots.
    at_war_with_player = any(
        isinstance(c, dict) and any(
            isinstance(w, dict) and w.get("against_player")
            for w in (c.get("wars") or [])
        )
        for c in contacts
    )

    # 1. Playstyle auto-detection (empire-locked modes first, then clear perk/civic/ethic intent).
    if profile.get("is_nomad"):
        playstyle, ps_reason = "nomad", "Nomadic empire detected (Arkships & Waylines)"
    elif profile.get("shipset_kind") == "biological" or profile.get("is_wilderness"):
        playstyle, ps_reason = "bio_fleet", "Biological shipset / Wilderness detected (Society ships)"
    elif any(p in perks for p in ("ap_cosmogenesis", "ap_become_the_crisis", "ap_behemoth_fury")):
        playstyle, ps_reason = "crisis", "Crisis / Cosmogenesis ascension perk active"
    elif any(p in perks for p in ("ap_master_builders", "ap_galactic_wonders", "ap_voidborn")):
        playstyle, ps_reason = "megastructures", "Megastructure / Voidborn perk active"
    elif profile.get("ideology_active") or profile.get("is_megacorp") or any("mercantile" in t or "diplomacy" in t for t in traditions):
        playstyle, ps_reason = "trade_ideology", "Ideology / MegaCorp / Trade focus detected"
    elif any("militarist" in e for e in ethics) or any("supremacy" in t for t in traditions) or at_war_with_player:
        playstyle, ps_reason = "military", "Militarist / Supremacy or active war detected"
    elif colonies >= 7 or any("expansion" in t for t in traditions) and colonies >= 5:
        playstyle, ps_reason = "wide_economy", f"Wide empire ({colonies} colonies) detected"
    elif (colonies <= 5 and (any("materialist" in e for e in ethics)
                             or "ap_technological_ascendancy" in perks
                             or any("discovery" in t for t in traditions))):
        playstyle, ps_reason = "tall_tech", "Compact science-focused empire detected"
    else:
        playstyle, ps_reason = "balanced", "Adaptive balanced empire focus"

    # 2. Ascension auto-detection.
    if any(p in perks for p in ("ap_mind_over_matter", "ap_transcendence", "ap_psionic_ascension")) or any("psionic" in t for t in traditions):
        ascension, asc_reason = "psionic", "Psionic perk / tradition active"
    elif any(p in perks for p in ("ap_synthetic_evolution", "ap_synthetic_age")) or any("synthet" in t or "virtuality" in t or "nanotech" in t or "modularity" in t for t in traditions):
        ascension, asc_reason = "synthetic", "Synthetic / Machine Ascension active"
    elif any(p in perks for p in ("ap_the_flesh_is_weak", "ap_organo_machine_interfacing")) or any("cybernetic" in t for t in traditions):
        ascension, asc_reason = "cybernetic", "Cybernetic perk / tradition active"
    elif any(p in perks for p in ("ap_engineered_evolution", "ap_evolutionary_mastery", "ap_biomorphosis")) or any("genetics" in t or "cloning" in t or "purity" in t or "mutation" in t for t in traditions):
        ascension, asc_reason = "biological", "Biological / BioGenesis Ascension active"
    elif profile.get("is_machine"):
        ascension, asc_reason = "synthetic", "Machine empire profile"
    elif profile.get("is_hive") or profile.get("shipset_kind") == "biological":
        ascension, asc_reason = "biological", "Hive / Biological empire profile"
    elif any("spiritualist" in e for e in ethics):
        ascension, asc_reason = "psionic", "Spiritualist ethic synergy"
    elif any("materialist" in e for e in ethics):
        ascension, asc_reason = "synthetic", "Materialist ethic synergy"
    else:
        ascension, asc_reason = "none", "No ascension path locked yet"

    return {
        "playstyle": playstyle, "playstyle_reason": ps_reason,
        "ascension": ascension, "ascension_reason": asc_reason,
    }


def frontier_tier_gates(snapshot: dict, rules: dict, thresholds: dict[int, int], *, partial: bool = False) -> dict[str, dict]:
    """Compute each branch's active Frontier Tier Gate (T1->T2 up to T4->T5).

    Backwards compatible with callers/tests that only define threshold {2: N}:
    always returns keys `tier`, `prev_tier`, `count`, `required`, `display_count`,
    `status`, `completed`, `on_cards`, plus `all_tiers` breakdown.
    """
    technology = (snapshot or {}).get("technology") or {}
    researched = set(technology.get("researched") or {})
    branches = technology.get("branches") or {}
    mods = bool(((snapshot or {}).get("campaign") or {}).get("mods"))
    thresholds = thresholds or {}
    gate_tiers = sorted(t for t in thresholds if isinstance(t, int) and t >= 2)
    if not gate_tiers:
        gate_tiers = [2]

    gates: dict[str, dict] = {}
    for area in AREAS:
        branch = branches.get(area) if isinstance(branches.get(area), dict) else {}
        alt_ids = list(branch.get("alternative_ids") or [])
        all_tiers: list[dict] = []
        chosen = None
        for target_tier in gate_tiers:
            prev_tier = target_tier - 1
            required = thresholds.get(target_tier)
            count = sum(
                key in researched and rule.get("area") == area and rule.get("tier") == prev_tier
                for key, rule in rules.items()
            )
            status = (
                "unverified" if mods or required is None else
                "open" if count >= required else
                "unverified" if partial else "closed"
            )
            entry = {
                "tier": target_tier, "prev_tier": prev_tier,
                "count": count, "required": required,
                "display_count": count, "status": status,
            }
            all_tiers.append(entry)
            if chosen is None and (required is None or count < required):
                chosen = entry
        if chosen is None:
            chosen = all_tiers[-1]

        prev_tier = chosen["prev_tier"]
        completed = sorted(
            _tech_name(key, rules) for key in researched
            if key in rules and rules[key].get("area") == area and rules[key].get("tier") == prev_tier
        )
        on_cards = [
            {"id": key, "name": _tech_name(key, rules)}
            for key in alt_ids
            if key in rules and rules[key].get("area") == area and rules[key].get("tier") == prev_tier
        ]
        gates[area] = {
            **chosen,
            "completed": completed,
            "on_cards": on_cards,
            "all_tiers": all_tiers,
        }
    return gates


def _unmet_prereqs_for(tech_id: str, rules: dict, researched: set[str], depth: int = 0, seen: set[str] | None = None) -> set[str]:
    """Collect direct and one_of unmet prerequisite tech IDs up to depth 5."""
    if seen is None:
        seen = set()
    if depth > 5 or tech_id in seen or tech_id in researched or tech_id not in rules:
        return set()
    seen.add(tech_id)
    rule = rules[tech_id]
    needed: set[str] = set()
    for parent in (rule.get("prerequisites") or []):
        if parent not in researched:
            needed.add(parent)
            needed.update(_unmet_prereqs_for(parent, rules, researched, depth + 1, seen))
    for group in (rule.get("one_of") or []):
        if not any(opt in researched for opt in group):
            for opt in group:
                needed.add(opt)
                needed.update(_unmet_prereqs_for(opt, rules, researched, depth + 1, seen))
    return needed


def _detect_weapon_focus(researched: set[str], weapon_lines: dict[str, list[str]]) -> set[str]:
    counts: dict[str, int] = {}
    for line, prefixes in weapon_lines.items():
        hits = sum(1 for tid in researched if any(tid.startswith(p) for p in prefixes))
        if hits >= 2:
            counts[line] = hits
    if not counts:
        return set()
    top = max(counts.values())
    return {line for line, cnt in counts.items() if cnt >= max(2, top - 1)}


def _weapon_line_of(tech_id: str, weapon_lines: dict[str, list[str]]) -> str | None:
    for line, prefixes in weapon_lines.items():
        if any(tech_id.startswith(p) for p in prefixes):
            return line
    return None


def _economy_deficits(snapshot: dict) -> list[dict]:
    player = (snapshot or {}).get("player") or {}
    net = player.get("net") or {}
    net_known = player.get("net_known")
    profile = player.get("profile") or {}
    uses_food = profile.get("uses_food", not profile.get("is_machine"))
    uses_cg = profile.get("uses_consumer_goods", not profile.get("is_gestalt"))
    checks = [
        ("food", "Food", 0, uses_food, ("food", "farm", "hydroponics")),
        ("energy", "Energy", 0, True, ("power", "energy", "dyson")),
        ("minerals", "Minerals", 0, True, ("mining", "mineral", "arc_furnace")),
        ("consumer_goods", "CG", 0, uses_cg, ("luxuries",)),
        ("exotic_gases", "Exotic Gases", 0, True, ("exotic_gases",)),
        ("volatile_motes", "Volatile Motes", 0, True, ("volatile_motes",)),
        ("rare_crystals", "Rare Crystals", 0, True, ("rare_crystals",)),
        ("alloys", "Alloys", 20, True, ("alloys",)),
        ("trade", "Trade", 10, True, ("commerce", "trading", "economics", "markets")),
    ]
    deficits: list[dict] = []
    for key, label, threshold, enabled, keywords in checks:
        if not enabled:
            continue
        if isinstance(net_known, dict) and not net_known.get(key, False):
            continue
        raw = net.get(key)
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            continue
        if raw < threshold:
            deficits.append({
                "key": key, "label": label, "net": float(raw),
                "urgent": raw < 0, "keywords": keywords,
            })
    return deficits


def _build_cross_blocker(playstyle_id: str, ascension_id: str, researched: set[str],
                         rules: dict, gates: dict[str, dict], profile: dict) -> dict | None:
    is_nomad = bool(profile.get("is_nomad"))
    is_bio = profile.get("shipset_kind") == "biological"
    if playstyle_id == "megastructures" and "tech_mega_engineering" not in researched:
        parts = []
        target = "tech_mega_engineering"
        if "tech_zero_point_power" not in researched:
            parts.append("Zero-Point Power (Phy T4)")
            target = "tech_zero_point_power"
        sb_ok = "tech_starbase_5" in researched or "tech_arkship_tier_3" in researched
        if not sb_ok:
            parts.append("Arkship Tier III (Eng T4)" if is_nomad else "Citadels (Eng T4)")
            if target == "tech_mega_engineering":
                target = "tech_arkship_tier_3" if is_nomad else "tech_starbase_5"
        hull_ok = "tech_battleships" in researched or "tech_stingers" in researched
        if not hull_ok:
            parts.append("Stingers (Soc T4)" if is_bio else "Battleships (Eng T4)")
            if target == "tech_mega_engineering":
                target = "tech_stingers" if is_bio else "tech_battleships"
        if parts:
            return {
                "text": f"Mega-Engineering Gateways missing: {' · '.join(parts)}.",
                "target_id": target, "target_name": _tech_name(target, rules),
            }
    if not is_nomad and "tech_colonial_centralization" not in researched and "tech_colonial_centralization" in rules:
        return {
            "text": "Colonial Centralization (Society T2) unlocks Tier-2/3 Labs, Alloy Mega-Forges, Energy Nexus, Mineral Isolation, and Galactic Administration across all 3 branches.",
            "target_id": "tech_colonial_centralization",
            "target_name": _tech_name("tech_colonial_centralization", rules),
        }
    if ascension_id == "synthetic" and not profile.get("is_machine") and "tech_synthetic_workers" not in researched:
        missing = []
        for req, lbl in (("tech_droid_workers", "Droids (Eng T2)"),
                         ("tech_galactic_administration", "Galactic Admin (Soc T3)"),
                         ("tech_sapient_ai", "Positronic AI (Phy T4)")):
            if req not in researched:
                missing.append((req, lbl))
        if missing:
            return {
                "text": "Synthetics spans all 3 branches — still needed: " + " · ".join(lbl for _, lbl in missing) + ".",
                "target_id": missing[0][0], "target_name": _tech_name(missing[0][0], rules),
            }
    if is_bio and "tech_stingers" not in researched and "tech_stingers" in rules:
        return {
            "text": "Bio-Ships progress in Society (Weavers -> Harbingers -> Stingers); Stingers also satisfy Mega-Engineering's Battleships requirement.",
            "target_id": "tech_harbingers" if "tech_harbingers" not in researched else "tech_stingers",
            "target_name": _tech_name("tech_harbingers" if "tech_harbingers" not in researched else "tech_stingers", rules),
        }
    if is_nomad and "tech_arkship_tier_3" not in researched and "tech_arkship_tier_3" in rules:
        nxt = "tech_arkship_tier_2" if "tech_arkship_tier_2" not in researched else "tech_arkship_tier_3"
        return {
            "text": "Nomad Arkships progress via Arkship Tier II -> III (which also satisfies Mega-Engineering's Citadels requirement).",
            "target_id": nxt, "target_name": _tech_name(nxt, rules),
        }
    return None


def evaluate_tech_plan(snapshot: dict, rules: dict, thresholds: dict[int, int], *,
                       playstyle: str = "auto", ascension: str = "auto",
                       partial: bool = False) -> dict:
    """Build complete Gameplay Tech Path roadmap, dynamic gates, cross-branch alerts, and card scores."""
    data = load_tech_paths()
    playstyles_list = data.get("playstyles") or []
    ascensions_list = data.get("ascensions") or []
    ps_by_id = {item["id"]: item for item in playstyles_list if isinstance(item, dict) and item.get("id")}
    asc_by_id = {item["id"]: item for item in ascensions_list if isinstance(item, dict) and item.get("id")}

    fallback_ps = {"id": "balanced", "label": "Balanced", "title": "Balanced",
                   "description": "", "milestones": [], "priority_techs": {}, "tips": {}}
    fallback_asc = {"id": "none", "label": "None / Pure Economy", "milestones": [], "priority_techs": []}

    detected = detect_gameplay_profile(snapshot)
    selected_ps = playstyle if playstyle in ps_by_id else "auto"
    active_ps_id = detected["playstyle"] if selected_ps == "auto" else selected_ps
    if active_ps_id not in ps_by_id:
        active_ps_id = "balanced"
    ps_def = ps_by_id.get(active_ps_id, fallback_ps)

    selected_asc = ascension if ascension in asc_by_id else "auto"
    active_asc_id = detected["ascension"] if selected_asc == "auto" else selected_asc
    if active_asc_id not in asc_by_id:
        active_asc_id = "none"
    asc_def = asc_by_id.get(active_asc_id, fallback_asc)

    campaign = (snapshot or {}).get("campaign") or {}
    saved_dlcs = campaign.get("required_dlcs")
    save_version = campaign.get("save_version") or (snapshot or {}).get("version") or ""
    release = parse_release_tuple(str(save_version))
    is_46_plus = bool(release and release >= (4, 6, 0))
    player = (snapshot or {}).get("player") or {}
    profile = player.get("profile") or {}
    is_nomad = bool(profile.get("is_nomad"))
    is_machine = bool(profile.get("is_machine"))
    is_gestalt = bool(profile.get("is_gestalt"))
    uses_food = profile.get("uses_food", not is_machine)
    uses_cg = profile.get("uses_consumer_goods", not is_gestalt)

    technology = (snapshot or {}).get("technology") or {}
    researched = set(technology.get("researched") or {})
    branches = technology.get("branches") or {}
    current_ids = {b.get("current_id") for b in branches.values() if isinstance(b, dict) and b.get("current_id")}
    option_ids = {tid for b in branches.values() if isinstance(b, dict) for tid in (b.get("alternative_ids") or [])}
    gates = frontier_tier_gates(snapshot, rules, thresholds, partial=partial)

    def state_of(tid: str) -> str:
        if tid in researched:
            return "researched"
        if tid in current_ids:
            return "researching"
        if tid in option_ids:
            return "saved_option"
        rule = rules.get(tid) or {}
        t_area = rule.get("area")
        t_tier = rule.get("tier")
        g = gates.get(t_area) if t_area in gates else None
        if any(p not in researched for p in (rule.get("prerequisites") or [])):
            return "blocked"
        if any(not any(opt in researched for opt in group) for group in (rule.get("one_of") or [])):
            return "blocked"
        if g and isinstance(t_tier, int) and g.get("status") == "closed" and t_tier >= g.get("tier", 99):
            return "blocked"
        return "unmet"

    def resolve_milestone_list(raw_items: list[dict], *, is_asc: bool) -> list[dict]:
        resolved: list[dict] = []
        seen_local: set[str] = set()
        for item in raw_items:
            tid = item.get("machine_alt") if (is_asc and is_machine and item.get("machine_alt")) else item.get("id", "")
            avail, _ = _dlc_available(tid, rules, saved_dlcs, str(save_version))
            if (not avail or tid not in rules) and item.get("fallback"):
                fb = item["fallback"]
                if fb in rules:
                    tid = fb
            if not tid or tid in seen_local:
                continue
            seen_local.add(tid)
            rule = rules.get(tid) or {}
            resolved.append({
                "id": tid, "name": _tech_name(tid, rules),
                "area": rule.get("area", ""), "tier": rule.get("tier"),
                "state": state_of(tid), "why": item.get("why", ""),
                "is_ascension": is_asc,
                "dlc_missing": not _dlc_available(tid, rules, saved_dlcs, str(save_version))[0],
            })
        return resolved

    def window_milestones(items: list[dict], limit: int) -> list[dict]:
        """Keep active unresearched milestones + capstone visible as early steps complete."""
        if len(items) <= limit:
            return items
        capstone = items[-1]
        pending = [m for m in items if m["state"] != "researched"]
        done = [m for m in items if m["state"] == "researched"]
        chosen: list[dict] = []
        if done and limit >= 3:
            chosen.append(done[-1])
        for m in pending:
            if len(chosen) >= limit - (0 if capstone in chosen or capstone["state"] == "researched" else 1):
                break
            if m not in chosen:
                chosen.append(m)
        if capstone not in chosen and len(chosen) < limit:
            chosen.append(capstone)
        for m in items:
            if len(chosen) >= limit:
                break
            if m not in chosen:
                chosen.append(m)
        # Preserve original progression order.
        order = {m["id"]: i for i, m in enumerate(items)}
        return sorted(chosen[:limit], key=lambda m: order.get(m["id"], 999))

    ps_resolved = resolve_milestone_list(list(ps_def.get("milestones") or []), is_asc=False)
    asc_resolved = resolve_milestone_list(list(asc_def.get("milestones") or []), is_asc=True)
    ps_window = window_milestones(ps_resolved, 4 if asc_resolved else 6)
    asc_window = window_milestones(asc_resolved, 2)
    roadmap: list[dict] = []
    seen_rm: set[str] = set()
    for item in ps_window + asc_window:
        if item["id"] not in seen_rm:
            seen_rm.add(item["id"])
            roadmap.append(item)
    total_track_milestones = len({m["id"] for m in ps_resolved + asc_resolved})
    total_track_done = sum(1 for m in {m["id"]: m for m in ps_resolved + asc_resolved}.values() if m["state"] == "researched")

    # Compute full unmet prerequisite sets for active roadmap + priority lists so cross-branch unlockers get boosted!
    milestone_ids = {m["id"] for m in roadmap if m["state"] != "researched"}
    prereq_to_milestone: dict[str, str] = {}
    for m in roadmap:
        if m["state"] == "researched":
            continue
        for pre in _unmet_prereqs_for(m["id"], rules, researched):
            prereq_to_milestone.setdefault(pre, m["name"])

    asc_priority = set(asc_def.get("priority_techs") or [])
    deficits = _economy_deficits(snapshot)
    weapon_lines = data.get("weapon_lines") or {}
    weapon_focus = _detect_weapon_focus(researched, weapon_lines)

    # Score every card in each branch's current hand.
    card_scores: dict[str, list[dict]] = {}
    for area in AREAS:
        branch = branches.get(area) or {}
        alt_ids = list(branch.get("alternative_ids") or [])
        ps_prio = list((ps_def.get("priority_techs") or {}).get(area) or [])
        gate = gates.get(area) or {}
        gate_closed = gate.get("status") == "closed"
        gate_prev_tier = gate.get("prev_tier")
        gate_target_tier = gate.get("tier")

        scored: list[dict] = []
        for idx, tid in enumerate(alt_ids):
            rule = rules.get(tid) or {}
            tier = rule.get("tier")
            name = _tech_name(tid, rules)
            score = 0
            badges: list[dict] = []
            reasons: list[str] = []
            dilute = False
            tid_low = tid.lower()

            # 1. Active economy deficit match.
            for df in deficits:
                if any(kw in tid_low for kw in df["keywords"]):
                    pts = 45 if df["urgent"] else 20
                    score += pts
                    badges.append({"kind": "econ", "label": f"{df['label']} {df['net']:+.0f}/mo"})
                    reasons.append(f"addresses empire {df['label'].lower()} ({df['net']:+.1f}/mo)")
                    break

            # 2. Direct Playstyle / Ascension milestone or prerequisite.
            if tid in milestone_ids:
                is_asc_m = any(m["id"] == tid and m["is_ascension"] for m in roadmap)
                score += 42 if not is_asc_m else 38
                if is_asc_m:
                    badges.append({"kind": "asc", "label": f"{asc_def['label'].split(' / ')[0]} Milestone"})
                else:
                    badges.append({"kind": "top", "label": f"{ps_def['label']} Milestone"})
                reasons.append(f"core milestone for {asc_def['label'] if is_asc_m else ps_def['label']}")
            elif tid in prereq_to_milestone:
                target_name = prereq_to_milestone[tid]
                is_cross = (rules.get(tid) or {}).get("area") != (rules.get(next((m["id"] for m in roadmap if m["name"] == target_name), ""), {}) or {}).get("area")
                score += 34 if is_cross else 28
                badges.append({"kind": "cross" if is_cross else "top", "label": f"Unlocks {target_name}"})
                reasons.append(f"prerequisite for {target_name}")
            elif tid in ps_prio:
                pos_bonus = max(8, 24 - ps_prio.index(tid) * 2)
                score += pos_bonus
                badges.append({"kind": "top", "label": f"Fits {ps_def['label']}"})
                reasons.append(f"strong pick for {ps_def['label']}")

            if tid in asc_priority and not any(b["kind"] == "asc" for b in badges):
                score += 22
                badges.append({"kind": "asc", "label": f"{asc_def['label'].split(' / ')[0]}"})
                reasons.append(f"supports {asc_def['label']} track")

            # 3. Cross-branch global unlocker (Colonial Centralization) & 4.6 Galactic Admin.
            if tid == "tech_colonial_centralization" and not is_nomad:
                score += 36
                if not any(b["kind"] == "cross" for b in badges):
                    badges.append({"kind": "cross", "label": "Cross-Branch Unlock"})
                reasons.append("unblocks Tier-2/3 upgrades in Physics, Society & Engineering")
            elif tid == "tech_galactic_administration" and is_46_plus and not is_gestalt:
                score += 30
                badges.append({"kind": "top", "label": "4.6 Council Slot"})
                reasons.append("unlocks 5th Council seat & +1 Civic in 4.6+")
            elif tid == "tech_self_aware_logic":
                score += 18
                reasons.append("+1 research alternative improves future card draws")

            # 4. Frontier Tier Gate accelerator.
            if gate_closed and gate_prev_tier is not None and tier == gate_prev_tier:
                score += 16
                badges.append({"kind": "gate", "label": f"Opens T{gate_target_tier} ({gate.get('count', 0)}/{gate.get('required', 6)})"})
                reasons.append(f"advances {area.title()} Tier {gate_target_tier} gate")

            # 5. Profile mismatch / weapon deck dilution warnings.
            if (not uses_food and any(w in tid_low for w in ("food", "farm", "hydroponics"))) or (
                not uses_cg and "luxuries" in tid_low
            ):
                score -= 40
                dilute = True
                badges = [{"kind": "opt", "label": "Low value for empire"}]
                reasons = ["empire profile does not use this resource"]
            elif is_nomad and tid in ("tech_colonial_centralization", "tech_housing_1", "tech_housing_2"):
                score -= 25
                dilute = True
                badges = [{"kind": "opt", "label": "Low value for Nomads"}]
                reasons = ["settled-colony tech; Nomads prioritize Arkships & Waystations"]
            elif profile.get("shipset_kind") == "biological" and tid in ("tech_destroyers", "tech_cruisers", "tech_battleships"):
                score -= 20
                dilute = True
                badges = [{"kind": "opt", "label": "Skip for Bio-Ships"}]
                reasons = ["Bio-Ships progress in Society (Weavers -> Harbingers -> Stingers)"]
            else:
                wline = _weapon_line_of(tid, weapon_lines)
                if wline and weapon_focus and wline not in weapon_focus and score < 20:
                    score -= 10
                    dilute = True
                    badges.append({"kind": "opt", "label": "Deck dilution risk"})
                    reasons.append(f"outside your active {'/'.join(sorted(weapon_focus))} weapon focus; take only to cheaply cycle hand")

            if not badges:
                badges.append({"kind": "opt", "label": "Optional"})
            why_text = "; ".join(dict.fromkeys(reasons)).capitalize() + "." if reasons else "Optional card; compare cost if cycling for higher-tier draws."
            scored.append({
                "id": tid, "name": name, "tier": tier, "score": score,
                "recommended": False, "dilute": dilute,
                "badges": badges[:3], "reason": why_text, "_order": idx,
            })

        non_dilute = [c for c in scored if not c["dilute"]]
        if non_dilute:
            best = max(non_dilute, key=lambda c: (c["score"], -c["_order"]))
            if best["score"] > 0:
                best["recommended"] = True
                if not any(b["kind"] in ("top", "econ", "cross", "asc") for b in best["badges"]):
                    best["badges"].insert(0, {"kind": "top", "label": "Top Pick"})
        for item in scored:
            item.pop("_order", None)
        card_scores[area] = scored

    # Build concise empire signals for the strategy strip.
    signals: list[dict] = []
    for df in deficits[:3]:
        signals.append({"label": f"{df['label']} {df['net']:+.1f}/mo", "tone": "urgent" if df["urgent"] else "watch"})
    if profile.get("ideology_active"):
        signals.append({"label": "Willpower 4.6 Ideology", "tone": "violet"})
    if profile.get("is_nomad"):
        signals.append({"label": "Nomad Arkships", "tone": "good"})
    elif profile.get("shipset_kind") == "biological":
        signals.append({"label": "Bio-Ships (Society)", "tone": "good"})
    if not uses_food:
        signals.append({"label": "Food skipped", "tone": "muted"})
    if not signals:
        signals.append({"label": "Core economy balanced", "tone": "good"})

    catalog_playstyles = [
        {"id": p["id"], "label": p["label"], "tone": p.get("tone", ""), "special": p.get("special", "")}
        for p in playstyles_list
        if not p.get("special")
        or (p.get("special") == "bio" and (profile.get("shipset_kind") == "biological" or profile.get("is_wilderness") or active_ps_id == "bio_fleet"))
        or (p.get("special") == "nomad" and (is_nomad or active_ps_id == "nomad"))
    ]
    catalog_ascensions = [{"id": a["id"], "label": a["label"]} for a in ascensions_list]

    return {
        "selected_playstyle": selected_ps,
        "active_playstyle": active_ps_id,
        "active_playstyle_label": ps_def["label"],
        "detected_playstyle": detected["playstyle"],
        "detected_playstyle_reason": detected["playstyle_reason"],
        "selected_ascension": selected_asc,
        "active_ascension": active_asc_id,
        "active_ascension_label": asc_def["label"],
        "detected_ascension": detected["ascension"],
        "detected_ascension_reason": detected["ascension_reason"],
        "title": ps_def["title"],
        "description": ps_def["description"],
        "roadmap": roadmap,
        "progress": {"done": total_track_done, "total": total_track_milestones},
        "cross_blocker": _build_cross_blocker(active_ps_id, active_asc_id, researched, rules, gates, profile),
        "signals": signals[:4],
        "card_scores": card_scores,
        "tips": ps_def.get("tips") or {},
        "catalog": {"playstyles": catalog_playstyles, "ascensions": catalog_ascensions},
    }
