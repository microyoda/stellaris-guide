"""Defensive extractor for the Cygnus fields used by Stellaris Guide.

Stellaris saves are ZIP files containing Clausewitz text. This extracts only
dashboard data and tolerates missing fields so mods do not block the whole UI.
"""

from __future__ import annotations

import io
import os
import hashlib
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from .dlcs import active_dlcs, parse_release_tuple

SAVE_ROOT = Path.home() / "Documents" / "Paradox Interactive" / "Stellaris" / "save games"
RESOURCES = ("energy", "minerals", "food", "consumer_goods", "alloys", "unity", "influence", "trade")
STRATEGIC_RESOURCES = ("exotic_gases", "volatile_motes", "rare_crystals")
ALL_RESOURCES = RESOURCES + STRATEGIC_RESOURCES
NUMBER = re.compile(r"(?<![A-Za-z_])([a-z_]+)=(-?\d+(?:\.\d+)?)")
MAX_META_BYTES = 1_000_000
MAX_GAMESTATE_BYTES = 350_000_000
MAX_LABEL_COUNT = 128
MAX_LABEL_LENGTH = 160
MAX_LABEL_TOTAL = 8_000


def save_list(meta: str, key: str) -> list[str] | None:
    """Return quoted save labels; None means the metadata omitted the list."""
    section = block(meta, key)
    if not section:
        return None
    labels = re.findall(r'"([^"\n]+)"', section)
    if (len(labels) > MAX_LABEL_COUNT or any(len(label) > MAX_LABEL_LENGTH for label in labels)
            or sum(map(len, labels)) > MAX_LABEL_TOTAL):
        return None
    return labels


def game_release(value: str | None) -> str | None:
    match = re.search(r"(?<!\d)(\d+\.\d+\.\d+)\b", value or "")
    return match.group(1) if match else None


def installed_context(game_dir: str, save_path: Path, save_version: str,
                      save_mods: list[str] | None) -> dict:
    """Report local ruleset evidence without treating a name match as mod verification."""
    result = {"version": None, "checksum": None, "version_match": "unknown",
              "playset_mods": None, "mod_match": "unknown"}
    if game_dir:
        settings = Path(game_dir) / "launcher-settings.json"
        try:
            if (settings.resolve().is_relative_to(Path(game_dir).resolve())
                    and settings.stat().st_size <= 1_000_000):
                data = json.loads(settings.read_text(encoding="utf-8-sig"))
                installed = str(data.get("version", ""))
                result["version"] = installed or None
                checksum = re.search(r"\(([A-Za-z0-9]{4})\)\s*$", installed)
                result["checksum"] = checksum.group(1) if checksum else None
                saved_release, installed_release = game_release(save_version), game_release(installed)
                if saved_release and installed_release:
                    result["version_match"] = "match" if saved_release == installed_release else "mismatch"
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    # Custom save folders do not prove which launcher playset produced the save.
    if save_path.parent.parent.name.lower() != "save games":
        return result
    user_dir = save_path.parent.parent.parent
    try:
        load_path = user_dir / "dlc_load.json"
        if (not load_path.resolve().is_relative_to(user_dir.resolve())
                or load_path.stat().st_size > 1_000_000):
            return result
        load = json.loads(load_path.read_text(encoding="utf-8-sig"))
        if not isinstance(load, dict) or "enabled_mods" not in load:
            return result
        descriptors = load["enabled_mods"]
        if not isinstance(descriptors, list) or len(descriptors) > 200:
            return result
        names = []
        for descriptor in descriptors:
            if not isinstance(descriptor, str):
                return result
            candidate = (user_dir / descriptor).resolve()
            if not candidate.is_relative_to(user_dir.resolve()) or candidate.stat().st_size > 128_000:
                return result
            name = scalar(candidate.read_text(encoding="utf-8-sig"), "name")
            if not name or len(name) > MAX_LABEL_LENGTH:
                return result
            names.append(name)
            if sum(map(len, names)) > MAX_LABEL_TOTAL:
                return result
        result["playset_mods"] = names
        if save_mods is not None:
            result["mod_match"] = ("names_only" if names == save_mods else "mismatch")
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return result


def researched_technologies(status: str) -> tuple[dict[str, int], str]:
    """Read completed techs; flag incomplete records rather than treating them as unmet."""
    if not status:
        return {}, "unknown"
    first_nested = re.search(r"(?m)^\s*[A-Za-z_]+\s*=\s*\{", status[1:])
    completed = status[1:1 + first_nested.start()] if first_nested else status
    levels = {}
    status_label = "complete"
    entries = list(re.finditer(r'(?<![A-Za-z_])technology\s*=\s*"([^"\n]+)"', completed))
    for index, entry in enumerate(entries):
        following = completed[entry.end():entries[index + 1].start() if index + 1 < len(entries)
                              else len(completed)]
        level = re.search(r'(?<![A-Za-z_])level\s*=\s*([^\s{}]+)', following)
        if not level or not level.group(1).isdigit() or int(level.group(1)) <= 0:
            status_label = "partial"
            continue
        key, value = entry.group(1), int(level.group(1))
        levels[key] = max(levels.get(key, 0), value)
    return levels, status_label


def matching_brace(text: str, opening: int) -> int:
    depth, quoted, escaped = 0, False, False
    for pos in range(opening, len(text)):
        char = text[pos]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return pos + 1
    raise ValueError("An incomplete save section was found")


def block(text: str, key: str, *, top_level: bool = False) -> str:
    prefix = r"(?m)^" if top_level else r"(?<![A-Za-z_])"
    match = re.search(prefix + re.escape(key) + r"\s*=\s*\{", text)
    if not match:
        return ""
    opening = text.find("{", match.start(), match.end())
    return text[opening:matching_brace(text, opening)]


def scalar(text: str, key: str, default=None):
    match = re.search(r"(?<![A-Za-z_])" + re.escape(key) + r"\s*=\s*(\"[^\"]*\"|[^\s{}]+)", text)
    return match.group(1).strip('"') if match else default


def direct_scalar(text: str, key: str, tabs: int = 2, default=None):
    match = re.search(r"(?m)^\t{" + str(tabs) + r"}" + re.escape(key) + r"\s*=\s*(\"[^\"]*\"|[^\s{}]+)", text)
    return match.group(1).strip('"') if match else default


def numeric(text: str, key: str, default: float = 0.0) -> float:
    try:
        return float(scalar(text, key, default))
    except (TypeError, ValueError):
        return float(default)


def indexed_entries(section: str, tabs: int = 1):
    pattern = re.compile(r"(?m)^\t{" + str(tabs) + r"}(\d+)\s*=\s*\{")
    for match in pattern.finditer(section):
        opening = section.find("{", match.start(), match.end())
        yield int(match.group(1)), section[opening:matching_brace(section, opening)]


def country_entries(section: str):
    yield from indexed_entries(section, 1)


def resource_totals(text: str) -> dict[str, float]:
    totals: defaultdict[str, float] = defaultdict(float)
    for key, value in NUMBER.findall(text):
        if key in ALL_RESOURCES or key.endswith("_research"):
            totals[key] += float(value)
    return {key: round(value, 1) for key, value in totals.items()}


def display_token(value: str, *prefixes: str) -> str:
    token = value or ""
    for prefix in prefixes:
        token = token.removeprefix(prefix)
    return token.replace("_", " ").strip().title() or "Unknown"


def display_name(name: str, country_id: int | None = None) -> str:
    keys = re.findall(r'key="([^"]+)"', name or "")
    if keys:
        first = keys[0]
        if first == "NEW_COLONY_NAME_1":
            values = [key for key in keys[1:] if key.upper() != "NAME"]
            if values:
                base = display_token(values[-1], "NAME_")
                return f"{base} Prime"
        if first.startswith("STAR_NAME_"):
            values = [key for key in keys[1:] if key.upper() != "NAME"]
            if values:
                return display_token(values[-1], "NAME_")
        if first.endswith("_FORMAT"):
            values = [key for key in keys[1:] if key.lower() not in ("prefix", "suffix", "name", "adjective")]
            if values:
                joined = ""
                for value in values:
                    joined += value if not joined or joined.endswith(("-", "'")) else " " + value
                return joined.replace("_", " ").strip().title()
        for marker in ("_PLANET_", "_SHIP_"):
            if marker in first:
                return first.split(marker, 1)[1].replace("_", " ").title()
        if first.startswith("NAME_"):
            return first.removeprefix("NAME_").replace("_", " ").title()
    useful = [key for key in keys if key.lower() not in
              ("1", "2", "%adj%", "%adjective%", "adjective", "name", "prefix", "suffix")]
    if useful:
        parts = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part.removeprefix("SPEC_"))
                 .replace("_planet", "").replace("_", " ") for part in useful[:3]]
        return " ".join(parts).title()
    key = scalar(name or "", "key", "")
    if key:
        return display_token(key, "EMPIRE_DESIGN_", "NAME_")
    return f"Empire {country_id}" if country_id is not None else "Unknown"


def parse_name(container: str, fallback: str) -> str:
    name_block = block(container, "name")
    if name_block:
        result = display_name(name_block)
        if result != "Unknown":
            return result
    raw = scalar(container, "name", "")
    return display_token(raw, "NAME_") if raw and raw != "name" else fallback


def player_empire_name(meta_name: str, player: str) -> str:
    """Prefer the actual country name over the campaign/save display name."""
    name_block = block(player, "name")
    key = scalar(name_block, "key", "")
    if key.startswith("EMPIRE_DESIGN_"):
        # Stellaris appends a number when another campaign uses the same preset
        # name (for example "United Nations of Earth 3"). That number identifies
        # the campaign folder, not the in-game nation.
        cleaned = re.sub(r"\s+\d+$", "", meta_name).strip()
        return cleaned or meta_name
    parsed = display_name(name_block)
    return parsed if parsed != "Unknown" else meta_name


def scaled_colony_value(value: float) -> float:
    return round(value / 100.0 if abs(value) >= 100 else value, 1)


def parse_job_summary(colony: str, job_records: dict[int, str]) -> list[dict]:
    """Read Cygnus workforce groups without treating each group as one pop."""
    summary: dict[str, dict] = {}
    for job_id in (int(value) for value in re.findall(r"\b\d+\b", block(colony, "pop_jobs"))):
        record = job_records.get(job_id, "")
        if not record:
            continue
        kind = scalar(record, "type", "unknown")
        filled_raw = numeric(record, "workforce", -1)
        maximum_raw = numeric(record, "max_workforce", -1)
        limit_raw = numeric(record, "workforce_limit", -1)
        if filled_raw < 0 and maximum_raw < 0:
            continue  # An unused special job placeholder.
        item = summary.setdefault(kind, {"type": kind, "filled": 0.0, "capacity": 0.0,
                                         "limit": 0.0, "capacity_known": False,
                                         "limit_known": False, "disabled": False})
        if filled_raw >= 0:
            item["filled"] += filled_raw / 100
        if maximum_raw >= 0:
            item["capacity"] += maximum_raw / 100
            item["capacity_known"] = True
        if limit_raw >= 0:
            item["limit"] += limit_raw / 100
            item["limit_known"] = True
    for item in summary.values():
        for key in ("filled", "capacity", "limit"):
            item[key] = round(item[key], 1)
        if not item["capacity_known"]:
            item["capacity"] = None
        if not item["limit_known"]:
            item["limit"] = None
        item["disabled"] = item["limit"] == 0 and (item["capacity"] or 0) > 0
    return sorted(summary.values(), key=lambda item: (-item["filled"], item["type"]))


def parse_known_intel(player: str) -> dict[int, float]:
    """Intel recorded for the player; exact foreign power still needs separate consent."""
    manager = block(player, "intel_manager")
    entries = block(manager, "intel")
    return {int(country_id): round(float(value), 1)
            for country_id, value in re.findall(
                r"\{\s*(\d+)\s*\{\s*intel=([-+]?\d+(?:\.\d+)?)", entries)}


def parse_policies(player: str) -> dict[str, str]:
    """Read the selected options, not the empire's assumed starting defaults."""
    return dict(re.findall(r'policy="([a-z0-9_]+)"\s+selected="([a-z0-9_]+)"', player))


MILITARY_POLICY_KEYS = (
    "fleet_doctrine", "weapon_preference", "defense_preference",
    "starbase_weapon_preference", "starbase_defense_preference",
    "platform_weapon_preference", "platform_defense_preference",
    "defense_platform_protocols",
    "arkship_weapon_preference", "waystation_defense_preference",
)


def is_military_policy_key(key: str) -> bool:
    return key in MILITARY_POLICY_KEYS or key.startswith(
        ("fleet_", "starbase_", "platform_", "weapon_preference_", "defense_preference_",
         "defense_platform_", "arkship_", "waystation_"))


def military_policy_details(policies: dict[str, str], game_dir: str,
                            version_match: str) -> list[dict]:
    """Resolve saved 4.5.2 IDs only against the verified installed base game."""
    keys = [key for key in MILITARY_POLICY_KEYS if key in policies]
    keys.extend(sorted(key for key in policies if is_military_policy_key(key) and key not in keys))
    selected = [(key, policies[key]) for key in keys]
    if not selected:
        return []
    output = [{"key": key, "selected_id": value, "policy_label": key,
               "selected_label": value, "status": "unverified"} for key, value in selected]
    if version_match != "match" or not game_dir:
        return output
    root = Path(game_dir).resolve()
    paths = [root / "common" / "policies" / "06_policies_fleets_and_starbases.txt",
             root / "localisation" / "english" / "main_3_l_english.yml",
             root / "localisation" / "english" / "defense_platform_policies_l_english.yml"]
    try:
        if any(not path.resolve().is_relative_to(root) or path.stat().st_size > 1_000_000
               for path in paths):
            return output
        definitions = paths[0].read_text(encoding="utf-8-sig")
        localization = "\n".join(path.read_text(encoding="utf-8-sig") for path in paths[1:])
    except (OSError, ValueError):
        return output
    labels = dict(re.findall(r'^\s*([a-zA-Z0-9_]+):\s*(?:\d+\s*)?"([^"\n]{1,160})"',
                             localization, re.MULTILINE))
    for item in output:
        option_ids = set(re.findall(r'(?m)^\s*name\s*=\s*"([a-z0-9_]+)"',
                                    block(definitions, item["key"], top_level=True)))
        policy_label = labels.get(f"policy_{item['key']}")
        option_label = labels.get(item["selected_id"])
        if (item["selected_id"] in option_ids and policy_label and option_label
                and "$" not in policy_label + option_label):
            item.update(policy_label=policy_label, selected_label=option_label,
                        status="verified_base_game")
        elif not option_ids:
            item["status"] = "missing_definition"
        elif item["selected_id"] not in option_ids:
            item["status"] = "unknown_option"
        else:
            item["status"] = "missing_label"
    return output


def parse_flag(player: str) -> dict:
    raw = block(player, "flag")
    icon, background = block(raw, "icon"), block(raw, "background")
    colors = re.findall(r'"([a-z_]+)"', block(raw, "colors"))
    return {
        "icon_category": scalar(icon, "category", ""),
        "icon_file": scalar(icon, "file", ""),
        "background_file": scalar(background, "file", ""),
        "colors": colors[:3],
    }


_CLIMATE_GROUPS: dict[str, str] = {
    "pc_continental": "wet", "pc_ocean": "wet", "pc_tropical": "wet",
    "pc_arid": "dry", "pc_desert": "dry", "pc_savannah": "dry",
    "pc_arctic": "cold", "pc_alpine": "cold", "pc_tundra": "cold",
    "pc_gaia": "gaia", "pc_nuked": "tomb", "pc_relic": "relic",
    "pc_city": "ecumenopolis", "pc_ringworld_habitable": "ringworld",
    "pc_habitat": "habitat", "pc_machine": "machine", "pc_hive": "hive",
}

