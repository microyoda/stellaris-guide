"""Layer 1 game-mechanics graph (buildings, districts, edicts, policies) and pre-flight checks.

Reads bounded local Stellaris definitions when available and merges them over the
bundled structural baseline (`game_rules.json`), never shipping Paradox prose.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
from pathlib import Path
import re

from .dlcs import (
    _strip_comments_and_negated_blocks,
    extract_script_dlc_requirements,
    has_dlc,
    normalize_dlc_id,
)
from .saves import block, display_token, matching_brace, pretty_tech
from .ui_menus import resolve_menu_path

RULES_FILE = Path(__file__).with_name("game_rules.json")
TOP_ENTRY = re.compile(r"(?m)^([a-z][a-z0-9_]{1,80})\s*=\s*\{")
NUM_FIELD = re.compile(r"\b([a-z_]+)\s*=\s*(-?\d+(?:\.\d+)?)")
TECH_REF = re.compile(r'"?(tech_[a-z0-9_]+)"?')
HAS_TECH_REF = re.compile(r'\bhas_technology\s*=\s*"?(tech_[a-z0-9_]+)"?')
RULE_FOLDERS = (
    ("building", ("common", "buildings")),
    ("district", ("common", "districts")),
    ("edict", ("common", "edicts")),
    ("policy", ("common", "policies")),
)
COST_RESOURCES = {"minerals", "energy", "food", "consumer_goods", "alloys", "unity", "influence", "trade"}
MAX_FILES_PER_FOLDER = 120
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 12_000_000


@lru_cache(maxsize=2)
def load_bundled_game_rules(path: Path = RULES_FILE) -> dict[str, dict]:
    """Load the compact bundled Layer 1 structural baseline."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rules = data.get("rules") if isinstance(data, dict) else None
        return dict(rules) if isinstance(rules, dict) else {}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}


def _parse_resource_map(section: str) -> dict[str, float]:
    out: dict[str, float] = {}
    if not section:
        return out
    cleaned = re.sub(r"(?m)#.*$", "", section)
    for key, raw in NUM_FIELD.findall(cleaned):
        if key in COST_RESOURCES:
            value = float(raw)
            if value > 0:
                out[key] = value
    return out


def _infer_empire_types(body: str) -> list[str]:
    potential = block(body, "potential") + "\n" + block(body, "allow")
    cleaned = _strip_comments_and_negated_blocks(potential)
    if not cleaned.strip():
        return []
    if re.search(r"\bis_machine_empire\s*=\s*yes\b", cleaned):
        return ["machine"]
    if re.search(r"\bis_hive_empire\s*=\s*yes\b", cleaned):
        return ["hive"]
    if re.search(r"\bis_gestalt\s*=\s*yes\b", cleaned):
        return ["hive", "machine"]
    if re.search(r"\bis_regular_empire\s*=\s*yes\b|\bis_gestalt\s*=\s*no\b", cleaned):
        return ["individualist"]
    return []


def _extract_tech_prereqs(body: str) -> list[str]:
    direct = TECH_REF.findall(block(body, "prerequisites"))
    gated = HAS_TECH_REF.findall(
        _strip_comments_and_negated_blocks(block(body, "potential") + "\n" + block(body, "allow"))
    )
    return list(dict.fromkeys([*direct, *gated]))


def _has_symlink_segment(root: Path, parts: tuple[str, ...]) -> bool:
    cur = root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


