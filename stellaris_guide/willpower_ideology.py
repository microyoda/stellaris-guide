"""Stellaris: Willpower DLC Ideology guide, ethic builder, and Galactic Hall planner.

Strictly gated on the Willpower DLC (`"willpower"` active in `campaign.dlc_summary.active_ids`).
Pure stdlib module shared by Desktop (`server.py` / `saves.py`) and Web (`web_bridge.py`).
"""
from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path

from .dlcs import active_dlcs
from .ui_menus import compose_menu_paths, resolve_menu_path

IDEOLOGY_FILE = Path(__file__).with_name("willpower_ideology.json")
WILLPOWER_TECHS = (
    "tech_cultural_envoys",
    "tech_galactic_halls",
    "tech_ideology_projection_1",
    "tech_ideology_projection_2",
)


@lru_cache(maxsize=2)
def load_ideology_catalog(path: Path = IDEOLOGY_FILE) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {"thresholds": [], "tenet_slots": [], "chambers": [], "ethics": []}


def willpower_dlc_active(snapshot: dict | None) -> bool:
    """Return True ONLY when the Willpower DLC is confirmed active in this campaign."""
    campaign = (snapshot or {}).get("campaign") or {}
    summary = campaign.get("dlc_summary")
    if isinstance(summary, dict) and isinstance(summary.get("active_ids"), list):
        return "willpower" in summary["active_ids"]
    req = campaign.get("required_dlcs")
    if isinstance(req, list):
        version = campaign.get("save_version") or (snapshot or {}).get("version") or ""
        return "willpower" in active_dlcs(req, str(version)).get("active_ids", [])
    return False


def _safe_num(value, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError, OverflowError):
        return default


def detect_focus_ethic(snapshot: dict | None) -> tuple[str, str]:
    """Infer the player's primary focus ethic for Willpower from save profile/ideology."""
    player = (snapshot or {}).get("player") or {}
    profile = player.get("profile") or {}
    ideo = (snapshot or {}).get("ideology") or {}
    raw_ethic = str(ideo.get("ethic") or "").lower().removeprefix("ethic_").removeprefix("fanatic_").removeprefix("absolute_")
    valid = {e["id"] for e in load_ideology_catalog().get("ethics", []) if isinstance(e, dict) and e.get("id")}
    if raw_ethic in valid:
        return raw_ethic, "Recorded active Ideology ethic"
    if profile.get("is_gestalt"):
        label = "Machine Intelligence Directive" if profile.get("is_machine") else "Hive Mind Instinct"
        return "gestalt", label
    ethics = [str(e).lower() for e in (profile.get("ethics") or [])]
    # Prefer Absolute -> Fanatic -> first standard ethic.
    for prefix, reason in (("ethic_absolute_", "Absolute ethic detected"),
                           ("ethic_fanatic_", "Fanatic ethic detected"),
                           ("ethic_", "Primary empire ethic")):
        for token in ethics:
            if token.startswith(prefix):
                base = token.removeprefix(prefix)
                if base in valid:
                    return base, f"{reason} ({base.title()})"
    return "egalitarian", "Default ethic planner (no ethic recorded in save)"