_PREF_TRAIT_TO_CLIMATE: dict[str, tuple[str, str]] = {
    "trait_pc_continental_preference": ("pc_continental", "wet"),
    "trait_pc_ocean_preference": ("pc_ocean", "wet"),
    "trait_pc_tropical_preference": ("pc_tropical", "wet"),
    "trait_pc_arid_preference": ("pc_arid", "dry"),
    "trait_pc_desert_preference": ("pc_desert", "dry"),
    "trait_pc_savannah_preference": ("pc_savannah", "dry"),
    "trait_pc_arctic_preference": ("pc_arctic", "cold"),
    "trait_pc_alpine_preference": ("pc_alpine", "cold"),
    "trait_pc_tundra_preference": ("pc_tundra", "cold"),
    "trait_pc_gaia_preference": ("pc_gaia", "gaia"),
    "trait_pc_nuked_preference": ("pc_nuked", "tomb"),
    "trait_pc_habitat_preference": ("pc_habitat", "habitat"),
    "trait_pc_ringworld_habitable_preference": ("pc_ringworld_habitable", "ringworld"),
    "trait_pc_machine_preference": ("pc_machine", "machine"),
    "trait_pc_hive_preference": ("pc_hive", "hive"),
}


def _founder_species_info(game: str, player: str) -> dict:
    """Look up founder species class, economic traits, and climate preference safely."""
    empty = {"species_class": None, "traits": [], "climate_pref": None, "ideal_class": None}
    ref = (direct_scalar(player, "founder_species_ref", default=None)
           or direct_scalar(player, "species_index", default=None))
    if not ref or not str(ref).isdigit():
        return empty
    species_db = block(game, "species_db", top_level=True)
    if not species_db:
        return empty
    match = re.search(rf"(?m)^\t{int(ref)}\s*=\s*\{{", species_db)
    if not match:
        return empty
    opening = species_db.find("{", match.start(), match.end())
    try:
        entry = species_db[opening:matching_brace(species_db, opening)]
    except ValueError:
        return empty
    species_class = scalar(entry, "class", "") or ""
    norm_class = species_class.upper() if re.fullmatch(r"[A-Za-z0-9_]{1,40}", species_class) else None
    traits_block = block(entry, "traits")
    traits = list(dict.fromkeys(re.findall(r'\btrait\s*=\s*"(trait_[a-z0-9_]+)"', traits_block)))[:24]
    climate_pref = None
    ideal_class = None
    for tr in traits:
        if tr in _PREF_TRAIT_TO_CLIMATE:
            ideal_class, climate_pref = _PREF_TRAIT_TO_CLIMATE[tr]
            break
    return {
        "species_class": norm_class,
        "traits": traits,
        "climate_pref": climate_pref,
        "ideal_class": ideal_class,
    }


def _founder_species_class(game: str, player: str) -> str | None:
    """Look up the player's founder species class (e.g. MACHINE, LITHOID, HUM)."""
    return _founder_species_info(game, player)["species_class"]


def parse_empire_profile(player: str, policies: dict[str, str],
                         designs: list[dict] | None = None,
                         species_class: str | None = None,
                         species_traits: list[str] | None = None,
                         climate_pref: str | None = None,
                         ideal_class: str | None = None) -> dict:
    """Read empire authority, ethics, civics, origin, traditions, and shipset cues."""
    government = block(player, "government")
    authority = scalar(government, "authority", "") or ""
    origin = scalar(government, "origin", "") or ""
    civics = re.findall(r'"([a-z0-9_]+)"', block(government, "civics"))[:16]
    ethics = re.findall(r'\bethic\s*=\s*"([a-z0-9_]+)"', block(player, "ethos"))[:8]
    traditions = re.findall(r'"(tr_[a-z0-9_]+)"', block(player, "traditions"))[:80]
    ascension_perks = re.findall(r'"(ap_[a-z0-9_]+)"', block(player, "ascension_perks"))[:16]
    is_hive = authority == "auth_hive_mind"
    is_machine = authority == "auth_machine_intelligence"
    is_gestalt = is_hive or is_machine or "ethic_gestalt_consciousness" in ethics
    is_megacorp = authority == "auth_corporate"
    design_sizes = {str(item.get("size_key") or "").casefold() for item in (designs or [])}
    nomad_cues = [
        cue for cue, matched in (
            ("authority", "nomad" in authority.casefold()),
            ("origin", "nomad" in origin.casefold()),
            ("is_nomadic", direct_scalar(player, "is_nomadic", default="") == "yes"),
            ("policy", any(key.startswith(("arkship_", "waystation_")) for key in policies)),
            ("design", any("arkship" in size for size in design_sizes)),
        ) if matched
    ]
    is_nomad = bool(nomad_cues)
    is_wilderness = "wilderness" in origin.casefold()
    graphical_culture = (direct_scalar(player, "graphical_culture", default="") or "").casefold()
    bio_hulls = {"mauler", "weaver", "harbinger", "stinger"}
    if design_sizes & bio_hulls or "bio" in graphical_culture:
        shipset_kind = "biological"
    elif any("fauna" in size or "amoeba" in size or "tiyanki" in size for size in design_sizes):
        shipset_kind = "fauna"
    else:
        shipset_kind = "mechanical"
    norm_species = str(species_class or "").upper() or None
    civic_set = set(civics)
    uses_consumer_goods = (not is_gestalt) or bool(
        civic_set & {"civic_machine_servitor", "civic_machine_obsessional_directive"}
    )
    uses_food = (not is_machine and norm_species not in {"MACHINE", "LITHOID"}) or shipset_kind == "biological" or bool(
        civic_set & {
            "civic_machine_servitor", "civic_machine_assimilator", "civic_machine_catalytic",
            "civic_catalytic_processing", "civic_corporate_catalytic_processing", "civic_hive_catalytic_processing",
        }
    )
    detected_by = [
        cue for cue, present in (
            ("authority", bool(authority)),
            ("ethics", bool(ethics)),
            ("origin", bool(origin)),
            ("species", bool(norm_species)),
            *[("nomad:" + cue, True) for cue in nomad_cues],
        ) if present
    ]
    if authority or ethics:
        profile_confidence = "verified"
    elif detected_by:
        profile_confidence = "inferred"
    else:
        profile_confidence = "unknown"
    ideology_block = block(player, "ideology")
    ideology_has_body = bool(ideology_block and ideology_block.strip("{} \t\r\n"))
    ideology_scalar = direct_scalar(player, "ideology", default=None)
    ideology_active = True if (
        ideology_has_body
        or (ideology_scalar is not None and ideology_scalar.casefold() not in ("", "0", "4294967295", "none", "no", "null"))
    ) else None
    return {
        "authority": authority or None,
        "origin": origin or None,
        "civics": civics,
        "ethics": ethics,
        "traditions": traditions,
        "ascension_perks": ascension_perks,
        "species_class": norm_species,
        "species_traits": list(species_traits or [])[:24],
        "climate_pref": climate_pref,
        "ideal_class": ideal_class,
        "profile_confidence": profile_confidence,
        "detected_by": detected_by,
        "is_hive": is_hive,
        "is_machine": is_machine,
        "is_gestalt": is_gestalt,
        "is_megacorp": is_megacorp,
        "is_nomad": is_nomad,
        "is_wilderness": is_wilderness,
        "shipset_kind": shipset_kind,
        "uses_consumer_goods": uses_consumer_goods,
        "uses_food": uses_food,
        "ideology_active": ideology_active,
    }


VERDICT_LABELS = {
    "fix_now": "Attention Needed",
    "rebalance": "Optimize Job/Role",
    "build_for_empire": "Contribute to Empire",
    "keep_as_is": "Stable",
}
VERDICT_ORDER = {"fix_now": 0, "rebalance": 1, "build_for_empire": 2, "keep_as_is": 3}


def _safe_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _top_level_scalar(entry: str, key: str) -> str | None:
    """Read key=value only at the outer level of a `{...}` block entry (ignoring nested subblocks)."""
    body = entry.strip()
    if body.startswith("{") and body.endswith("}"):
        body = body[1:-1]
    depth = 0
    in_quotes = False
    escape = False
    top_chars: list[str] = []
    for ch in body:
        if escape:
            if depth == 0:
                top_chars.append(ch)
            escape = False
            continue
        if ch == "\\" and in_quotes:
            if depth == 0:
                top_chars.append(ch)
            escape = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
            if depth == 0:
                top_chars.append(ch)
            continue
        if not in_quotes:
            if ch == "{":
                depth += 1
                continue
            if ch == "}":
                depth = max(0, depth - 1)
                continue
        if depth == 0:
            top_chars.append(ch)
    return scalar("".join(top_chars), key, None)


def parse_factions(game: str, player_id: int) -> list[dict]:
    """Read player-owned political factions safely from pop_factions."""
    section = block(game, "pop_factions", top_level=True)
    if not section:
        return []
    factions: list[dict] = []
    for fid, entry in indexed_entries(section, 1):
        owner = direct_scalar(entry, "country", tabs=2, default=None)
        if owner is None:
            owner = _top_level_scalar(entry, "country")
        if owner is None or not str(owner).isdigit() or int(owner) != player_id:
            continue
        ftype = _top_level_scalar(entry, "type") or ""
        name = parse_name(entry, display_token(ftype) if ftype else f"Faction {fid}")
        raw_app = _top_level_scalar(entry, "faction_approval")
        approval = None
        if raw_app is not None:
            try:
                val = float(raw_app)
                if math.isfinite(val):
                    approval = round(val * 100) if 0.0 <= val <= 1.0 else round(val)
            except (ValueError, OverflowError):
                approval = None
        raw_sup = _top_level_scalar(entry, "support")
        support = None
        if raw_sup is not None:
            try:
                val = float(raw_sup)
                if math.isfinite(val):
                    support = round(val * 100, 1) if 0.0 <= val <= 1.0 else round(val, 1)
            except (ValueError, OverflowError):
                support = None
        factions.append({
            "id": fid, "name": name[:MAX_LABEL_LENGTH],
            "type": ftype[:64] or None, "approval": approval, "support": support,
        })
    factions.sort(key=lambda item: (item["support"] if item["support"] is not None else -1, item["name"]), reverse=True)
    return factions[:12]


def parse_ideology_state(game: str, player: str, player_id: int, profile: dict) -> dict:
    """Defensively read player's own Willpower 4.6 ideology state when present in save."""
    ideology_scalar = direct_scalar(player, "ideology", default=None)
    active = bool(profile.get("ideology_active"))
    state: dict = {
        "active": active, "name": None, "ethic": None,
        "strength": None, "strength_share": None, "momentum": None,
        "is_authority": None, "tenets": [], "has_force_of_will": False,
        "is_absolute_ethic": any("ethic_absolute_" in str(e).lower() for e in (profile.get("ethics") or [])),
    }
    if "ap_force_of_will" in {str(p).lower() for p in (profile.get("ascension_perks") or [])}:
        state["has_force_of_will"] = True

    entry = ""
    try:
        # Match direct country-level ideology={...} block first; ignore sentinel IDs 0 and 4294967295.
        m_direct = re.search(r"(?m)^\t{2}ideology\s*=\s*\{", player)
        if m_direct:
            opening = player.find("{", m_direct.start(), m_direct.end())
            candidate = player[opening:matching_brace(player, opening)]
            if candidate.strip("{} \t\r\n"):
                entry = candidate
        if not entry and ideology_scalar and str(ideology_scalar).isdigit() and str(ideology_scalar) not in ("0", "4294967295"):
            target_id = int(ideology_scalar)
            for sec_name in ("ideologies", "ideology"):
                section = block(game, sec_name, top_level=True)
                if not section:
                    continue
                for iid, rec in indexed_entries(section, 1):
                    if iid == target_id:
                        entry = rec
                        break
                if entry:
                    break
    except ValueError:
        return state
    if not entry:
        return state

    state["active"] = True
    raw_name = parse_name(entry, "")
    if raw_name:
        state["name"] = raw_name[:MAX_LABEL_LENGTH]
    eth_raw = _top_level_scalar(entry, "ethic") or _top_level_scalar(entry, "ethics")
    if eth_raw:
        state["ethic"] = eth_raw[:64]
    for src_key, dst_key in (("strength", "strength"), ("ideological_strength", "strength"),
                             ("strength_share", "strength_share"), ("share", "strength_share"),
                             ("momentum", "momentum")):
        if state[dst_key] is not None:
            continue
        raw_num = _top_level_scalar(entry, src_key)
        if raw_num is not None:
            val = _safe_float(raw_num, default=float("nan"))
            if math.isfinite(val):
                if dst_key == "strength_share":
                    scaled = val * 100 if (0.0 < val < 1.0 or (val == 1.0 and "." in str(raw_num))) else val
                    state[dst_key] = round(min(100.0, max(0.0, scaled)), 1)
                elif dst_key == "strength":
                    state[dst_key] = round(max(0.0, val), 1)
                else:
                    state[dst_key] = round(val, 1)
    auth_raw = _top_level_scalar(entry, "authority") or _top_level_scalar(entry, "leader") or _top_level_scalar(entry, "owner")
    if auth_raw is not None and str(auth_raw).isdigit():
        state["is_authority"] = int(auth_raw) == player_id
    try:
        tenets_block = block(entry, "tenets")
    except ValueError:
        tenets_block = ""
    if tenets_block:
        tokens = re.findall(r'"([A-Za-z0-9_ -]{2,80})"', tenets_block)
        state["tenets"] = [display_token(t, "tenet_") for t in tokens[:4]]
    return state


def _empire_bottlenecks(empire_net: dict, profile: dict,
                        net_known: dict | None = None) -> list[dict]:
    """Order live empire bottlenecks: input/strategic deficits first, then alloys/trade/growth."""
    uses_food = profile.get("uses_food", not profile.get("is_machine"))
    uses_cg = profile.get("uses_consumer_goods", not profile.get("is_gestalt"))
    items: list[dict] = []
    checks = [
        ("food", 0, "Food deficit", uses_food),
        ("energy", 0, "Energy deficit", True),
        ("minerals", 0, "Mineral deficit", True),
        ("consumer_goods", 0, "Consumer Goods deficit", uses_cg),
        ("exotic_gases", 0, "Exotic Gases deficit", True),
        ("volatile_motes", 0, "Volatile Motes deficit", True),
        ("rare_crystals", 0, "Rare Crystals deficit", True),
        ("trade", 0, "Trade deficit", True),
        ("alloys", 0, "Alloy deficit", True),
        ("alloys", 25, "Alloy growth", True),
        ("trade", 15, "Tight Trade buffer", True),
    ]
    seen_res: set[str] = set()
    for res, threshold, label, enabled in checks:
        if not enabled or res in seen_res:
            continue
        if net_known is not None and not net_known.get(res, False):
            continue
        raw = empire_net.get(res)
        if raw is None:
            continue
        val = _safe_float(raw, default=float("nan"))
        if not math.isfinite(val):
            continue
        if val < threshold:
            seen_res.add(res)
            items.append({
                "resource": res, "net": val, "label": label,
                "urgent": val < 0, "text": f"{label} ({val:+.1f}/mo)",
            })
    return items


def _workforce_kpis(planet: dict) -> dict:
    jobs = planet.get("jobs") or []
    filled = 0.0
    allowed = 0.0
    disabled_types: list[str] = []
    has_cap = False
    for job in jobs:
        if not isinstance(job, dict):
            continue
        cap = job.get("capacity")
        if cap is None:
            continue
        cap_val = max(0.0, _safe_float(cap, 0.0))
        has_cap = True
        lim = job.get("limit")
        eff_cap = min(cap_val, max(0.0, _safe_float(lim, cap_val))) if lim is not None else cap_val
        filled += max(0.0, _safe_float(job.get("filled"), 0.0))
        allowed += eff_cap
        if job.get("disabled"):
            disabled_types.append(str(job.get("type") or ""))
    open_jobs = round(max(0.0, allowed - filled), 1) if has_cap else None
    pct = round(100.0 * filled / allowed) if has_cap and allowed > 0 else None
    return {
        "filled": round(filled, 1) if has_cap else None,
        "allowed": round(allowed, 1) if has_cap else None,
        "open_jobs": open_jobs,
        "workforce_pct": min(100, pct) if pct is not None else None,
        "disabled_types": disabled_types,
    }