@lru_cache(maxsize=2)
def installed_game_rules(game_dir: str) -> dict[str, dict]:
    """Read bounded local Stellaris building/district/edict/policy rules safely."""
    if not game_dir:
        return {}
    try:
        root = Path(game_dir).resolve()
    except OSError:
        return {}
    if not root.is_dir():
        return {}
    extracted: dict[str, dict] = {}
    total_bytes = 0
    for kind, parts in RULE_FOLDERS:
        if _has_symlink_segment(root, parts):
            continue
        directory = root.joinpath(*parts)
        try:
            resolved_dir = directory.resolve()
        except OSError:
            continue
        if not resolved_dir.is_relative_to(root) or not resolved_dir.is_dir():
            continue
        files = sorted(resolved_dir.glob("*.txt"))
        if len(files) > MAX_FILES_PER_FOLDER:
            return {}
        for path in files:
            try:
                if path.is_symlink():
                    return {}
                resolved = path.resolve()
                if not resolved.is_relative_to(resolved_dir) or not resolved.is_file():
                    return {}
                with resolved.open("rb") as handle:
                    raw = handle.read(MAX_FILE_BYTES + 1)
                if len(raw) > MAX_FILE_BYTES:
                    return {}
                total_bytes += len(raw)
                if total_bytes > MAX_TOTAL_BYTES:
                    return {}
                source = raw.decode("utf-8-sig")
            except UnicodeError:
                continue
            except OSError:
                return {}
            stripped = re.sub(r"(?m)#.*$", "", source)
            for match in TOP_ENTRY.finditer(stripped):
                rule_id = match.group(1)
                if rule_id in ("namespace", "inline_script"):
                    continue
                opening = stripped.find("{", match.start(), match.end())
                try:
                    body = stripped[opening:matching_brace(stripped, opening)]
                    prereqs = _extract_tech_prereqs(body)
                    resources = block(body, "resources")
                    cost = _parse_resource_map(block(resources, "cost") or block(body, "cost"))
                    upkeep = _parse_resource_map(block(resources, "upkeep") or block(body, "upkeep"))
                    dlcs = extract_script_dlc_requirements(
                        block(body, "potential") + "\n" + block(body, "allow")
                    )
                    empire_types = _infer_empire_types(body)
                except ValueError:
                    continue
                extracted[rule_id] = {
                    "kind": kind,
                    "name": display_token(rule_id, "building_", "district_", "edict_", "policy_"),
                    "cost": cost,
                    "upkeep": upkeep,
                    "requires_tech": prereqs,
                    "required_dlc": dlcs,
                    **({"empire_types": empire_types} if empire_types else {}),
                }
    return extracted


def merged_game_rules(game_dir: str = "") -> tuple[dict[str, dict], str]:
    """Merge local install facts onto the bundled structural Layer 1 graph."""
    bundled = load_bundled_game_rules()
    local = installed_game_rules(game_dir) if game_dir else {}
    if not local:
        return bundled, "bundled_baseline"
    merged: dict[str, dict] = {}
    for rule_id, base in bundled.items():
        if rule_id in local:
            loc = local[rule_id]
            loc_techs = loc.get("requires_tech") or []
            base_techs = base.get("requires_tech") or []
            req_techs = loc_techs if (loc_techs or base.get("kind") not in ("edict", "policy")) else base_techs
            merged[rule_id] = {
                **base,
                "cost": loc["cost"] if loc.get("cost") else base.get("cost", {}),
                "upkeep": loc["upkeep"] if loc.get("upkeep") else base.get("upkeep", {}),
                "requires_tech": req_techs,
                "required_dlc": loc.get("required_dlc") or base.get("required_dlc", []),
                "empire_types": loc.get("empire_types") or base.get("empire_types", []),
                "_source": "local_install",
            }
        else:
            merged[rule_id] = {**base, "_source": "bundled_baseline"}
    for rule_id, loc in local.items():
        if rule_id not in merged:
            merged[rule_id] = {**loc, "_source": "local_install"}
    return merged, "local_install"


def empire_type_tag(profile: dict | None) -> str:
    prof = profile or {}
    if prof.get("is_nomad"):
        return "nomad"
    if prof.get("is_machine"):
        return "machine"
    if prof.get("is_hive"):
        return "hive"
    if prof.get("is_gestalt"):
        return "gestalt"
    if prof.get("profile_confidence") == "unknown":
        return "unknown"
    return "individualist"