def evaluate_ideology(snapshot: dict | None, *, game_dir: str = "") -> dict:
    """Evaluate Willpower DLC state, milestones, reach drivers, and interactive planner data."""
    if not willpower_dlc_active(snapshot):
        return {"enabled": False}

    catalog = load_ideology_catalog()
    ethics_list = [e for e in (catalog.get("ethics") or []) if isinstance(e, dict) and e.get("id")]
    eth_by_id = {e["id"]: e for e in ethics_list}
    fallback_eth = {
        "id": "egalitarian", "label": "Egalitarian", "term": "Ideology",
        "opposes": "authoritarian", "civic_synergy": "", "recommended_chambers": ["commerce"],
        "tenets": [], "colony_tip": "", "border_tip": "", "fow_note": "", "absolute_payoff": "",
    }

    detected_id, detected_reason = detect_focus_ethic(snapshot)
    eth_def = eth_by_id.get(detected_id, fallback_eth)

    player = (snapshot or {}).get("player") or {}
    profile = player.get("profile") or {}
    stock = player.get("stock") or {}
    net = player.get("net") or {}
    net_known = player.get("net_known")
    is_nomad = bool(profile.get("is_nomad"))
    perks = [str(p).lower() for p in (profile.get("ascension_perks") or [])]
    contacts = (snapshot or {}).get("contacts") or []
    factions = (snapshot or {}).get("factions") or []
    ideo = (snapshot or {}).get("ideology") or {}

    founded = bool(ideo.get("active") if ideo.get("active") is not None else profile.get("ideology_active"))
    strength = _safe_num(ideo.get("strength"), 0.0 if not founded else None)
    share = _safe_num(ideo.get("strength_share"), 0.0 if not founded else None)
    momentum = _safe_num(ideo.get("momentum"), None)
    is_authority = ideo.get("is_authority")
    recorded_tenets = [str(t) for t in (ideo.get("tenets") or []) if t][:4]
    has_fow = bool(ideo.get("has_force_of_will") or "ap_force_of_will" in perks)
    is_absolute = bool(ideo.get("is_absolute_ethic") or any("ethic_absolute_" in str(e).lower() for e in (profile.get("ethics") or [])))

    # Tech readiness for the 4 verified force_of_will technologies.
    tech = (snapshot or {}).get("technology") or {}
    researched = set(tech.get("researched") or {})
    branches = tech.get("branches") or {}
    current_ids = {b.get("current_id") for b in branches.values() if isinstance(b, dict) and b.get("current_id")}
    option_ids = {tid for b in branches.values() if isinstance(b, dict) for tid in (b.get("alternative_ids") or [])}
    tech_states: dict[str, str] = {}
    for tid in WILLPOWER_TECHS:
        tech_states[tid] = (
            "researched" if tid in researched else
            "researching" if tid in current_ids else
            "saved_option" if tid in option_ids else "unmet"
        )
    unlocked_hall_slots = (
        3 if tech_states["tech_ideology_projection_2"] == "researched" else
        2 if tech_states["tech_ideology_projection_1"] == "researched" else
        1 if tech_states["tech_galactic_halls"] == "researched" else 0
    )

    # Reach drivers (Unity, Influence, Trade, Contacts/Factions).
    drivers: list[dict] = []
    unity_stock = _safe_num(stock.get("unity"))
    inf_stock = _safe_num(stock.get("influence"))
    unity_net = _safe_num(net.get("unity")) if (not isinstance(net_known, dict) or net_known.get("unity", False)) else None
    inf_net = _safe_num(net.get("influence")) if (not isinstance(net_known, dict) or net_known.get("influence", False)) else None
    trade_net = _safe_num(net.get("trade")) if (not isinstance(net_known, dict) or net_known.get("trade", False)) else None

    if not founded:
        if unity_stock is not None:
            drivers.append({"label": f"Unity {unity_stock:,.0f} / 1,000 to found", "tone": "good" if unity_stock >= 1000 else "watch"})
        if inf_stock is not None:
            drivers.append({"label": f"Influence {inf_stock:,.0f} / 100 to found", "tone": "good" if inf_stock >= 100 else "watch"})
        drivers.append({"label": "First Contact: Ready" if contacts else "Need First Contact", "tone": "good" if contacts else "watch"})
    else:
        if unity_net is not None:
            drivers.append({"label": f"Unity {unity_net:+.1f}/mo", "tone": "good" if unity_net >= 25 else "watch"})
        if inf_stock is not None:
            inf_txt = f"Influence {inf_stock:,.0f}" + (f" ({inf_net:+.1f}/mo)" if inf_net is not None else "")
            drivers.append({"label": inf_txt, "tone": "good" if inf_stock >= 100 else "watch"})
        if trade_net is not None:
            drivers.append({"label": f"Trade {trade_net:+.1f}/mo", "tone": "urgent" if trade_net < 0 else "good"})
        if momentum is not None:
            drivers.append({"label": f"Momentum {momentum:+.1f}", "tone": "urgent" if momentum < 0 else "violet"})
    if is_nomad:
        drivers.append({"label": "Nomad Arkship Hall Modules", "tone": "good"})
    if factions and isinstance(factions[0], dict):
        top_f = factions[0]
        app = _safe_num(top_f.get("approval"))
        fname = str(top_f.get("name") or "").strip()
        if app is not None and fname:
            drivers.append({"label": f"{fname} {app:.0f}%", "tone": "good" if app >= 60 else "watch"})

    # Compute next concrete Willpower action with verified UI Menu Graph paths.
    s_val = strength if strength is not None else 0.0
    sh_val = share if share is not None else 0.0
    is_gestalt_eth = eth_def["id"] == "gestalt" or bool(profile.get("is_gestalt"))
    if not founded:
        nav = resolve_menu_path("society_management", target="Ideology" if is_gestalt_eth else "Factions → Advocate Ideology", game_dir=game_dir)
        next_action = {
            "title": (
                "Establish Gestalt Instinct / Directive (100 Influence + 1,000 Unity)"
                if is_gestalt_eth else
                f"Cultivate Fanatic {eth_def['label']} Faction & Advocate (100 Influence + 1,000 Unity)"
            ),
            "detail": (
                "Establish First Contact, keep Unity and Amenities strong, and bank 100 Influence + 1,000 Unity to formalize your Gestalt Instinct / Directive."
                if is_gestalt_eth else
                f"Keep your Fanatic Faction happy for +50% output, establish First Contact, and bank 100 Influence + 1,000 Unity to formalize your {eth_def['label']} {eth_def['term']}."
            ),
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_cultural_envoys",
        }
    elif strength is not None and s_val < 250:
        nav = resolve_menu_path("technology", target="Society → Cultural Envoys", game_dir=game_dir)
        next_action = {
            "title": f"Push Reach from {s_val:.0f} → 250 Strength (Unlocks Galactic Halls & Tenet I)",
            "detail": "Scale Unity, Amenities, and Trade, research Cultural Envoys, and build Starbase Ideological Beacons on border systems.",
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_cultural_envoys",
        }
    elif tech_states["tech_galactic_halls"] != "researched":
        nav = resolve_menu_path("technology", target="Society → Galactic Halls", game_dir=game_dir)
        next_action = {
            "title": "Research Galactic Halls (Society T2) to construct your relocatable Hall",
            "detail": "Galactic Halls unlock at 250 Strength as a permanent Society option — equip Chambers matching your focus ethic and recruit your Ideological Paragon.",
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_galactic_halls",
        }
    elif (strength is not None and s_val < 500) or tech_states["tech_ideology_projection_1"] != "researched":
        nav = resolve_menu_path("technology", target="Society → Ideology Projection I", game_dir=game_dir)
        next_action = {
            "title": "Reach 500 Strength & research Ideology Projection I (2nd Chamber & Tenet II)",
            "detail": (
                "Install Arkship/Waystation Hall modules and finish Ideology Projection I to expand reach across Waylines."
                if is_nomad else
                "Keep your Galactic Hall orbiting a high-output core world or border chokepoint and research Ideology Projection I."
            ),
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_ideology_projection_1",
        }
    elif (strength is None or s_val < 750 or share is None or sh_val <= 75
          or tech_states["tech_ideology_projection_2"] != "researched"):
        nav = resolve_menu_path("technology", target="Society → Ideology Projection II", game_dir=game_dir)
        next_action = {
            "title": "Scale toward 750+ Strength & >75% Share for Absolute Ethic & Tenet III",
            "detail": "Finish Ideology Projection II (3rd Chamber slot), stack border Ideological Beacons, and verify Strength (>= 750) and Share (> 75%) in game.",
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_ideology_projection_2",
        }
    else:
        nav = compose_menu_paths(
            ["society_management:Ideology" if is_gestalt_eth else "society_management:Factions → Embrace (Absolute Ethic)",
             "government:Traditions → Force of Will"],
            game_dir=game_dir,
        )
        next_action = {
            "title": (
                "Ready for Gestalt Peak & Force of Will Endgame"
                if is_gestalt_eth else
                f"Ready for Absolute {eth_def['label']} & Force of Will Endgame"
            ),
            "detail": (
                "Push to 1,000 Strength Galactic Mandate and verify Force of Will eligibility in game."
                if is_gestalt_eth else
                "Embrace your Fanatic Faction to adopt an Absolute Ethic (3 ethic points), recruit your Ideological Paragon, and push to 1,000 Strength Galactic Mandate."
            ),
            "ui_path": nav["ui_path"], "hotkey": nav["hotkey"], "tech_target": "tech_ideology_projection_2",
        }

    return {
        "enabled": True,
        "detected_ethic": detected_id,
        "detected_reason": detected_reason,
        "founded": founded,
        "ideology_name": ideo.get("name"),
        "strength": strength,
        "strength_share": share,
        "momentum": momentum,
        "is_authority": is_authority,
        "recorded_tenets": recorded_tenets,
        "has_force_of_will": has_fow,
        "is_absolute_ethic": is_absolute,
        "is_nomad": is_nomad,
        "is_gestalt": bool(profile.get("is_gestalt")),
        "perks_count": len(perks),
        "tech_states": tech_states,
        "unlocked_hall_slots": unlocked_hall_slots,
        "reach_drivers": drivers[:5],
        "next_action": next_action,
        "catalog": {
            "thresholds": catalog.get("thresholds") or [],
            "tenet_slots": catalog.get("tenet_slots") or [],
            "chambers": catalog.get("chambers") or [],
            "ethics": ethics_list,
        },
    }