_PLANET_MODIFIER_ROLE_HINTS: dict[str, tuple[str, str, int]] = {
    "mineral_rich": ("minerals", "Mineral Rich (+15% Minerals)", 38),
    "ultra_rich": ("minerals", "Mineral Rich Ultra (+25% Minerals)", 50),
    "high_gravity": ("minerals", "High Gravity (+Mining)", 22),
    "asteroid_belt": ("minerals", "Asteroid Belt (+Mining)", 20),
    "lush": ("food", "Lush Planet (+20% Food & +10% Hab)", 38),
    "lush_planet": ("food", "Lush Planet (+20% Food & +10% Hab)", 38),
    "hazardous_weather": ("energy", "Hazardous Weather (+20% Energy)", 38),
    "strong_magnetic_field": ("energy", "Strong Magnetic Field (+Energy/Physics)", 26),
    "wild_storms": ("research", "Wild Storms (+20% Physics)", 40),
    "titanic_life": ("research", "Titanic Life (+25% Society)", 42),
    "atmospheric_hallucinogen": ("research", "Atmospheric Hallucinogen (+Research)", 32),
    "natural_beauty": ("unity", "Natural Beauty (+25% Migration/Unity)", 24),
    "bleak": ("trade", "Bleak (-Habitability; Trade ignores Hab)", 18),
    "bleak_planet": ("trade", "Bleak (-Habitability; Trade ignores Hab)", 18),
}


def _estimate_habitability(planet: dict, profile: dict) -> dict:
    """Estimate a colony's habitability band honestly from planet class, modifiers, and founder species."""
    class_key = str(planet.get("class_key") or "").lower()
    raw_mods = planet.get("modifiers")
    modifiers = {str(m).lower() for m in raw_mods} if isinstance(raw_mods, (list, tuple, set)) else set()
    raw_traits = profile.get("species_traits")
    traits = {str(t).lower() for t in raw_traits} if isinstance(raw_traits, (list, tuple, set)) else set()
    is_machine = bool(profile.get("is_machine")) or profile.get("species_class") == "MACHINE"
    is_hive = bool(profile.get("is_hive"))
    is_lithoid = profile.get("species_class") == "LITHOID" or "trait_lithoid" in traits
    is_subterranean = "trait_subterranean" in traits or "cave_dweller" in str(profile.get("origin") or "").lower()
    is_aquatic = "trait_aquatic" in traits
    climate_pref = str(profile.get("climate_pref") or "").lower()
    ideal_class = str(profile.get("ideal_class") or "").lower()

    if not class_key:
        return {"band": "unknown", "pct_est": None, "note": "Planet class not recorded; check in-game Habitability."}

    base: int | None = None
    reason = ""
    if is_machine:
        base, reason = 100, "Machine species (high universal habitability)"
    elif class_key in ("pc_gaia", "pc_ringworld_habitable", "pc_city"):
        base, reason = 100, f"{planet.get('class') or 'Special'} world (100% base habitability)"
    elif class_key == "pc_relic":
        base, reason = 80, "Relic World (80% base habitability)"
    elif class_key == "pc_hive":
        base = 100 if is_hive else 0
        reason = "Hive World (100% for Hive Minds)" if is_hive else "Hive World (uninhabitable for non-Hives)"
    elif class_key == "pc_machine":
        base, reason = (100 if is_machine else 0), "Machine World"
    elif class_key == "pc_habitat":
        base = 80 if climate_pref == "habitat" or "trait_void_dweller" in traits else 70
        reason = "Orbital Habitat"
    elif class_key == "pc_nuked":
        if climate_pref == "tomb" or "trait_survivor" in traits:
            base, reason = 80, "Tomb World match"
        else:
            base, reason = 0, "Tomb World (0% base habitability)"
    elif climate_pref:
        planet_group = _CLIMATE_GROUPS.get(class_key, "")
        if is_aquatic and class_key == "pc_ocean":
            base, reason = 100, "Aquatic species on Ocean World (+20% hab)"
        elif ideal_class and class_key == ideal_class:
            base, reason = 80, f"Exact founder climate match ({planet.get('class')})"
        elif planet_group and planet_group == climate_pref:
            base, reason = 60, f"Same climate group ({climate_pref.title()})"
        elif planet_group in ("wet", "dry", "cold"):
            base = 20
            reason = f"Opposite climate ({planet_group.title()} vs {climate_pref.title()} preference)"
    if base is None:
        return {"band": "unknown", "pct_est": None, "note": f"{planet.get('class') or class_key} — verify exact Habitability in game."}

    bonus = 0
    if is_lithoid and not is_machine:
        bonus += 50
        if base < 100:
            reason += " + Lithoid (+50%)"
    if "trait_adaptive" in traits:
        bonus += 10
    elif "trait_extremely_adaptive" in traits:
        bonus += 20
    elif "trait_nonadaptive" in traits:
        bonus -= 10
    if "lush" in modifiers or "lush_planet" in modifiers:
        bonus += 10
    if "bleak" in modifiers or "bleak_planet" in modifiers or "high_gravity" in modifiers:
        bonus -= 5
    if "hazardous_weather" in modifiers:
        bonus -= 10
    if is_aquatic and class_key not in ("pc_ocean", "pc_gaia", "pc_ringworld_habitable", "pc_city"):
        if _CLIMATE_GROUPS.get(class_key) in ("dry", "cold"):
            bonus -= 20

    est = max(0, min(100, base + bonus))
    if is_subterranean and est < 50:
        est = 50
        reason += " (Subterranean 50% min)"
    band = "high" if est >= 75 else "moderate" if est >= 55 else "low"
    return {
        "band": band,
        "pct_est": est,
        "note": f"~{est}% estimated ({reason}; verify multi-species mix in game)",
    }


def _growth_building_advice(planet: dict, profile: dict, snapshot: dict | None,
                            hab: dict, wf: dict) -> dict:
    """Decide Luxury Residences vs Gene Clinics (Medical Center) vs Pop Assembly for this colony."""
    is_gestalt = bool(profile.get("is_gestalt"))
    is_machine = bool(profile.get("is_machine")) or profile.get("species_class") == "MACHINE"
    is_hive = bool(profile.get("is_hive"))
    pops = _safe_float(planet.get("pops"), 0.0)
    free_housing = _safe_float(planet.get("free_housing"), 0.0)
    free_amenities = _safe_float(planet.get("free_amenities"), 0.0)
    open_jobs = wf.get("open_jobs")
    wf_pct = wf.get("workforce_pct")
    workforce_starved = (open_jobs is not None and open_jobs >= 3) or (wf_pct is not None and wf_pct < 80)

    raw_built = planet.get("building_types")
    built = {str(b).lower() for b in raw_built} if isinstance(raw_built, (list, tuple, set)) else set()
    tech_block = (snapshot or {}).get("technology")
    raw_res = tech_block.get("researched") if isinstance(tech_block, dict) else None
    researched = set(raw_res.keys()) if isinstance(raw_res, dict) else set()
    has_assembly = bool(built & {
        "building_robot_assembly_plant", "building_robot_assembly_complex",
        "building_clone_vats", "building_spawning_pool", "building_offspring_nest",
        "building_machine_assembly_plant", "building_machine_assembly_complex",
    })
    has_clinic = bool(built & {"building_clinic", "building_hospital"})
    has_clinic_tech = "tech_frontier_health" in researched
    has_robot_tech = "tech_robotic_workers" in researched
    hab_est = hab.get("pct_est")

    if is_machine:
        if not has_assembly:
            return {
                "building": "Machine Assembly Plant",
                "choice": "assembly",
                "why": "Dedicated Replicator assembly is your primary pop engine on every Machine colony.",
                "comparison": "Add Drone Storage (0 jobs) only when Free Housing (< 8) or Amenities dip.",
            }
        return {
            "building": "Drone Storage" if free_housing < 8 or free_amenities < 4 else "Assembly already active",
            "choice": "housing" if free_housing < 8 or free_amenities < 4 else "hold",
            "why": "Machine Assembly is already built; keep Free Housing positive to avoid overcrowding penalties.",
            "comparison": "Drone Storage needs 0 drones (keeps workers on Alloys/Energy/Research).",
        }

    if is_hive:
        if not has_assembly:
            return {
                "building": "Spawning Pools",
                "choice": "assembly",
                "why": "Spawning Pools (+2 organic Pop Assembly + Amenities) is mandatory on every Hive colony.",
                "comparison": "Pair with Hive Warrens (0 jobs) when Free Housing drops below ~10 to sustain Logistic Growth.",
            }
        return {
            "building": "Hive Warren" if free_housing < 10 or free_amenities < 3 else "Clone Vats (if unlocked) or Hold",
            "choice": "housing" if free_housing < 10 or free_amenities < 3 else "hold",
            "why": "Spawning Pools are already built; keep planetary capacity (Free Housing) high for Logistic Growth.",
            "comparison": "Hive Warrens add Housing & Amenities with 0 drone jobs.",
        }

    # Individualist empires: Luxury Residences vs Gene Clinics (Medical Center) vs Robot Assembly.
    if not has_assembly and has_robot_tech and pops >= 8 and not workforce_starved:
        return {
            "building": "Robot Assembly Plants",
            "choice": "assembly",
            "why": "Parallel Robot Assembly adds flat +2 pop assembly/mo — faster payback than Gene Clinics alone.",
            "comparison": "Use Luxury Residences (0 jobs) if Housing/Amenities are tight; add Gene Clinics later if Habitability < 75% or once mature.",
        }

    if pops < 15 or workforce_starved or free_housing < 10:
        reasons = []
        if pops < 15:
            reasons.append(f"young colony ({pops:g} pops)")
        if workforce_starved:
            reasons.append("workforce-starved (open jobs)")
        if free_housing < 10:
            reasons.append(f"low free housing ({free_housing:+.1f} limits Logistic Growth)")
        return {
            "building": "Luxury Residences",
            "choice": "luxury_residence",
            "why": f"Recommended over Gene Clinics here: {', '.join(reasons)}. Luxury Residences use 0 pops, immediately raising Housing (Logistic Growth) and +5 Amenities.",
            "comparison": "Gene Clinics lock 2 Medical Workers away from production and take ~40–60+ years to repay on small or workforce-starved colonies.",
        }

    if not has_clinic and ((hab_est is not None and hab_est < 75) or (has_assembly and pops >= 20)):
        why = (f"Low/moderate estimated Habitability (~{hab_est}%): Medical Workers add +2.5–5% Habitability (cutting upkeep & boosting output across all {pops:g} pops) plus +5–10% Pop Growth."
               if hab_est is not None and hab_est < 75
               else f"Mature colony ({pops:g} pops) with active Pop Assembly: Gene Clinics multiply BOTH organic growth and assembly simultaneously while supplying Amenities.")
        tech_note = "" if has_clinic_tech else " (Requires Frontier Health tech first; use Luxury Residences until unlocked.)"
        return {
            "building": "Gene Clinics (Medical Center)" if has_clinic_tech else "Luxury Residences (until Frontier Health)",
            "choice": "gene_clinic" if has_clinic_tech else "luxury_residence",
            "why": why + tech_note,
            "comparison": "Luxury Residences remain better if you drop into a workforce shortage or need 0-pop Housing.",
        }

    return {
        "building": "Luxury Residences (or keep slot for Specialty)",
        "choice": "luxury_residence",
        "why": (f"High habitability (~{hab_est}%)" if hab_est is not None else "Comfortable housing/amenities") +
               " without stacked Pop Assembly: Luxury Residences (0 jobs) or Robot Assembly Plants beat Gene Clinics in pop ROI.",
        "comparison": "Switch to Gene Clinics later once you stack Clone Vats / Robot Assembly or settle lower-habitability (<75%) worlds.",
    }


def _colony_purpose(planet: dict, empire_net: dict, profile: dict,
                    bottlenecks: list[dict], share_label: str,
                    net_known: dict | None = None,
                    snapshot: dict | None = None,
                    wf: dict | None = None) -> dict:
    desig_key = str(planet.get("designation_key") or "col_colony").lower()
    desig = planet.get("designation") or "Colony"
    class_key = str(planet.get("class_key") or "").lower()
    size = int(_safe_float(planet.get("size"), 0))
    pops = _safe_float(planet.get("pops"), 0.0)
    is_gestalt = bool(profile.get("is_gestalt"))
    is_megacorp = bool(profile.get("is_megacorp"))
    uses_food = profile.get("uses_food", not profile.get("is_machine"))
    uses_cg = profile.get("uses_consumer_goods", not is_gestalt)
    raw_traits = profile.get("species_traits")
    traits = {str(t).lower() for t in raw_traits} if isinstance(raw_traits, (list, tuple, set)) else set()
    raw_ethics = profile.get("ethics")
    ethics = {str(e).lower() for e in raw_ethics} if isinstance(raw_ethics, (list, tuple, set)) else set()
    raw_mods = planet.get("modifiers")
    modifiers = [str(m).lower() for m in raw_mods] if isinstance(raw_mods, (list, tuple, set)) else []
    deposits = planet.get("deposits") if isinstance(planet.get("deposits"), dict) else {}
    produces = planet.get("produces") if isinstance(planet.get("produces"), dict) else {}
    hab = _estimate_habitability(planet, profile)
    growth_tip = _growth_building_advice(planet, profile, snapshot, hab, wf or {})

    raw_trade = empire_net.get("trade") if (net_known is None or net_known.get("trade", False)) else None
    trade_net = _safe_float(raw_trade, default=float("nan")) if raw_trade is not None else None
    if trade_net is not None and not math.isfinite(trade_net):
        trade_net = None
    local_deficits = [k for k, v in (planet.get("profits") or {}).items() if _safe_float(v, 0.0) < -5]
    trade_warning = (
        f"Empire Trade is {trade_net:+.1f}/mo — keep light local balance or add Trade jobs before deep specialization."
        if trade_net is not None and trade_net < 15 and (local_deficits or desig_key != "col_colony")
        else None
    )

    # Multi-factor scoring across all valid roles based on Planet Class/Modifiers + Deposits + Species Traits + Empire Need.
    year = 0
    try:
        year = int(str((snapshot or {}).get("date") or "").split(".")[0])
    except (ValueError, TypeError):
        year = 0
    at_war = any(
        isinstance(c, dict) and any(isinstance(w, dict) and w.get("against_player") for w in (c.get("wars") or []))
        for c in ((snapshot or {}).get("contacts") or [])
    )

    role_meta = {
        "minerals": ("Mining World (+25% Miner)", True),
        "energy": ("Generator World (+25% Technician)", True),
        "food": ("Agri-World (+25% Farmer)", uses_food),
        "alloys": ("Forge World (+15% Metallurgist)", True),
        "consumer_goods": ("Factory World (+15% Artisan)", uses_cg),
        "research": ("Tech-World (-20% Researcher upkeep)", True),
        "unity": ("Unification World (+Unity)", True),
        "trade": ("Trade World (+20% Trade)", not is_gestalt),
    }
    scores: dict[str, int] = {k: 0 for k, (_, ok) in role_meta.items() if ok}
    reasons_by_role: dict[str, list[str]] = {k: [] for k in scores}

    def bump(role: str, pts: int, why: str) -> None:
        if role in scores:
            scores[role] += pts
            if why and why not in reasons_by_role[role]:
                reasons_by_role[role].append(why)

    # 1. Planet Class & Modifiers
    if class_key == "pc_relic":
        bump("research", 55, "Relic World (+Research & Spire)")
    elif class_key == "pc_city":
        bump("alloys", 55, "Ecumenopolis (Foundry Arcologies)")
        bump("consumer_goods", 35, "Ecumenopolis (Industrial Arcologies)")
    elif class_key == "pc_ringworld_habitable":
        bump("research", 50, "Ring World (Research Segments)")
        bump("trade", 35, "Ring World (Commercial Segments)")
    for mod in modifiers:
        if mod in _PLANET_MODIFIER_ROLE_HINTS:
            r_key, r_label, pts = _PLANET_MODIFIER_ROLE_HINTS[mod]
            bump(r_key, pts, r_label)

    # 2. Deposits & Planet Size
    m_dep = int(_safe_float(deposits.get("minerals"), 0))
    e_dep = int(_safe_float(deposits.get("energy"), 0))
    f_dep = int(_safe_float(deposits.get("food"), 0))
    if m_dep >= 3:
        bump("minerals", min(36, m_dep * 6), f"{m_dep} mining deposit features")
    if e_dep >= 3:
        bump("energy", min(36, e_dep * 6), f"{e_dep} generator deposit features")
    if f_dep >= 3:
        bump("food", min(32, f_dep * 5), f"{f_dep} farming deposit features")

    if size >= 18 and max(m_dep, e_dep, f_dep) < 5:
        bump("alloys", 24, f"Large world (Size {size}) — uncapped Industrial districts")
        bump("consumer_goods", 16, f"Large world (Size {size}) — uncapped Industrial districts")
    elif 0 < size <= 14 and max(m_dep, e_dep, f_dep) < 4:
        bump("research", 26, f"Compact world (Size {size}) — ideal for building-driven Labs")
        bump("unity", 16, f"Compact world (Size {size}) — ideal for building-driven Unity")

    # 3. Founder Species Traits & Climate Fit
    if "trait_industrious" in traits or "trait_subterranean" in traits or profile.get("species_class") == "LITHOID":
        bump("minerals", 18, "Mining-favored founder species")
    if "trait_ingenious" in traits:
        bump("energy", 18, "Ingenious founder species (+15% Energy)")
    if "trait_agrarian" in traits:
        bump("food", 18, "Agrarian founder species (+15% Food)")
    if "trait_intelligent" in traits or any(t.startswith("trait_natural_") for t in traits):
        bump("research", 18, "Research-favored founder species")
    if "trait_thrifty" in traits or is_megacorp or any("xenophile" in e for e in ethics):
        bump("trade", 18, "Trade-favored species/ethic")
    if "trait_aquatic" in traits and class_key == "pc_ocean":
        bump("minerals", 14, "Aquatic on Ocean World (+10% basic districts)")
        bump("energy", 14, "Aquatic on Ocean World (+10% basic districts)")
        bump("food", 14, "Aquatic on Ocean World (+10% basic districts)")
    if hab["band"] == "low" and not is_gestalt:
        bump("trade", 24, f"Low estimated Habitability (~{hab['pct_est']}%) — Trade ignores Habitability penalty")

    # 4. Live Empire Need & Campaign Phase
    for rank_idx, b in enumerate(bottlenecks[:4]):
        res = b["resource"]
        if res in scores:
            pts = (30 if b["urgent"] else 16) - rank_idx * 4
            bump(res, max(8, pts), f"Empire {b['text']}")
    if 0 < year < 2245 and not at_war:
        bump("minerals", 12, "Early game infrastructure demand")
        bump("research", 8, "Early tech snowball")
    elif at_war:
        bump("alloys", 22, "Active war — fleet alloy surge")
        bump("energy", 12, "Active war — fleet energy upkeep")

    # Existing strong production tie-breaker
    for res_key in ("minerals", "energy", "food", "alloys", "consumer_goods", "trade"):
        if _safe_float(produces.get(res_key), 0.0) >= 20:
            bump(res_key, 10, f"Already producing {produces[res_key]:g} {res_key.replace('_', ' ')}/mo")

    best_role = max(scores, key=lambda k: (scores[k], k == "research")) if scores else "research"
    best_label = role_meta[best_role][0]
    best_reasons = reasons_by_role.get(best_role, [])[:3]

    if "capital" in desig_key:
        return {
            "current": desig, "recommended": "Keep Balanced Core (Capital bonus)",
            "aligned": True, "share": share_label, "trade_warning": trade_warning,
            "reason": "Empire Capital boosts all jobs and stability; keep mixed early to fill empire gaps.",
            "reasons": best_reasons or ["Empire Capital (+all job output & stability)"],
            "best_fit": best_label, "habitability": hab, "growth_tip": growth_tip,
        }

    specialized_tags = ("mining", "generator", "farm", "agri", "foundry", "forge", "factory",
                        "industrial", "research", "tech", "unity", "bureaucratic", "trade", "fortress")
    if any(tag in desig_key for tag in specialized_tags):
        return {
            "current": desig, "recommended": f"Keep {desig}",
            "aligned": True, "share": share_label, "trade_warning": trade_warning,
            "reason": f"Already specialized as {desig}; keep aligned to preserve designation bonuses and ascension tiers.",
            "reasons": best_reasons or [f"Specialized {desig}"],
            "best_fit": best_label, "habitability": hab, "growth_tip": growth_tip,
        }

    if pops < 10:
        return {
            "current": desig, "recommended": f"Developing Colony → plan {best_label.split(' (')[0]}",
            "aligned": True, "share": share_label, "trade_warning": trade_warning,
            "reason": f"Young colony (< 10 pops); keep lean while growing toward {best_label}.",
            "reasons": best_reasons or ["Young colony (< 10 pops)"],
            "best_fit": best_label, "habitability": hab, "growth_tip": growth_tip,
        }

    return {
        "current": desig, "recommended": best_label,
        "aligned": False, "share": share_label, "trade_warning": trade_warning,
        "reason": "; ".join(best_reasons) + "." if best_reasons else f"Best fit for Size {size or '?'} colony.",
        "reasons": best_reasons or [f"Size {size or '?'} fit"],
        "best_fit": best_label, "habitability": hab, "growth_tip": growth_tip,
    }