def check_eligibility(rule_id: str, snapshot: dict, game_dir: str = "") -> dict:
    """Pre-flight check whether a building, district, edict, or policy is usable now."""
    rules, default_source = merged_game_rules(game_dir)
    rule = rules.get(rule_id)
    if not rule:
        return {"id": rule_id, "status": "unverified", "source": "unknown",
                "reason": "Rule not found in local install or baseline.", "missing_techs": [], "missing_dlcs": []}
    source = rule.get("_source", default_source)
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    campaign = snapshot.get("campaign") or {}
    mod_caveat = bool(campaign.get("mods"))
    tag = empire_type_tag(profile)
    allowed = rule.get("empire_types") or []
    base = {
        "id": rule_id, "kind": rule.get("kind", "action"), "name": rule.get("name", rule_id),
        "cost": dict(rule.get("cost") or {}), "upkeep": dict(rule.get("upkeep") or {}),
        "jobs": list(rule.get("jobs") or []), "source": source,
        "mod_caveat": mod_caveat, "missing_techs": [], "missing_dlcs": [], "shortfall": {},
    }
    if allowed and tag not in allowed:
        return {**base, "status": "blocked_profile",
                "reason": f"Not standard for {tag} empires."}
    missing_dlcs = []
    dlc_unknown = False
    for raw_dlc in rule.get("required_dlc") or []:
        dlc_id = normalize_dlc_id(raw_dlc)
        state = has_dlc(snapshot, dlc_id)
        if state is False:
            missing_dlcs.append(dlc_id)
        elif state is None:
            dlc_unknown = True
    if missing_dlcs:
        return {**base, "status": "blocked_dlc", "missing_dlcs": missing_dlcs,
                "reason": f"Requires DLC not in save: {', '.join(missing_dlcs)}."}
    tech_data = snapshot.get("technology") or {}
    researched = set((tech_data.get("researched") or {}).keys())
    tech_complete = tech_data.get("researched_status") == "complete"
    needed_techs = list(rule.get("requires_tech") or [])
    if needed_techs:
        missing_techs = [t for t in needed_techs if t not in researched]
        if missing_techs and (tech_complete or researched):
            labels = ", ".join(pretty_tech(t) for t in missing_techs)
            return {**base, "status": "blocked_tech", "missing_techs": missing_techs,
                    "reason": f"Requires technology: {labels}."}
        if not tech_complete and not researched:
            return {**base, "status": "unverified", "missing_techs": needed_techs,
                    "reason": "Tech unlock status could not be verified from this save."}
    stock = player.get("stock") or {}
    stock_known = player.get("stock_known") or {}
    shortfall: dict[str, float] = {}
    for res, amount in base["cost"].items():
        if stock_known.get(res, res in stock) and res in stock and stock[res] < amount:
            shortfall[res] = round(amount - stock[res], 1)
    if shortfall:
        parts = ", ".join(f"{int(round(v))} more {k.replace('_', ' ')}" for k, v in shortfall.items())
        return {**base, "status": "insufficient_resources", "shortfall": shortfall,
                "reason": f"Need {parts} before ordering."}
    if dlc_unknown:
        return {**base, "status": "unverified", "reason": "DLC list not recorded in save; confirm in game."}
    reason = "Modded save: verify override and cost in game." if mod_caveat else "Prerequisites and stock check passed."
    return {**base, "status": "ready", "reason": reason}


UNIQUE_BUILDING_FAMILIES = {
    "building_mineral_purification_plant": {"building_mineral_purification_plant", "building_mineral_purification_hub"},
    "building_energy_grid": {"building_energy_grid", "building_energy_nexus"},
    "building_food_processing_facility": {"building_food_processing_facility", "building_food_processing_center"},
    "building_autochthon_monument": {"building_autochthon_monument", "building_heritage_site", "building_hypercomms_forum"},
    "building_simulation_site": {"building_simulation_site", "building_simulation_complex", "building_simulation_center"},
    "building_sensorium_1": {"building_sensorium_1", "building_sensorium_2", "building_sensorium_3"},
    "building_robot_assembly_plant": {"building_robot_assembly_plant", "building_robot_assembly_complex"},
    "building_clinic": {"building_clinic", "building_hospital"},
    "building_spawning_pool": {"building_spawning_pool", "building_offspring_nest"},
    "building_foundry_1": {"building_foundry_1", "building_foundry_2", "building_foundry_3"},
    "building_factory_1": {"building_factory_1", "building_factory_2", "building_factory_3"},
}
UNIQUE_PLANET_BUILDINGS = set(UNIQUE_BUILDING_FAMILIES)