DESIG_RESOURCE_TAGS = {
    "minerals": ("mining", "mineral"),
    "energy": ("generator", "energy"),
    "food": ("farm", "agri", "food"),
    "alloys": ("foundry", "forge", "industrial", "capital"),
    "consumer_goods": ("factory", "industrial"),
    "trade": ("trade", "commercial"),
}


def evaluate_colony(planet: dict, all_planets: list[dict], snapshot: dict,
                    game_dir: str = "") -> dict:
    """Compute Colony KPIs, Purpose, and Empire-Aware Verdict (Attention Needed / Optimize / Contribute / Stable)."""
    from .ui_menus import compose_menu_paths, resolve_menu_path
    player = (snapshot or {}).get("player") or {}
    empire_net = player.get("net") or {}
    net_known = player.get("net_known")
    profile = player.get("profile") or {}
    is_gestalt = bool(profile.get("is_gestalt"))
    is_machine = bool(profile.get("is_machine"))
    is_hive = bool(profile.get("is_hive"))
    is_nomad = bool(profile.get("is_nomad"))
    wf = _workforce_kpis(planet)
    bottlenecks = _empire_bottlenecks(empire_net, profile, net_known=net_known)
    # Empire output share for this colony's top produced resource.
    produces = planet.get("produces") or {}
    share_map: dict[str, int] = {}
    pops_val = _safe_float(planet.get("pops"), 0.0)
    top_share_label = f"{pops_val:g} pops"
    best_share = 0
    for res in ("alloys", "minerals", "energy", "food", "consumer_goods", "trade", "unity"):
        amt = _safe_float(produces.get(res), 0.0)
        if amt <= 0:
            continue
        total = sum(_safe_float((p.get("produces") or {}).get(res), 0.0) for p in all_planets) or amt
        pct = round(100 * amt / total)
        share_map[res] = pct
        if pct > best_share:
            best_share = pct
            top_share_label = f"{pct}% {res.replace('_', ' ').title()}"
    local_deficits = {k: _safe_float(v, 0.0) for k, v in (planet.get("profits") or {}).items() if _safe_float(v, 0.0) < 0}
    amenities = _safe_float(planet.get("free_amenities"), 0.0)
    housing = _safe_float(planet.get("free_housing"), 0.0)
    stability = _safe_float(planet.get("stability"), 50.0)
    crime = _safe_float(planet.get("crime"), 0.0)
    pname = planet.get("name") or f"Colony {planet.get('id', '?')}"
    kpis = {
        "stability": stability,
        "amenities": amenities,
        "crime": crime,
        "housing": housing,
        "workforce_pct": wf["workforce_pct"],
        "open_jobs": wf["open_jobs"],
        "filled_jobs": wf["filled"],
        "allowed_jobs": wf["allowed"],
        "local_deficits": local_deficits,
        "empire_share": share_map,
        "share_label": top_share_label,
    }
    if is_nomad:
        rec = planet_recommendation(planet, empire_net, profile=profile, snapshot=snapshot, game_dir=game_dir)
        verdict = "fix_now" if rec["level"] == "urgent" else "keep_as_is"
        return {**rec, "verdict": verdict, "verdict_label": VERDICT_LABELS[verdict],
                "empire_need": "Nomadic Arkship focus", "purpose": None, "kpis": kpis}

    purpose = _colony_purpose(planet, empire_net, profile, bottlenecks, top_share_label,
                              net_known=net_known, snapshot=snapshot, wf=wf)
    crime_name = "Deviancy" if is_gestalt else "Crime"

    # 1. Attention Needed (Fix Now): Revolt, Crime/Deviancy >= 30%, Amenities < 0, Overcrowded < 0, Stability < 50%.
    if stability < 25 or amenities < 0 or crime >= 30 or housing < 0 or stability < 50:
        if crime >= 30 and stability >= 25 and amenities >= 0:
            enforcer_unit = "Sentinel Posts (or enable Patrol Drones)" if is_gestalt else "Precinct Houses (or enable Enforcers)"
            nav = resolve_menu_path("planet_buildings", target=enforcer_unit.split(" (")[0], planet=pname, game_dir=game_dir)
            base_rec = {
                "level": "urgent", "title": f"Reduce {crime_name.lower()}",
                "action": f"Build {enforcer_unit} on {pname}.",
                "reason": f"{crime_name} is {crime:.0f}% (at or above the 30% event threshold).",
                "ui_path": nav["ui_path"], "hotkey": nav["hotkey"],
            }
            rec = _attach_planet_rule(base_rec, "deviancy" if is_gestalt else "crime", planet, snapshot, game_dir)
        elif housing < 0 and stability >= 25 and amenities >= 0:
            h_unit = "Nexus District" if is_machine else ("Hive District" if is_hive else "City District")
            nav = resolve_menu_path("planet_districts", target=h_unit, planet=pname, game_dir=game_dir)
            base_rec = {
                "level": "urgent", "title": "Fix overcrowding",
                "action": f"Build a {h_unit} on {pname} immediately.",
                "reason": f"Housing is {housing:+.1f}, which lowers stability and pushes pops to emigrate.",
                "ui_path": nav["ui_path"], "hotkey": nav["hotkey"],
            }
            rec = _attach_planet_rule(base_rec, "housing", planet, snapshot, game_dir)
        else:
            rec = planet_recommendation(planet, empire_net, profile=profile, snapshot=snapshot, game_dir=game_dir)
        need = f"Colony health ({rec['title']})"
        if bottlenecks:
            need += f" · Empire: {bottlenecks[0]['text']}"
        return {**rec, "verdict": "fix_now", "verdict_label": VERDICT_LABELS["fix_now"],
                "empire_need": need, "purpose": purpose, "kpis": kpis}

    # Check if workforce is starved (>= 3 open jobs or < 80% utilization).
    workforce_starved = (wf["open_jobs"] is not None and wf["open_jobs"] >= 3) or (
        wf["workforce_pct"] is not None and wf["workforce_pct"] < 80
    )
    urgent_bottlenecks = [b for b in bottlenecks if b["urgent"]]
    strat_upkeep = [
        r for r in STRATEGIC_RESOURCES
        if _safe_float((planet.get("upkeep") or {}).get(r), 0.0) > 0
        and (net_known is None or net_known.get(r, False))
        and _safe_float(empire_net.get(r), 0.0) < 0
    ]

    # 2. Optimize Job/Role (Rebalance): Workforce-starved + active empire deficit, OR excess amenities > +20, OR generic role mismatch.
    if workforce_starved and urgent_bottlenecks:
        lead = urgent_bottlenecks[0]
        res = lead["resource"]
        res_label = res.replace("_", " ")
        tips = [f"Prioritize open {res_label} jobs on {pname} and cap surplus resource or excess amenity jobs"]
        refs = [f"planet_population:Prioritize {res_label} jobs"]
        if not purpose["aligned"]:
            tips.append(f"switch designation to {purpose['recommended'].split(' (')[0]}")
        if res in ("energy", "minerals", "food"):
            tips.append(f"activate {res_label.title()} Subsidies edict")
            refs.append(f"edicts:{res_label.title()} Subsidies")
        if strat_upkeep:
            s_lbl = strat_upkeep[0].replace("_", " ")
            tips.append(f"downgrade/disable 1 upgraded building draining {s_lbl} here (or build a 1-job refinery / Space Mining Station)")
        elif res == "food":
            tips.append("add a Starbase Hydroponics Bay (0 pops needed)")
            refs.append("starbases:Hydroponics Bay")
        elif res in ("minerals", "exotic_gases", "volatile_motes", "rare_crystals"):
            tips.append("build Space Mining Stations over deposits (0 pops needed) or use Market bridge")
            refs.append("market")
        nav = compose_menu_paths(refs, planet=pname, game_dir=game_dir)
        wf_pct_lbl = f"{wf['workforce_pct']}% utilized" if wf["workforce_pct"] is not None else "low utilization"
        open_lbl = f"{wf['open_jobs']:g} open jobs" if wf["open_jobs"] is not None else "open jobs"
        return {
            "level": "watch", "verdict": "rebalance", "verdict_label": VERDICT_LABELS["rebalance"],
            "title": f"Optimize workforce for {res_label} (do not overbuild)",
            "action": f"Do NOT add empty districts on {pname} — shift existing workforce and boost output per pop.",
            "reason": f"{open_lbl} ({wf_pct_lbl}) while empire has {lead['text']}.",
            "secondary": "; ".join(tips) + ".",
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"],
            "empire_need": f"Workforce-starved · Empire: {', '.join(b['text'] for b in urgent_bottlenecks[:3])}",
            "purpose": purpose, "kpis": kpis,
        }
    if amenities > 20 or (not purpose["aligned"] and pops_val >= 12) or wf["disabled_types"]:
        parts = []
        if amenities > 20:
            a_job = "Maintenance Drones" if is_gestalt else "Entertainers"
            parts.append(f"trim excess {a_job} (amenities are +{amenities:.1f})")
        if not purpose["aligned"] and pops_val >= 12:
            parts.append(f"switch designation from {purpose['current']} to {purpose['recommended'].split(' (')[0]}")
        if wf["disabled_types"]:
            parts.append(f"review disabled {wf['disabled_types'][0].replace('_', ' ')} jobs")
        nav = resolve_menu_path("planet_population", target="Adjust job priority / Designation", planet=pname, game_dir=game_dir)
        return {
            "level": "watch", "verdict": "rebalance", "verdict_label": VERDICT_LABELS["rebalance"],
            "title": "Optimize jobs or designation",
            "action": f"On {pname}, " + " and ".join(parts) + ".",
            "reason": "Improves empire output with zero new district upkeep or Empire Size.",
            "secondary": "Hold new construction until workforce reaches >= 80%." if workforce_starved else None,
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"],
            "empire_need": f"Free efficiency gain · {top_share_label}",
            "purpose": purpose, "kpis": kpis,
        }

    # 3. Stable (Keep As Is — anti-overbuilding guard when healthy & open jobs >= 3 or utilization < 80%).
    if workforce_starved and housing >= 2:
        wf_pct_lbl = f"{wf['workforce_pct']}% utilized" if wf["workforce_pct"] is not None else "low utilization"
        open_lbl = f"{wf['open_jobs']:g} open jobs" if wf["open_jobs"] is not None else "open jobs"
        return {
            "level": "stable", "verdict": "keep_as_is", "verdict_label": VERDICT_LABELS["keep_as_is"],
            "title": "Stable — wait for pops (do not overbuild)",
            "action": f"Keep {pname} as is until existing jobs fill ({open_lbl}, {wf_pct_lbl}).",
            "reason": "Building districts or buildings with large unfilled job capacity wastes Energy upkeep and Empire Size.",
            "secondary": "Optional: Resettle surplus Civilians here from a full colony, or add Pop Assembly if growth is stalled.",
            "empire_need": f"Waiting on pop growth · {top_share_label}",
            "purpose": purpose, "kpis": kpis,
        }

    # 4. Contribute to Empire (Build for Empire): Housing < 2 OR Workforce ready (>= 80% / < 3 open) + Empire Bottleneck.
    if housing < 2:
        rec = planet_recommendation(planet, empire_net, profile=profile, snapshot=snapshot, game_dir=game_dir)
        return {**rec, "verdict": "build_for_empire", "verdict_label": VERDICT_LABELS["build_for_empire"],
                "empire_need": f"Prepare housing for growth · {top_share_label}",
                "purpose": purpose, "kpis": kpis}

    desig_key = str(planet.get("designation_key") or "").lower()
    target_problem = None
    need_text = None
    for b in bottlenecks:
        res = b["resource"]
        tags = DESIG_RESOURCE_TAGS.get(res, (res,))
        if (any(tag in desig_key for tag in tags)
                or (res in STRATEGIC_RESOURCES)
                or _safe_float(produces.get(res), 0.0) >= 8):
            target_problem = res
            need_text = f"Supports: {b['text']}"
            break
    if not target_problem and ("research" in desig_key or "tech" in desig_key):
        target_problem, need_text = "research", "Supports: Empire research scaling"
    elif not target_problem and ("unity" in desig_key or "bureaucratic" in desig_key):
        target_problem, need_text = "unity", "Supports: Empire Unity & Ascension"
    elif not target_problem and bottlenecks:
        target_problem, need_text = bottlenecks[0]["resource"], f"Supports: {bottlenecks[0]['text']}"

    if target_problem:
        from .game_rules import suggest_action
        # Prefer output-multiplier building on already-specialized raw worlds if unlocked & not built.
        prefer_kind = "building" if (target_problem in ("minerals", "energy", "food") and any(t in desig_key for t in ("mining", "generator", "farm", "agri"))) else None
        suggested = suggest_action(target_problem, snapshot, planet=planet, game_dir=game_dir, prefer_kind=prefer_kind)
        if suggested and suggested["eligibility"]["status"] in ("ready", "insufficient_resources", "unverified", "blocked_tech"):
            wf_ready_lbl = f"{wf['workforce_pct']}% workforce" if wf["workforce_pct"] is not None else "workforce ready"
            need_detail = need_text.removeprefix("Supports: ").lower()
            return {
                "level": "growth", "verdict": "build_for_empire", "verdict_label": VERDICT_LABELS["build_for_empire"],
                "title": f"Expand {target_problem.replace('_', ' ')} for empire",
                "action": suggested["action"],
                "reason": f"Colony is healthy ({stability:.0f}% stability, {wf_ready_lbl}) and aligned to {need_detail}.",
                "ui_path": suggested.get("ui_path"), "hotkey": suggested.get("hotkey"),
                "eligibility": suggested.get("eligibility"),
                "tech_route_target": suggested.get("tech_route_target"),
                "empire_need": need_text, "purpose": purpose, "kpis": kpis,
            }

    # 5. Stable (Mature / Balanced).
    asc = int(_safe_float(planet.get("ascension_tier"), 0))
    asc_hint = (f"Ascension Tier {asc} — consider Planetary Ascension when Unity is in surplus."
                if best_share >= 35 else "Let the colony grow and revisit when workforce fills or an empire shortage appears.")
    return {
        "level": "stable", "verdict": "keep_as_is", "verdict_label": VERDICT_LABELS["keep_as_is"],
        "title": "Stable — no build needed",
        "action": f"Keep {pname} as is — colony is supporting the empire well.",
        "reason": "Stability, amenities, housing, and crime are currently comfortable.",
        "secondary": asc_hint,
        "empire_need": f"Balanced contributor · {top_share_label}",
        "purpose": purpose, "kpis": kpis,
    }


def _attach_planet_rule(rec: dict, problem: str | None, planet: dict,
                        snapshot: dict | None, game_dir: str,
                        *, replace_action: bool = True) -> dict:
    """Enrich a planet recommendation with Layer 1 concrete action, ui_path, and eligibility."""
    if not problem or not snapshot:
        return rec
    from .game_rules import suggest_action
    suggested = suggest_action(problem, snapshot, planet=planet, game_dir=game_dir)
    if not suggested:
        return rec
    enriched = dict(rec)
    if replace_action:
        enriched["action"] = suggested["action"]
    if suggested.get("ui_path"):
        enriched["ui_path"] = suggested["ui_path"]
    if suggested.get("hotkey"):
        enriched["hotkey"] = suggested["hotkey"]
    if suggested.get("eligibility"):
        enriched["eligibility"] = suggested["eligibility"]
    if suggested.get("tech_route_target"):
        enriched["tech_route_target"] = suggested["tech_route_target"]
    if suggested.get("alternatives"):
        enriched["alternatives"] = suggested["alternatives"]
    return enriched


def planet_recommendation(planet: dict, empire_net: dict,
                          profile: dict | None = None,
                          snapshot: dict | None = None,
                          game_dir: str = "") -> dict:
    amenities = _safe_float(planet.get("free_amenities"), 0.0)
    housing = _safe_float(planet.get("free_housing"), 0.0)
    stability = _safe_float(planet.get("stability"), 50.0)
    designation = str(planet.get("designation_key") or "col_colony")
    pname = planet.get("name") or f"Colony {planet.get('id', '?')}"
    prof = profile or ((snapshot or {}).get("player") or {}).get("profile") or {}
    is_gestalt = bool(prof.get("is_gestalt"))
    is_machine = bool(prof.get("is_machine"))
    is_hive = bool(prof.get("is_hive"))
    is_nomad = bool(prof.get("is_nomad"))
    uses_cg = prof.get("uses_consumer_goods", not is_gestalt)
    if is_nomad:
        from .ui_menus import resolve_menu_path
        ark_nav = resolve_menu_path("outliner_fleet", target="Onboard Modules", game_dir=game_dir)
        if stability < 25:
            return {"level": "urgent", "title": "Stabilize onboard Arkship",
                    "action": f"On {pname}, raise stability immediately: inspect onboard amenities, quarters, and Governor/Captain assignments.",
                    "reason": f"Stability is {stability:.0f}%, below 25%, which risks unrest.",
                    "ui_path": ark_nav["ui_path"],
                    "hotkey": ark_nav["hotkey"]}
        if amenities < 0:
            return {"level": "urgent" if amenities < -5 or stability < 40 else "watch", "title": "Add onboard amenities",
                    "action": f"On {pname}, check onboard amenity jobs or Arkship modules before expanding further.",
                    "reason": f"Onboard amenities are {signed_num(amenities)}.",
                    "ui_path": ark_nav["ui_path"],
                    "hotkey": ark_nav["hotkey"]}
        return {"level": "stable", "title": "Manage via Arkships & Waylines",
                "action": "Nomadic empires focus on Arkship modules, Waystations, and Waylines rather than settled colony districts.",
                "reason": "Stability and onboard amenities are currently comfortable."}
    if stability < 25:
        checks = ("amenities, housing, Deviancy, and Hunter-Seeker Drone or Compliance Protocol options"
                  if is_gestalt else
                  "amenities, housing, crime, faction approval, and martial/enforcer options")
        rec = {"level": "urgent", "title": "Prevent colony revolt",
               "action": f"On {pname}, raise stability immediately: inspect {checks} in game.",
               "reason": f"Stability is {stability:.0f}%, below 25%, which risks a planetary revolt if left unaddressed.",
               "ui_path": f"Outliner → Planets → {pname} → Surface / Population",
               "hotkey": f"Click {pname} in Outliner"}
        problem = "amenities" if amenities < 0 else ("deviancy" if is_gestalt else "crime")
        if snapshot:
            enriched = _attach_planet_rule(rec, problem, planet, snapshot, game_dir)
            enriched["action"] = f"{enriched['action']} — stability is {stability:.0f}% (revolt risk)."
            return enriched
        return rec
    if amenities < 0:
        if is_machine:
            target = "prioritize Maintenance Drones or build a Maintenance Depot / Nexus District"
        elif is_hive:
            target = "prioritize Maintenance Drones or build a Hive Warren"
        else:
            target = "prioritize Entertainer jobs or build Holo-Theatres"
        rec = {"level": "urgent" if amenities < -5 or stability < 40 else "watch", "title": "Add amenities",
               "action": f"On {pname}, {target}.",
               "reason": f"This colony has {abs(amenities):.1f} fewer amenities than it uses. Check building availability and cost in game.",
               "ui_path": f"Outliner → Planets → {pname} → Surface → Buildings",
               "hotkey": f"Click {pname} in Outliner"}
        return _attach_planet_rule(rec, "amenities", planet, snapshot, game_dir)
    if stability < 50:
        checks = ("drone jobs, Deviancy, amenities, and the Governor"
                  if is_gestalt else
                  "jobs, crime, faction approval, and the Governor")
        rec = {"level": "urgent" if stability < 40 else "watch", "title": "Improve stability",
               "action": f"On {pname}, check {checks} before expanding.",
               "reason": f"Stability is {stability:.0f}%, which can reduce colony output.",
               "ui_path": f"Outliner → Planets → {pname} → Surface / Population",
               "hotkey": f"Click {pname} in Outliner"}
        return _attach_planet_rule(rec, "stability", planet, snapshot, game_dir)
    if housing < 2:
        housing_unit = "Nexus District" if is_machine else ("Hive District" if is_hive else "City District")
        rec = {"level": "watch", "title": "Prepare more housing",
               "action": f"Build a {housing_unit} on {pname} before its next growth completes.",
               "reason": f"Only {housing:.1f} housing remains. Check for an open district slot in game.",
               "ui_path": f"Outliner → Planets → {pname} → Surface → Districts → {housing_unit}",
               "hotkey": f"Click {pname} in Outliner"}
        return _attach_planet_rule(rec, "housing", planet, snapshot, game_dir)
    if "generator" in designation and empire_net.get("energy", 0) < 20:
        worker = "Tech-Drone jobs" if is_gestalt else "Technician jobs"
        rec = {"level": "growth", "title": "Review energy jobs",
               "action": f"Check {worker} on {planet['name']} before building another Generator District.",
               "reason": "The designation fits energy production, but unused job capacity will not benefit from another district.",
               "ui_path": f"Outliner → Planets → {planet['name']} → Surface → Generator District",
               "hotkey": f"Click {planet['name']} in Outliner"}
        return _attach_planet_rule(rec, "energy", planet, snapshot, game_dir, replace_action=False)
    if "industrial" in designation and empire_net.get("alloys", 0) < 40:
        jobs_text = ("Fabricator jobs" if is_machine else "Foundry Drone jobs") if (is_gestalt and not uses_cg) else "Foundry and Artisan jobs"
        rec = {"level": "growth", "title": "Review industrial jobs",
               "action": f"Check {jobs_text} and mineral upkeep on {planet['name']} before building another Industrial District.",
               "reason": "Existing industrial capacity should be checked before adding more.",
               "ui_path": f"Outliner → Planets → {planet['name']} → Surface → Industrial District",
               "hotkey": f"Click {planet['name']} in Outliner"}
        return _attach_planet_rule(rec, "alloys", planet, snapshot, game_dir, replace_action=False)
    return {"level": "stable", "title": "No urgent build",
            "action": "Let the colony grow and revisit when a job, housing or amenity warning appears.",
            "reason": "Housing, amenities and stability are currently comfortable."}


def signed_num(value: float) -> str:
    return f"{value:+.1f}"


def planet_job_advice(planet: dict, empire_net: dict) -> list[dict]:
    jobs = {item["type"]: item for item in planet.get("jobs", [])}
    advice = []
    priorities = []
    if planet["free_amenities"] < 0:
        priorities.append((("entertainer", "maintenance_drone"),
                           f"Amenities are {planet['free_amenities']:+.1f}.",
                           "Filling this job may draw workers from another resource."))
    for resource, kinds in (("minerals", ("miner", "mining_drone")),
                            ("energy", ("technician", "technician_drone")),
                            ("food", ("farmer", "agri_drone")),
                            ("alloys", ("foundry", "fabricator", "alloy_drone")),
                            ("consumer_goods", ("artisan", "artisan_drone")),
                            ("trade", ("trader", "clerk", "logistics_drone"))):
        if empire_net.get(resource, 0) < 0:
            priorities.append((kinds, f"Empire {resource.replace('_', ' ')} is {empire_net[resource]:+.1f}/month.",
                               "Compare worker availability and upkeep before changing job priority."))
    for kinds, observation, tradeoff in priorities:
        for kind in kinds:
            job = jobs.get(kind)
            if not job or job["capacity"] is None:
                continue
            if job["disabled"]:
                action = f"Review the disabled {kind.replace('_', ' ')} job setting."
            elif job["capacity"] > job["filled"] and (job["limit"] is None or job["limit"] > job["filled"]):
                action = f"Consider filling the open {kind.replace('_', ' ')} job."
            else:
                continue
            allowed = min(job["capacity"], job["limit"]) if job["limit"] is not None else job["capacity"]
            upkeep = ", ".join(f"{name.replace('_', ' ')} {amount:g}"
                               for name, amount in planet.get("upkeep", {}).items() if amount > 0)
            advice.append({"observation": f"{observation} On this colony, {job['filled']:g} of {job['capacity']:g} capacity is filled and {allowed:g} jobs are allowed.",
                           "action": action,
                           "tradeoff": tradeoff + (f" Colony upkeep recorded: {upkeep}." if upkeep else " Check colony upkeep in game."),
                           "check": f"Confirm {kind.replace('_', ' ')} job priority and available workforce in game.",
                           "confidence": "Job capacity read from save; assignment must be checked in game."})
            break
    return advice[:2]