def suggest_action(problem: str, snapshot: dict, planet: dict | None = None,
                   game_dir: str = "", prefer_kind: str | None = None) -> dict | None:
    """Traverse Layer 1 `solves` edges to find the best concrete in-game action."""
    rules, _ = merged_game_rules(game_dir)
    profile = (snapshot.get("player") or {}).get("profile") or {}
    tag = empire_type_tag(profile)
    raw_built = (planet or {}).get("building_types")
    built = {str(item) for item in raw_built} if isinstance(raw_built, (list, tuple, set)) else set()
    candidates = []
    for rule_id, rule in rules.items():
        if problem not in (rule.get("solves") or []):
            continue
        allowed = rule.get("empire_types") or []
        if allowed and tag not in allowed:
            continue
        if rule.get("kind") in ("building", "district") and planet is None:
            continue
        family = UNIQUE_BUILDING_FAMILIES.get(rule_id)
        if family and (family & built):
            continue
        elig = check_eligibility(rule_id, snapshot, game_dir)
        if elig["status"] in ("blocked_profile", "blocked_dlc"):
            continue
        candidates.append((rule_id, rule, elig))
    if not candidates:
        return None
    status_rank = {"ready": 0, "insufficient_resources": 1, "unverified": 2, "blocked_tech": 3}
    kind_rank = {"district": 0, "building": 1, "edict": 2, "policy": 3}
    if problem in ("amenities", "stability", "crime", "deviancy", "research", "unity",
                   "exotic_gases", "volatile_motes", "rare_crystals", "pop_growth", "defense"):
        kind_rank = {"building": 0, "district": 1, "edict": 2, "policy": 3}
    if prefer_kind and prefer_kind in kind_rank:
        kind_rank = {**kind_rank, prefer_kind: -1}
    candidates.sort(key=lambda item: (
        status_rank.get(item[2]["status"], 9),
        (item[1].get("solves") or []).index(problem),
        kind_rank.get(item[1].get("kind", ""), 9),
        item[0],
    ))
    rule_id, rule, elig = candidates[0]
    planet_name = (planet or {}).get("name") or "target colony"
    verb = rule.get("verb") or ("Build" if rule.get("kind") in ("building", "district") else "Review")
    name = rule.get("name") or display_token(rule_id)
    if rule.get("kind") in ("building", "district") and planet:
        action = f"{verb} {name} on {planet_name}"
    else:
        action = f"{verb} {name}"
    if elig["status"] == "blocked_tech" and elig["missing_techs"]:
        action = f"Research {pretty_tech(elig['missing_techs'][0])} to unlock {name}"
    elif elig["status"] == "insufficient_resources":
        action = f"Save for {name}" + (f" on {planet_name}" if planet and rule.get("kind") in ("building", "district") else "")
    if rule.get("menu_id"):
        nav = resolve_menu_path(rule["menu_id"], target=name, planet=planet_name, game_dir=game_dir)
        ui_path, hotkey = nav["ui_path"], nav["hotkey"]
    else:
        ui_path = str(rule.get("ui_path") or "").replace("{planet}", planet_name) or None
        hotkey = str(rule.get("hotkey") or "").replace("{planet}", planet_name) or None
    return {
        "rule_id": rule_id, "name": name, "kind": rule.get("kind"),
        "action": action, "ui_path": ui_path, "hotkey": hotkey,
        "eligibility": elig,
        "tech_route_target": elig["missing_techs"][0] if elig["status"] == "blocked_tech" and elig["missing_techs"] else None,
        "alternatives": [
            {"rule_id": cid, "name": crule.get("name", cid), "kind": crule.get("kind"),
             "status": celig["status"],
             "ui_path": (resolve_menu_path(crule["menu_id"], target=crule.get("name", cid), planet=planet_name, game_dir=game_dir)["ui_path"]
                         if crule.get("menu_id") else str(crule.get("ui_path") or "").replace("{planet}", planet_name))}
            for cid, crule, celig in candidates[1:3]
        ],
    }


def diff_rules(old_rules: dict[str, dict], new_rules: dict[str, dict]) -> dict:
    """Summarize Layer 1 mechanics changes across Stellaris patches."""
    changed, removed, added = [], [], []
    for rule_id, old in old_rules.items():
        if rule_id not in new_rules:
            removed.append(rule_id)
            continue
        new = new_rules[rule_id]
        diffs = [field for field in ("cost", "upkeep", "requires_tech", "required_dlc")
                 if (old.get(field) or {}) != (new.get(field) or {})]
        if diffs:
            changed.append({"id": rule_id, "fields": diffs})
    for rule_id in new_rules:
        if rule_id not in old_rules:
            added.append(rule_id)
    return {"added": sorted(added), "removed": sorted(removed), "changed": changed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract or diff Layer 1 Stellaris game rules.")
    parser.add_argument("--game-dir", required=True, help="Path to local Stellaris install directory")
    parser.add_argument("--out", help="Optional output JSON path to write updated baseline")
    parser.add_argument("--diff", action="store_true", help="Print changes vs current bundled game_rules.json")
    args = parser.parse_args(argv)
    bundled = load_bundled_game_rules()
    local = installed_game_rules(args.game_dir)
    if not local:
        print("No valid Stellaris common/ rule files found in:", args.game_dir)
        return 1
    merged, _ = merged_game_rules(args.game_dir)
    clean_merged = {k: {fk: fv for fk, fv in v.items() if not fk.startswith("_")}
                    for k, v in merged.items() if k in bundled}
    if args.diff:
        report = diff_rules(bundled, clean_merged)
        print(json.dumps(report, indent=2))
    if args.out:
        payload = {
            "schema": 1, "baseline_release": "local_extract",
            "source_note": "Derived structural mechanics graph (IDs, costs, jobs, tech/DLC prerequisites, empire applicability). No copyrighted game text.",
            "rules": clean_merged,
        }
        Path(args.out).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