def parse_planets(game: str, player: str, empire_net: dict,
                  profile: dict | None = None,
                  snapshot: dict | None = None,
                  game_dir: str = "") -> list[dict]:
    owned = [int(value) for value in re.findall(r"\b\d+\b", block(player, "owned_planets"))]
    colonies = dict(indexed_entries(block(game, "colony", top_level=True), 1))
    job_records = dict(indexed_entries(block(game, "pop_jobs", top_level=True), 1))
    building_records = dict(indexed_entries(block(game, "buildings", top_level=True), 1))
    planet_records = dict(indexed_entries(block(block(game, "planets", top_level=True), "planet"), 2))
    # `owned_planets` contains colony IDs in Cygnus. The actual celestial-body
    # record points back to that ID through its direct `colony=` field. Looking
    # up a planet by the colony ID instead returns an unrelated star, moon or
    # asteroid that happens to share the same numeric index.
    colony_to_planet = {}
    for planet_id, record in planet_records.items():
        colony_id = direct_scalar(record, "colony", tabs=3, default=None)
        if colony_id is not None:
            colony_to_planet[int(colony_id)] = (planet_id, record)
    owned_origins = {
        scalar(block(record, "coordinate"), "origin", "")
        for _, record in colony_to_planet.values()
    }
    system_names = {}
    for record in planet_records.values():
        planet_class = scalar(record, "planet_class", "")
        if "_star" not in planet_class:
            continue
        origin = scalar(block(record, "coordinate"), "origin", "")
        if origin not in owned_origins or origin in system_names:
            continue
        star_name = re.sub(r"\s+[A-Z]$", "", parse_name(record, "Unknown system"))
        system_names[origin] = star_name
    colony_dep_ids: dict[int, list[int]] = {}
    needed_dep_ids: set[int] = set()
    for colony_id in owned:
        _, rec = colony_to_planet.get(colony_id, (colony_id, planet_records.get(colony_id, "")))
        try:
            dids = [int(v) for v in re.findall(r"\b\d+\b", block(rec, "deposits"))][:40]
        except ValueError:
            dids = []
        colony_dep_ids[colony_id] = dids
        needed_dep_ids.update(dids)

    deposit_types: dict[int, str] = {}
    if needed_dep_ids:
        try:
            dep_section = block(game, "deposit", top_level=True)
            if dep_section:
                for match in re.finditer(r"(?m)^\t(\d+)\s*=\s*\{", dep_section):
                    did = int(match.group(1))
                    if did not in needed_dep_ids:
                        continue
                    opening = dep_section.find("{", match.start(), match.end())
                    dep_raw = dep_section[opening:matching_brace(dep_section, opening)]
                    dtype = direct_scalar(dep_raw, "type", tabs=2, default=None) or scalar(dep_raw, "type", "")
                    if dtype:
                        deposit_types[did] = str(dtype).lower()
                    if len(deposit_types) >= len(needed_dep_ids):
                        break
        except ValueError:
            deposit_types = {}

    result = []
    for colony_id in owned:
        actual_planet_id, record = colony_to_planet.get(colony_id, (colony_id, planet_records.get(colony_id, "")))
        colony = colonies.get(colony_id, "")
        origin = scalar(block(record, "coordinate"), "origin", "")
        designation_key = scalar(colony, "final_designation", "col_colony")
        building_ids = [int(v) for v in re.findall(r"\b\d+\b", block(colony, "buildings_cache"))]
        building_types = [
            btype for bid in building_ids[:32]
            if bid in building_records
            for btype in (scalar(building_records[bid], "type", ""),)
            if btype.startswith("building_")
        ]
        # Extract player-owned planet modifiers and deposit category counts safely.
        raw_mods = re.findall(r'\bmodifier\s*=\s*"([a-z0-9_]+)"', record)
        try:
            mods_blk = block(record, "modifiers")
            if mods_blk:
                raw_mods.extend(re.findall(r'"([a-z0-9_]+)"', mods_blk))
        except ValueError:
            pass
        modifiers = list(dict.fromkeys(raw_mods))[:12]
        dep_counts = {"minerals": 0, "energy": 0, "food": 0, "rare": 0}
        for did in colony_dep_ids.get(colony_id, ()):
            dtype = deposit_types.get(did, "")
            if not dtype:
                continue
            if any(k in dtype for k in ("mineral", "ore", "vein", "mountain", "crater", "canyon", "prosperous_mesa")):
                dep_counts["minerals"] += 1
            elif any(k in dtype for k in ("energy", "geyser", "tempest", "hot_springs", "rushing_waterfall", "searing", "arid_highlands", "geothermal")):
                dep_counts["energy"] += 1
            elif any(k in dtype for k in ("farm", "agri", "lush", "fertile", "bountiful", "fungal", "lichen", "marvelous", "green_hills", "boggy")):
                dep_counts["food"] += 1
            elif any(k in dtype for k in ("betharian", "crystal", "motes", "fuming", "dust", "alien_pets", "zro", "dark_matter")):
                dep_counts["rare"] += 1
        planet = {
            "id": colony_id, "planet_id": actual_planet_id, "name": parse_name(record, f"Colony {colony_id}"),
            "system": system_names.get(origin, ""),
            "system_id": int(origin) if origin.isdigit() else None,
            "class": display_token(scalar(record, "planet_class", "unknown"), "pc_"),
            "class_key": scalar(record, "planet_class", ""),
            "size": round(numeric(record, "planet_size")),
            "size_known": scalar(record, "planet_size", None) is not None,
            "designation": display_token(designation_key, "col_"), "designation_key": designation_key,
            "modifiers": modifiers,
            "deposits": dep_counts,
            "stability": round(numeric(colony, "stability"), 1), "crime": round(numeric(colony, "crime"), 1),
            "pops": scaled_colony_value(numeric(colony, "num_sapient_pops")),
            "free_housing": scaled_colony_value(numeric(colony, "free_housing")),
            "free_amenities": scaled_colony_value(numeric(colony, "free_amenities")),
            "jobs": parse_job_summary(colony, job_records),
            "districts": len(re.findall(r"\b\d+\b", block(colony, "districts"))),
            "buildings": len(building_ids),
            "building_types": building_types,
            "ascension_tier": max(0, int(numeric(colony, "planetary_ascension_tier", 0))),
            "produces": resource_totals(block(colony, "produces")), "upkeep": resource_totals(block(colony, "upkeep")),
            "profits": resource_totals(block(colony, "profits")),
        }
        planet["job_advice"] = planet_job_advice(planet, empire_net)
        result.append(planet)
    eval_snap = snapshot if snapshot is not None else {"player": {"net": empire_net, "profile": profile or {}}}
    for planet in result:
        planet["recommendation"] = evaluate_colony(planet, result, eval_snap, game_dir=game_dir)
    order = {"urgent": 0, "watch": 1, "growth": 2, "stable": 3}
    result.sort(key=lambda item: (
        VERDICT_ORDER.get(item["recommendation"].get("verdict", ""), 9),
        order.get(item["recommendation"]["level"], 9),
        item["name"],
    ))
    return result


def pretty_tech(value: str) -> str:
    return display_token(value, "tech_")


def choose_tech(branch: str, alternatives: list[str], hint: dict) -> tuple[str, str]:
    if not alternatives:
        return "No alternative visible", "Open the research picker in game to see the available choices."
    profile = hint.get("profile") or {}
    version = str(hint.get("version") or "")
    uses_food = profile.get("uses_food", True)
    release = parse_release_tuple(version)
    is_46_plus = bool(release and release >= (4, 6, 0))
    society_rules = []
    if is_46_plus and not profile.get("is_gestalt"):
        society_rules.append((("galactic_administration",), True,
                              "In 4.6+, Galactic Administration is reported to unlock the 5th Council position; verify in game."))
    if uses_food:
        society_rules.append((("food", "farm", "growth", "health"), hint["net"].get("food", 0) < 10, "It supports food or population growth."))
    society_rules.append((("diplom", "federation", "naval"), True, "It can widen the empire's strategic options."))
    rules = {
        "physics": [(("power", "energy", "reactor"), hint["net"].get("energy", 0) < 20, "It supports the empire's energy margin."), (("shield", "laser", "weapon", "combat"), hint["military"] < 3000, "It can help close the fleet power gap.")],
        "society": society_rules,
        "engineering": [(("alloy", "industry", "mining"), hint["net"].get("alloys", 0) < 40, "It supports minerals, industry or alloys."), (("arkship", "waystation", "thruster"), bool(profile.get("is_nomad")), "It supports Nomad fleet mobility or Arkship progression."), (("armor", "hull", "weapon", "ship"), hint["military"] < 3000, "It can support the next fleet upgrade.")],
    }
    for keywords, enabled, reason in rules[branch]:
        if enabled:
            found = next((tech for tech in alternatives if any(word in tech.lower() for word in keywords)), None)
            if found:
                return pretty_tech(found), reason
    return pretty_tech(alternatives[0]), "It is the first visible option; compare its in-game effect with your current goal."


def parse_technology(player: str, hint: dict, game_dir: str = "") -> dict:
    status = block(player, "tech_status")
    researched, researched_status = researched_technologies(status)
    alternatives_root = block(status, "alternatives")
    branches = {}
    for branch in ("physics", "society", "engineering"):
        queue, available_block = block(status, f"{branch}_queue"), block(alternatives_root, branch)
        current_id = scalar(queue, "technology", "")
        alternatives = [value for value in re.findall(r'"([^"]+)"', available_block) if value != current_id]
        recommendation, reason = choose_tech(branch, alternatives, hint)
        raw_progress = scalar(queue, "progress")
        try:
            progress_value = float(raw_progress)
            progress_known = math.isfinite(progress_value) and progress_value >= 0
        except (TypeError, ValueError):
            progress_value, progress_known = 0.0, False
        branches[branch] = {"current": pretty_tech(current_id) if current_id else "Choose research", "current_id": current_id, "progress": round(progress_value, 1) if progress_known else 0.0, "progress_known": progress_known, "started": scalar(queue, "date", ""), "alternatives": [pretty_tech(value) for value in alternatives[:6]], "alternative_ids": alternatives, "recommendation": recommendation, "reason": reason}
    if game_dir and researched_status == "complete":
        from .technology import focus_path
        completed = set(researched)
        for name, branch in branches.items():
            options = [key for key in re.findall(r'"([^"]+)"', block(alternatives_root, name))
                       if key != branch["current_id"]]
            branch["focus_path"] = focus_path(game_dir, name, completed,
                                                branch["current_id"], options, hint["net"],
                                                profile=hint.get("profile"),
                                                save_version=hint.get("version", ""))
    return {"researched_count": len(researched), "researched": researched,
            "researched_status": researched_status, "branches": branches}


def repeated_blocks(text: str, key: str):
    for match in re.finditer(r"(?<![A-Za-z_])" + re.escape(key) + r"\s*=\s*\{", text):
        opening = text.find("{", match.start(), match.end())
        yield text[opening:matching_brace(text, opening)]


def ship_design_check(role: str, slots: list[dict], auto_generated: bool) -> dict:
    weapons = [item for item in slots if any(part in item["slot"] for part in ("GUN", "TORPEDO", "MISSILE", "HANGAR"))]
    torpedoes = [item for item in weapons if "TORPEDO" in item["component"]]
    if "explosive" in role.lower() and not torpedoes:
        suggestion = "Review the torpedo-capable slot for this explosive role."
        why = "The saved role is explosive, but no torpedo component was found in its slots."
    elif not weapons:
        suggestion = "Check this design's weapon sections in Ship Designer."
        why = "No weapon slot could be verified from the save."
    else:
        suggestion = "Review this loadout in Ship Designer before changing weapons."
        why = f"The save shows {len(weapons)} weapon slot(s), including {len(torpedoes)} torpedo slot(s)."
    return {"suggestion": suggestion, "why": why,
            "tradeoff": "A weapon change can alter range, damage profile, power use, and cost.",
            "check": "Confirm unlocked alternatives, final stats, cost and upkeep in the in-game Ship Designer.",
            "confidence": "Slot-level save check; build eligibility and enemy counters are unverified.",
            "auto_generated": auto_generated}


def component_prerequisite_evidence(designs: list[dict], technology: dict,
                                    game_dir: str, version_match: str) -> None:
    """Compare owned components with matching installed base-game tech requirements.

    This never establishes full build eligibility: events, empire type, DLC, mods,
    and slot rules can add conditions outside a component's listed prerequisites.
    """
    wanted = {slot.get("component", "") for design in designs
              for slot in design.get("slots", [])}
    wanted = {key for key in wanted if re.fullmatch(r"[A-Za-z0-9_]{1,100}", key)}
    definitions = {}
    available = (bool(game_dir) and version_match == "match"
                 and technology.get("researched_status") == "complete")
    if available and wanted:
        try:
            root = Path(game_dir).resolve()
            directory = (root / "common" / "component_templates").resolve()
            if not directory.is_relative_to(root) or not directory.is_dir():
                raise ValueError("Component directory unavailable")
            files = sorted(directory.glob("*.txt"))
            if len(files) > 128:
                raise ValueError("Too many component definition files")
            total = 0
            for path in files:
                if not path.resolve().is_relative_to(directory):
                    raise ValueError("Component definition outside game directory")
                size = path.stat().st_size
                total += size
                if size > 1_000_000 or total > 8_000_000:
                    raise ValueError("Component definitions too large")
                source = path.read_text(encoding="utf-8-sig")
                for match in re.finditer(
                        r"(?m)^(?:weapon|utility|strike_craft)_component_template\s*=\s*\{", source):
                    opening = source.find("{", match.start(), match.end())
                    entry = source[opening:matching_brace(source, opening)]
                    key = scalar(entry, "key", "")
                    if key not in wanted:
                        continue
                    requirements = block(entry, "prerequisites")
                    tech_ids = re.findall(r'"(tech_[A-Za-z0-9_]+)"', requirements)
                    definitions[key] = tech_ids if requirements and tech_ids else None
        except (OSError, ValueError, UnicodeError):
            available = False
            definitions = {}
    researched = technology.get("researched", {}) if available else {}
    for design in designs:
        evidence = []
        for component in dict.fromkeys(slot.get("component", "")
                                       for slot in design.get("slots", [])):
            requirements = definitions.get(component)
            if requirements:
                missing = [tech for tech in requirements if tech not in researched]
                status = "tech_not_recorded" if missing else "listed_tech_researched"
            else:
                missing, status = [], "unverified"
            evidence.append({"component": component, "status": status,
                             "required_tech": requirements or [], "unresearched_tech": missing})
        design["component_evidence"] = evidence
        design["component_access_status"] = "unverified"


def parse_ship_builds(game: str, player: str, empire_net: dict, military: float) -> dict:
    owned_ids = [int(value) for value in re.findall(r"\b\d+\b", block(block(player, "ship_design_collection"), "ship_design"))]
    all_designs = dict(indexed_entries(block(game, "ship_design", top_level=True), 1))
    combat_sizes = {
        "corvette": 1, "frigate": 1, "destroyer": 2, "cruiser": 3,
        "battleship": 4, "titan": 5, "juggernaut": 6, "colossus": 6,
        "mauler": 1, "weaver": 2, "harbinger": 3, "stinger": 4,
        "arkship": 5, "military_arkship": 6,
    }
    designs = []
    for design_id in owned_ids:
        raw = all_designs.get(design_id, "")
        size_key = str(scalar(raw, "ship_size", "")).lower()
        if size_key not in combat_sizes:
            continue
        components = []
        slots = []
        for component in repeated_blocks(raw, "component"):
            template = scalar(component, "template", "")
            slot = scalar(component, "slot", "")
            if template:
                slots.append({"slot": slot, "component": template})
            if template and template not in components:
                components.append(template)
        role = scalar(raw, "ship_role", scalar(raw, "role", "general"))
        designs.append({"id": design_id, "name": parse_name(raw, f"{display_token(size_key)} design"), "size": display_token(size_key), "size_key": size_key, "role": display_token(role, "ship_role_", "role_"), "components": [display_token(value, "SMALL_", "MEDIUM_", "LARGE_", "EXTRA_LARGE_") for value in components[:10]]})
        designs[-1]["slots"] = slots
        designs[-1]["required_components"] = re.findall(r'required_component="([^"]+)"', raw)
        designs[-1]["component_access_status"] = "unverified"
        designs[-1]["design_check"] = ship_design_check(role, slots, scalar(raw, "auto_gen_design", "no") == "yes")
    designs.sort(key=lambda item: (-combat_sizes[item["size_key"]], item["name"]))
    candidate = next((item for item in designs if any(word in item["role"].lower() for word in ("gun", "artillery", "brawler", "screen"))), None) or (designs[0] if designs else None)
    if empire_net.get("alloys", 0) <= 0:
        recommendation = {"title": "Stabilize alloys before ordering ships", "design_id": candidate["id"] if candidate else None, "quantity": "Pause major orders", "reason": "Monthly alloy income is not positive, so a ship order may delay recovery.", "caveat": "Verify naval capacity, upkeep and the ship's in-game cost before committing."}
    elif candidate:
        recommendation = {"title": f"Review {candidate['name']} for reinforcement", "design_id": candidate["id"], "quantity": "Check one order in game first", "reason": "This is an owned saved combat design and monthly alloy income is positive. The save does not establish build eligibility or affordability." + (" Fleet power is still modest." if military < 3000 else ""), "caveat": "Verify unlocked components, naval capacity, upkeep, counters and the ship's in-game cost before committing."}
    else:
        recommendation = {"title": "Create or upgrade a combat design", "design_id": None, "quantity": "Review Ship Designer", "reason": "No owned combat design could be read from this save.", "caveat": "The guide will use the new design after the next autosave."}
    return {"designs": designs, "recommendation": recommendation}


def parse_player_fleets(game: str, player: str, designs: list[dict],
                        galaxy_index: dict | None = None) -> dict:
    """Read owned military fleets and infer class usage from saved fleet plans.

    The save records naval capacity used but not its maximum. A plan's fleet_size
    is a planned composition, not the fleet command limit.
    """
    owned = block(block(player, "fleets_manager"), "owned_fleets")
    owned_ids = {int(value) for value in re.findall(r"\bfleet\s*=\s*(\d+)", owned)}
    if not owned_ids:
        return {"fleets": [], "class_usage": {}, "usage_status": "unavailable"}

    fleet_blocks = {key: raw for key, raw in indexed_entries(block(game, "fleet", top_level=True))
                    if key in owned_ids and scalar(raw, "ship_class") == "shipclass_military"}
    if not fleet_blocks:
        return {"fleets": [], "class_usage": {}, "usage_status": "unavailable"}
    ship_ids = {int(value) for raw in fleet_blocks.values()
                for value in re.findall(r"\b\d+\b", block(raw, "ships"))}
    ships = {key: raw for key, raw in indexed_entries(block(game, "ships", top_level=True))
             if key in ship_ids}
    template_ids = {int(value) for raw in fleet_blocks.values()
                    if (value := scalar(raw, "fleet_template", "")).isdigit()}
    templates = {key: raw for key, raw in indexed_entries(block(game, "fleet_template", top_level=True))
                 if key in template_ids}
    design_classes = {key: str(scalar(raw, "ship_size", "")).lower()
                      for key, raw in indexed_entries(block(game, "ship_design", top_level=True))}

    plans = {}
    for template_id, raw in templates.items():
        planned = scalar(raw, "fleet_size", "")
        counts = {}
        for design_id, quantity in re.findall(
                r"\{\s*ship_design_implementation\s*=\s*\{([^{}]*)\}"
                r"\s*(?:count\s*=\s*(\d+))?\s*\}", raw):
            design_match = re.search(r"\bdesign\s*=\s*(\d+)", design_id)
            size = design_classes.get(int(design_match.group(1))) if design_match else None
            if size:
                counts[size] = counts.get(size, 0) + int(quantity or 1)
        plans[template_id] = {"size": int(planned) if planned.isdigit() else None,
                              "classes": counts}

    # A single-class plan gives a direct saved ratio. Mixed plans can then
    # determine one remaining class. Conflicting or fractional evidence is omitted.
    weights = {}
    conflicts = set()
    for plan in plans.values():
        if plan["size"] is None or len(plan["classes"]) != 1:
            continue
        size, quantity = next(iter(plan["classes"].items()))
        if quantity <= 0 or plan["size"] % quantity:
            continue
        candidate = plan["size"] // quantity
        if candidate <= 0 or (size in weights and weights[size] != candidate):
            conflicts.add(size)
        else:
            weights[size] = candidate
    for size in conflicts:
        weights.pop(size, None)
    for _ in range(4):
        changed = False
        for plan in plans.values():
            if plan["size"] is None:
                continue
            unknown = [(size, count) for size, count in plan["classes"].items()
                       if size not in weights and size not in conflicts]
            if len(unknown) != 1 or any(size in conflicts for size in plan["classes"]):
                continue
            size, quantity = unknown[0]
            remainder = plan["size"] - sum(count * weights[known]
                                             for known, count in plan["classes"].items()
                                             if known in weights)
            if quantity > 0 and remainder > 0 and remainder % quantity == 0:
                weights[size] = remainder // quantity
                changed = True
        if not changed:
            break

    if galaxy_index is not None:
        systems = galaxy_index.get("system_names") or {}
    else:
        try:
            systems = {key: parse_name(raw, "Unknown system")
                       for key, raw in indexed_entries(block(game, "galactic_object", top_level=True))}
        except ValueError:
            systems = {}
    fleets = []
    class_usage = {}
    for fleet_id, raw in fleet_blocks.items():
        name_data = block(raw, "name")
        sequence = re.search(r'key="num"\s+value\s*=\s*\{\s*key="(\d+)"', name_data)
        if scalar(name_data, "key") == "%SEQ%" and sequence:
            n = int(sequence.group(1))
            suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
            name = f"{n}{suffix} Fleet"
        else:
            name = parse_name(raw, f"Fleet {fleet_id}")
        by_class = {}
        design_counts = {}
        ship_ids = re.findall(r"\b\d+\b", block(raw, "ships"))
        for ship_id in ship_ids:
            ship = ships.get(int(ship_id), "")
            design_id = scalar(block(ship, "ship_design_implementation"), "design", "")
            size = design_classes.get(int(design_id)) if design_id.isdigit() else None
            if size:
                by_class[size] = by_class.get(size, 0) + 1
                design_counts[design_id] = design_counts.get(design_id, 0) + 1
        classes_complete = len(ship_ids) == sum(by_class.values())
        actual = sum(count * weights[size] for size, count in by_class.items()) if (
            classes_complete and by_class and all(size in weights for size in by_class)) else None
        if actual is not None:
            for size, count in by_class.items():
                class_usage[size] = class_usage.get(size, 0) + count * weights[size]
        template_id = scalar(raw, "fleet_template", "")
        plan = plans.get(int(template_id), {}) if template_id.isdigit() else {}
        coordinate = block(block(raw, "combat"), "coordinate")
        origin = scalar(coordinate, "origin", "")
        location = systems.get(int(origin)) if origin.isdigit() else None
        fleets.append({"id": fleet_id, "name": name[:MAX_LABEL_LENGTH],
                       "power": round(numeric(raw, "military_power")),
                       "ship_count": len(ship_ids), "classes": by_class,
                       "classes_complete": classes_complete,
                       "design_counts": design_counts, "size": actual,
                       "planned_size": plan.get("size"),
                       "location": location if location != "Unknown system" else None})
    fleets.sort(key=lambda item: (int(re.match(r"\d+", item["name"]).group())
                                  if re.match(r"\d+", item["name"]) else 10**9, item["id"]))
    used = scalar(player, "used_naval_capacity", "")
    known_total = sum(item["size"] for item in fleets if item["size"] is not None)
    usage_status = ("matches_saved_total" if used.isdigit() and
                    all(item["size"] is not None for item in fleets) and
                    known_total == int(used) else "inferred_from_plans")
    for design in designs:
        design["naval_usage"] = weights.get(design["size_key"])
    return {"fleets": fleets, "class_usage": class_usage, "usage_status": usage_status}


_STARBASE_LEVEL_LABELS: dict[str, tuple[int, str]] = {
    "starbase_level_outpost": (0, "Outpost"),
    "starbase_level_starport": (1, "Starport"),
    "starbase_level_starhold": (2, "Starhold"),
    "starbase_level_starfortress": (3, "Star Fortress"),
    "starbase_level_citadel": (4, "Citadel"),
}

_AGGRESSIVE_PERSONALITIES = frozenset({
    "fanatic_purifiers", "devouring_swarm", "exterminators", "metalhead",
    "hegemonic_imperialists", "democratic_crusaders", "slaving_despots", "honorbound_warriors",
})


def _extract_token_list(section: str) -> list[str]:
    """Extract quoted or unquoted module/building tokens from a Clausewitz block."""
    if not section:
        return []
    inner = section.strip()
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    return [
        tok for tok in re.findall(r'(?:=\s*|\b)"?([a-z][a-z0-9_]{2,})"?(?!\s*=)', inner.lower())
        if tok not in ("yes", "no", "none")
    ]


def _parse_galaxy_starbase_index(game: str, player_id: int, contact_ids: set[int]) -> dict:
    """Parse starbase_mgr and galactic_object once into a spoiler-safe shared index."""
    sb_by_id: dict[int, dict] = {}
    player_sb_ids: set[int] = set()
    has_starbases = False
    try:
        sb_mgr = block(game, "starbase_mgr", top_level=True)
        sb_section = block(sb_mgr, "starbases") if sb_mgr else ""
        if sb_section:
            has_starbases = True
            entries = list(indexed_entries(sb_section, 2))
            if not entries:
                entries = list(indexed_entries(sb_section, 1))
            for sbid, raw in entries:
                owner_str = direct_scalar(raw, "owner", tabs=3, default=None)
                if owner_str is None:
                    owner_str = direct_scalar(raw, "owner", tabs=2, default=None)
                if owner_str is None:
                    owner_str = _top_level_scalar(raw, "owner")
                if owner_str is None or not str(owner_str).isdigit():
                    continue
                owner_id = int(owner_str)
                if owner_id != player_id and owner_id not in contact_ids:
                    continue
                level_raw = str(
                    direct_scalar(raw, "level", tabs=3, default=None)
                    or direct_scalar(raw, "level", tabs=2, default=None)
                    or _top_level_scalar(raw, "level")
                    or "starbase_level_outpost"
                ).lower()
                is_main = level_raw.startswith("starbase_level_")
                tier, level_label = _STARBASE_LEVEL_LABELS.get(
                    level_raw, (0, display_token(level_raw, "starbase_level_"))
                )
                if owner_id == player_id:
                    modules = _extract_token_list(block(raw, "modules"))
                    buildings = _extract_token_list(block(raw, "buildings"))
                else:
                    modules, buildings = [], []
                sb_by_id[sbid] = {
                    "id": sbid, "owner": owner_id, "tier": tier, "level": level_label,
                    "is_main": is_main, "modules": modules[:12], "buildings": buildings[:8],
                }
                if owner_id == player_id:
                    player_sb_ids.add(sbid)
    except ValueError:
        pass

    system_names: dict[int, str] = {}
    sys_owner: dict[int, int] = {}
    player_systems: dict[int, dict] = {}
    owned_sys_names: dict[int, str] = {}
    owned_planet_to_sys: dict[int, int] = {}
    try:
        go_block = block(game, "galactic_object", top_level=True)
        if go_block:
            for sys_id, raw in indexed_entries(go_block, 1):
                sys_name = parse_name(raw, f"System {sys_id}")
                system_names[sys_id] = sys_name
                if not sb_by_id:
                    continue
                cand_ids: list[int] = []
                sbs_blk = block(raw, "starbases")
                if sbs_blk:
                    cand_ids.extend(int(v) for v in re.findall(r"\b\d+\b", sbs_blk))
                if not cand_ids:
                    sb_str = direct_scalar(raw, "starbase", tabs=2, default=None)
                    if sb_str is None:
                        sb_str = _top_level_scalar(raw, "starbase")
                    if sb_str is not None and str(sb_str).isdigit():
                        cand_ids.append(int(sb_str))
                matched = [sb_by_id[cid] for cid in cand_ids if cid in sb_by_id]
                if not matched:
                    continue
                matched.sort(key=lambda sb: (
                    0 if sb.get("is_main") else 1,
                    0 if sb.get("owner") == player_id else 1,
                    -sb.get("tier", 0),
                ))
                sb_info = matched[0]
                sys_owner[sys_id] = sb_info["owner"]
                if sb_info["owner"] == player_id:
                    lanes = [int(n) for n in re.findall(r"\bto\s*=\s*(\d+)", block(raw, "hyperlane"))]
                    player_systems[sys_id] = {
                        "id": sys_id,
                        "name": sys_name,
                        "starbase": sb_info,
                        "neighbors": list(dict.fromkeys(lanes)),
                    }
                    owned_sys_names[sys_id] = sys_name
                    for pid_str in re.findall(r"\bplanet\s*=\s*(\d+)", raw):
                        owned_planet_to_sys[int(pid_str)] = sys_id
    except ValueError:
        pass

    return {
        "has_starbases": has_starbases,
        "player_sb_ids": player_sb_ids,
        "system_names": system_names,
        "sys_owner": sys_owner,
        "player_systems": player_systems,
        "owned_sys_names": owned_sys_names,
        "owned_planet_to_sys": owned_planet_to_sys,
    }


def parse_border_defenses(game: str, player_id: int, contacts: list[dict],
                          planets: list[dict], player_stats: dict,
                          galaxy_index: dict | None = None) -> dict:
    """Detect spoiler-safe frontline border chokepoints touching active wars or hostile contacted empires.

    Reads ONLY player-owned starbases and hyperlanes directly leaving player-owned systems,
    matching neighbor system owners strictly against already-contacted empires.
    """
    contact_by_id = {int(c["id"]): c for c in contacts if isinstance(c, dict) and isinstance(c.get("id"), int)}
    war_enemy_ids = {
        cid for cid, c in contact_by_id.items()
        if any(isinstance(w, dict) and w.get("against_player") for w in (c.get("wars") or []))
    }
    hostile_ids = {
        cid for cid, c in contact_by_id.items()
        if cid not in war_enemy_ids and (
            (isinstance(c.get("opinion"), (int, float)) and not isinstance(c.get("opinion"), bool) and c["opinion"] < -50)
            or bool((c.get("relation") or {}).get("hostile"))
            or (isinstance(c.get("intel"), (int, float)) and not isinstance(c.get("intel"), bool) and c["intel"] >= 10
                and str(c.get("personality") or "").lower() in _AGGRESSIVE_PERSONALITIES)
        )
    }

    idx = galaxy_index if galaxy_index is not None else _parse_galaxy_starbase_index(game, player_id, set(contact_by_id))
    if not idx.get("has_starbases"):
        return {"status": "unavailable", "at_war": bool(war_enemy_ids), "chokepoints": [], "owned_systems": 0, "summary": "No starbase border data recorded in this save."}

    player_systems = idx.get("player_systems") or {}
    sys_owner = idx.get("sys_owner") or {}
    if not idx.get("player_sb_ids") or not player_systems:
        return {"status": "unavailable", "at_war": bool(war_enemy_ids), "chokepoints": [], "owned_systems": 0, "summary": "No owned starbase systems found in this save."}

    planet_by_sys: dict[int, list[dict]] = {}
    for p in planets:
        sid = p.get("system_id")
        if isinstance(sid, int):
            planet_by_sys.setdefault(sid, []).append(p)

    sb_used = int(_safe_float(player_stats.get("starbase_used"), 0))
    sb_cap = int(_safe_float(player_stats.get("starbase_capacity"), 0))
    has_sb_headroom = sb_cap <= 0 or sb_used < sb_cap

    chokepoints: list[dict] = []
    for sys_id, sdata in player_systems.items():
        enemy_contacts: list[dict] = []
        threat_kind = None
        for nb_id in sdata["neighbors"]:
            nb_owner = sys_owner.get(nb_id)
            if nb_owner in war_enemy_ids:
                threat_kind = "war_front"
                c = contact_by_id.get(nb_owner)
                cname = (c.get("name") if isinstance(c, dict) else None) or f"Empire {nb_owner}"
                if cname not in [e["name"] for e in enemy_contacts]:
                    enemy_contacts.append({"name": cname, "status": "at_war"})
            elif nb_owner in hostile_ids:
                if threat_kind != "war_front":
                    threat_kind = "hostile_border"
                c = contact_by_id.get(nb_owner)
                cname = (c.get("name") if isinstance(c, dict) else None) or f"Empire {nb_owner}"
                if cname not in [e["name"] for e in enemy_contacts]:
                    enemy_contacts.append({"name": cname, "status": "hostile"})
        if not threat_kind:
            continue
        sb = sdata["starbase"]
        local_planets = planet_by_sys.get(sys_id, [])
        fortress_colony = local_planets[0]["name"] if local_planets else None
        defense_mods = [m for m in sb["modules"] if any(k in m for k in ("gun", "missile", "hangar"))]
        actions: list[str] = []
        if sb["tier"] < 2:
            if has_sb_headroom or sb["tier"] >= 1:
                actions.append(f"Upgrade {sb['level']} → Starhold/Star Fortress Bastion (Hangar Bays + Missile Batteries).")
            else:
                actions.append(f"At Starbase Cap ({sb_used}/{sb_cap}) — downgrade an interior non-essential Starbase before upgrading this border Outpost.")
        elif len(defense_mods) < 2:
            actions.append("Fit Hangar Bays + Missile Batteries, Target Uplink Computer (+50% range), and Communications Jammer (-20% enemy speed).")
        else:
            actions.append("Maintain Defense Platforms (Hangar/Missile/Ion Cannon) up to cap without starving mobile fleet Alloys.")
        if fortress_colony:
            actions.append(f"Fortress World ({fortress_colony}): add Strongholds/Fortresses (FTL Inhibitor + Defense Armies + Naval Cap) and Planetary Shield Generator.")
        actions.append("Stage your mobile combat fleet at a Crew Quarters starbase 1–2 jumps behind this chokepoint to cut upkeep and reinforce on contact.")
        chokepoints.append({
            "system_id": sys_id,
            "system": sdata["name"],
            "threat": threat_kind,
            "enemies": enemy_contacts[:3],
            "starbase_level": sb["level"],
            "starbase_tier": sb["tier"],
            "defense_modules": len(defense_mods),
            "fortress_colony": fortress_colony,
            "actions": actions[:3],
        })

    chokepoints.sort(key=lambda item: (0 if item["threat"] == "war_front" else 1, item["starbase_tier"], item["system"]))
    summary = (
        f"{len(chokepoints)} frontline border chokepoint(s) identified across {len(player_systems)} owned systems."
        if chokepoints else
        f"No active war or hostile-neighbor border chokepoints detected across {len(player_systems)} owned systems."
    )
    return {
        "status": "ready",
        "at_war": bool(war_enemy_ids),
        "owned_systems": len(player_systems),
        "starbase_used": sb_used,
        "starbase_capacity": sb_cap,
        "chokepoints": chokepoints[:6],
        "summary": summary,
    }


def parse_player_discoveries(game: str, player: str, player_id: int, planets: list[dict],
                             galaxy_index: dict | None = None) -> dict:
    """Read player-owned Relics and active Archaeological Sites inside player-owned space (spoiler-safe)."""
    try:
        relics_block = block(player, "relics")
    except ValueError:
        relics_block = ""
    owned_relics = list(dict.fromkeys(re.findall(r'"(r_[a-z0-9_]+)"', relics_block)))[:32]

    # Match archaeological sites strictly on player-owned planets or inside player-owned systems.
    owned_planet_ids = {p.get("planet_id") for p in planets if isinstance(p.get("planet_id"), int)}
    planet_names = {p.get("planet_id"): p.get("name") for p in planets if isinstance(p.get("planet_id"), int)}

    idx = galaxy_index if galaxy_index is not None else _parse_galaxy_starbase_index(game, player_id, set())
    owned_sys_ids: dict[int, str] = idx.get("owned_sys_names") or {}
    owned_planet_to_sys: dict[int, int] = idx.get("owned_planet_to_sys") or {}

    sites_out: list[dict] = []
    try:
        arch_root = block(game, "archaeological_sites", top_level=True)
        sites_block = block(arch_root, "sites") if arch_root else ""
        site_entries = list(indexed_entries(sites_block, 2)) if sites_block else []
        if not site_entries and sites_block:
            site_entries = list(indexed_entries(sites_block, 1))
        if not site_entries and arch_root:
            site_entries = list(indexed_entries(arch_root, 1))
        for sid, raw in site_entries:
            stype = str(
                direct_scalar(raw, "type", tabs=3, default=None)
                or direct_scalar(raw, "type", tabs=2, default=None)
                or _top_level_scalar(raw, "type")
                or ""
            ).strip()
            if not stype:
                continue
            loc_owner = _top_level_scalar(raw, "owner")
            if loc_owner is not None and str(loc_owner) not in (str(player_id), "4294967295", ""):
                continue
            planet_ref = _top_level_scalar(raw, "planet")
            sys_ref = _top_level_scalar(raw, "galactic_object") or _top_level_scalar(raw, "system")
            pid_int = int(planet_ref) if (planet_ref is not None and str(planet_ref).isdigit()) else None
            sid_int = int(sys_ref) if (sys_ref is not None and str(sys_ref).isdigit()) else None
            in_player_space = (
                (loc_owner is not None and str(loc_owner) == str(player_id))
                or (pid_int is not None and (pid_int in owned_planet_ids or pid_int in owned_planet_to_sys))
                or (sid_int is not None and sid_int in owned_sys_ids)
            )
            if not in_player_space:
                continue
            raw_stage = _top_level_scalar(raw, "current_stage")
            if raw_stage is None:
                raw_stage = _top_level_scalar(raw, "stage")
            stage = int(_safe_float(raw_stage, 0))
            completed = str(_top_level_scalar(raw, "completed") or "no").lower() == "yes"
            if pid_int is not None and pid_int in planet_names:
                location = planet_names[pid_int]
            elif pid_int is not None and pid_int in owned_planet_to_sys:
                location = owned_sys_ids.get(owned_planet_to_sys[pid_int], "Owned space")
            elif sid_int is not None and sid_int in owned_sys_ids:
                location = owned_sys_ids[sid_int]
            else:
                location = "Owned space"
            sites_out.append({
                "id": sid,
                "type": stype,
                "name": display_token(stype, "site_"),
                "stage": stage,
                "completed": completed,
                "location": location,
            })
    except ValueError:
        pass

    return {
        "owned_relics": owned_relics,
        "active_sites": [s for s in sites_out if not s["completed"]][:10],
        "completed_sites": len([s for s in sites_out if s["completed"]]),
    }


def bounded_zip_text(archive: zipfile.ZipFile, name: str, limit: int) -> str:
    if archive.getinfo(name).file_size > limit:
        raise ValueError(f"The save {name} is too large to read safely")
    with archive.open(name) as entry:
        data = entry.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"The save {name} is too large to read safely")
    return data.decode("utf-8-sig", "replace")


def _parse_save_texts(meta: str, game: str, *, path: Path | None, filename: str,
                      modified: float, fingerprint: str, campaign_seed: str,
                      include_details: bool = True, game_dir: str = "") -> dict:
    version, date, campaign_name = scalar(meta, "version", "Unknown"), scalar(meta, "date", "Unknown"), scalar(meta, "name", "Your empire")
    version = version if len(version) <= MAX_LABEL_LENGTH else "Unknown"
    date = date if len(date) <= 32 else "Unknown"
    campaign_name = campaign_name if len(campaign_name) <= MAX_LABEL_LENGTH else "Your empire"
    required_dlcs, save_mods = save_list(meta, "required_dlcs"), save_list(meta, "mods")
    dlc_summary = active_dlcs(required_dlcs, version)
    player_block = block(game, "player", top_level=True)
    player_ref = scalar(player_block, "country") if player_block else None
    if player_ref is None or not player_ref.isdigit():
        raise ValueError("The player country reference was not found")
    player_id = int(player_ref)
    countries = block(game, "country", top_level=True)
    if not countries:
        raise ValueError("The country section was not found")
    entries = {}
    for country_id, country in country_entries(countries):
        kind = direct_scalar(country, "type", default="")
        if kind in ("default", "fallen_empire", "awakened_fallen_empire") or country_id == player_id:
            entries[country_id] = country
    if player_id not in entries:
        raise ValueError("The player empire was not found")
    player = entries[player_id]
    empire_name = player_empire_name(campaign_name, player)
    empire_name = empire_name if len(empire_name) <= MAX_LABEL_LENGTH else "Your empire"
    campaign_id = hashlib.sha256(
        f"{campaign_seed}:{player_id}".encode("utf-8")
    ).hexdigest()[:16]
    stock = resource_totals(block(player, "resource_stockpile"))
    if not stock:
        stock = resource_totals(block(block(player, "standard_economy_module"), "resources"))
    budget = block(player, "budget")
    income, expenses = resource_totals(block(budget, "income")), resource_totals(block(budget, "expenses"))
    net = {key: round(income.get(key, 0) - abs(expenses.get(key, 0)), 1) for key in RESOURCES}
    for key in STRATEGIC_RESOURCES:
        if key in income or key in expenses or key in stock:
            net[key] = round(income.get(key, 0) - abs(expenses.get(key, 0)), 1)
    contacts_block = block(player, "contacts")
    known_ids = {int(value) for value in re.findall(r"\b\d+\b", contacts_block)}
    opinions = {}
    relations = {}
    for relation in repeated_blocks(block(player, "diplomacy"), "relation"):
        opinions[int(scalar(relation, "country", "-1"))] = round(numeric(relation, "value"))
    # Older and synthetic saves expose contacts through relations_manager.
    for relation in repeated_blocks(block(player, "relations_manager"), "relation"):
        target = int(scalar(relation, "country", "-1"))
        if scalar(relation, "contact", "no") == "yes":
            known_ids.add(target)
        opinions[target] = round(numeric(relation, "relation_current"))
        relations[target] = {
            "hostile": scalar(relation, "hostile", "no") == "yes",
            "embassy": scalar(relation, "embassy", "no") == "yes",
        }
    known_intel = parse_known_intel(player)
    network_ids = {int(value) for value in re.findall(r"\b\d+\b", block(player, "spy_networks"))}
    networks = dict(indexed_entries(block(game, "spy_networks", top_level=True), 1))
    network_targets = {int(scalar(networks[network_id], "target", "-1"))
                       for network_id in network_ids if network_id in networks}
    wars_by_country: dict[int, list[dict]] = {}
    for war_id, war in indexed_entries(block(game, "war", top_level=True), 1):
        attackers = {int(value) for value in re.findall(r"\bcountry=(\d+)", block(war, "attackers"))}
        defenders = {int(value) for value in re.findall(r"\bcountry=(\d+)", block(war, "defenders"))}
        for side, members, opposition in (("attacker", attackers, defenders),
                                           ("defender", defenders, attackers)):
            raw = direct_scalar(war, f"{side}_war_exhaustion", default=None)
            exhaustion = round(float(raw) * 100, 1) if raw is not None else None
            for member in members:
                wars_by_country.setdefault(member, []).append({
                    "id": war_id, "side": side, "exhaustion": exhaustion,
                    "against_player": player_id in opposition,
                })
    contacts = []
    for country_id in known_ids:
        other = entries.get(country_id)
        if not other or country_id == player_id:
            continue
        other_budget = block(other, "budget")
        other_income = resource_totals(block(other_budget, "income"))
        other_expenses = resource_totals(block(other_budget, "expenses"))
        contacts.append({"id": country_id, "name": display_name(block(other, "name"), country_id),
                         "kind": direct_scalar(other, "type", default="default"),
                         "personality": direct_scalar(other, "personality", default=None),
                         "military": round(float(direct_scalar(other, "military_power", default=0) or 0)),
                         "economy": round(float(direct_scalar(other, "economy_power", default=0) or 0)),
                         "technology": round(float(direct_scalar(other, "tech_power", default=0) or 0)),
                         "opinion": opinions.get(country_id), "intel": known_intel.get(country_id),
                         "spy_network": country_id in network_targets,
                         "wars": wars_by_country.get(country_id, []),
                         "relation": relations.get(country_id, {}),
                         "hidden": {
                             "stock": resource_totals(block(other, "resource_stockpile")),
                             "net": {key: round(other_income.get(key, 0)
                                               - abs(other_expenses.get(key, 0)), 1)
                                     for key in RESOURCES},
                         }})
    contacts.sort(key=lambda item: item["military"], reverse=True)
    military = round(float(direct_scalar(player, "military_power", default=0) or 0))
    owned_planets = [int(value) for value in re.findall(r"\b\d+\b", block(player, "owned_planets"))]
    policies = parse_policies(player)
    ship_builds = (parse_ship_builds(game, player, net, military)
                   if include_details else {"designs": [], "recommendation": {}})
    founder_info = _founder_species_info(game, player)
    profile = parse_empire_profile(
        player, policies, ship_builds.get("designs"),
        species_class=founder_info["species_class"],
        species_traits=founder_info["traits"],
        climate_pref=founder_info["climate_pref"],
        ideal_class=founder_info["ideal_class"],
    )
    installed = (installed_context(game_dir, path, version, save_mods)
                 if path is not None else {"version": None, "checksum": None,
                                           "version_match": "unknown",
                                           "playset_mods": None, "mod_match": "unknown"})
    snapshot = {
        "path": str(path) if path is not None else filename, "filename": filename, "modified": modified,
        "version": version, "date": date, "empire": empire_name,
        "campaign": {"id": campaign_id, "player_country_id": player_id,
                     "save_version": version, "save_date": date,
                     "required_dlcs": required_dlcs, "dlc_summary": dlc_summary,
                     "mods": save_mods, "installed": installed},
        "player": {
            "id": player_id, "military": military,
            "economy": round(float(direct_scalar(player, "economy_power", default=0) or 0)),
            "technology": round(float(direct_scalar(player, "tech_power", default=0) or 0)),
            "naval_used": round(float(direct_scalar(player, "used_naval_capacity", default=0) or 0)),
            "naval_capacity": None,
            "starbase_used": round(float(direct_scalar(player, "starbase_capacity_used", default=0) or 0)),
            "starbase_capacity": round(float(direct_scalar(player, "starbase_capacity", default=0) or 0)),
            "empire_size": round(float(direct_scalar(player, "empire_size", default=0) or 0)),
            "colonies": len(owned_planets), "stock": stock, "net": net,
            "stock_known": {key: key in stock for key in ALL_RESOURCES if key in RESOURCES or key in stock},
            "net_known": {key: key in income or key in expenses for key in ALL_RESOURCES if key in RESOURCES or key in net},
            "research": {branch: round(income.get(f"{branch}_research", 0), 1)
                         for branch in ("physics", "society", "engineering")},
            "profile": profile,
        },
        "contacts": contacts, "policies": policies, "flag": parse_flag(player),
        "factions": [] if profile.get("is_gestalt") else parse_factions(game, player_id),
        "ideology": parse_ideology_state(game, player, player_id, profile),
    }
    snapshot["technology"] = parse_technology(
        player, {"net": net, "military": military, "profile": profile, "version": version},
        game_dir if include_details else "",
    )
    if include_details:
        from .willpower_ideology import evaluate_ideology
        snapshot["ideology_guide"] = evaluate_ideology(snapshot, game_dir=game_dir)
        snapshot["planets"] = parse_planets(
            game, player, net, profile=profile, snapshot=snapshot, game_dir=game_dir,
        )
        contact_ids = {int(c["id"]) for c in contacts if isinstance(c, dict) and isinstance(c.get("id"), int)}
        galaxy_index = _parse_galaxy_starbase_index(game, player_id, contact_ids)
        snapshot["border_defenses"] = parse_border_defenses(
            game, player_id, contacts, snapshot["planets"], snapshot["player"],
            galaxy_index=galaxy_index,
        )
        snapshot["discoveries"] = parse_player_discoveries(
            game, player, player_id, snapshot["planets"],
            galaxy_index=galaxy_index,
        )
        snapshot["ship_builds"] = ship_builds
        snapshot["ship_builds"].update(parse_player_fleets(
            game, player, snapshot["ship_builds"]["designs"],
            galaxy_index=galaxy_index,
        ))
        component_prerequisite_evidence(
            snapshot["ship_builds"]["designs"], snapshot["technology"], game_dir,
            snapshot["campaign"]["installed"]["version_match"])
        military_policies = {key: value for key, value in snapshot["policies"].items()
                             if is_military_policy_key(key)}
        snapshot["ship_builds"]["policies"] = military_policies
        snapshot["ship_builds"]["policy_details"] = military_policy_details(
            military_policies, game_dir, snapshot["campaign"]["installed"]["version_match"])
        rec = snapshot["ship_builds"].get("recommendation", {})
        if rec and military_policies:
            rec["caveat"] += " Compare this design with the saved military policies shown below."
    else:
        snapshot["planets"] = []
        snapshot["ship_builds"] = ship_builds
    snapshot["_save_fingerprint"] = fingerprint
    return snapshot


def parse_save_bytes(raw_bytes: bytes, filename: str = "uploaded.sav", *,
                     modified: float = 0.0, campaign_label: str = "",
                     include_details: bool = True, game_dir: str = "",
                     max_gamestate_bytes: int = MAX_GAMESTATE_BYTES) -> dict:
    """Parse an in-memory .sav ZIP archive safely (used by browser/web mode)."""
    if len(raw_bytes) > max_gamestate_bytes:
        raise ValueError("The save archive is too large to read safely in this mode")
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
        if not {"meta", "gamestate"}.issubset(archive.namelist()):
            raise ValueError("The file has no Stellaris meta or gamestate")
        meta = bounded_zip_text(archive, "meta", MAX_META_BYTES)
        game = bounded_zip_text(archive, "gamestate", max_gamestate_bytes)
    fingerprint = hashlib.sha256(raw_bytes).hexdigest()
    seed = (campaign_label or scalar(meta, "name", "") or filename).strip().casefold()
    return _parse_save_texts(
        meta, game, path=None, filename=Path(filename).name or "uploaded.sav",
        modified=modified, fingerprint=fingerprint, campaign_seed=f"web:{seed}",
        include_details=include_details, game_dir=game_dir,
    )


def parse_save(path: Path, include_details: bool = True, game_dir: str = "") -> dict:
    with zipfile.ZipFile(path) as archive:
        if not {"meta", "gamestate"}.issubset(archive.namelist()):
            raise ValueError("The file has no Stellaris meta or gamestate")
        meta = bounded_zip_text(archive, "meta", MAX_META_BYTES)
        game = bounded_zip_text(archive, "gamestate", MAX_GAMESTATE_BYTES)
    # Spoiler consent is bound to this exact save. Folder/player IDs can be reused
    # by a new campaign and must never carry consent across that boundary.
    with path.open("rb") as save_stream:
        fingerprint = hashlib.file_digest(save_stream, "sha256").hexdigest()
    return _parse_save_texts(
        meta, game, path=path, filename=path.name, modified=path.stat().st_mtime,
        fingerprint=fingerprint, campaign_seed=path.parent.resolve().as_posix().casefold(),
        include_details=include_details, game_dir=game_dir,
    )


def recent_saves(root: Path, limit: int = 6) -> list[Path]:
    if not root.is_dir():
        return []
    paths = []
    for folder, _, files in os.walk(root):
        for filename in files:
            if filename.lower().endswith(".sav"):
                path = Path(folder) / filename
                try:
                    paths.append((path.stat().st_mtime, path))
                except OSError:
                    continue
    if not paths:
        return []
    autosaves = [item for item in paths if item[1].name.lower().startswith("autosave")]
    if autosaves:
        paths = autosaves
    newest = max(paths)[1]
    campaign_paths = [item for item in paths if item[1].parent == newest.parent]
    return [path for _, path in sorted(campaign_paths, reverse=True)[:limit]]
