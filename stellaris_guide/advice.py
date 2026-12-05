"""Plain language recommendations that always work without an AI provider."""

from __future__ import annotations

from .dlcs import has_dlc, parse_release_tuple
from .guide_knowledge import rule_for
from .guide_topics import (
    ai_personalities_roleplay_answer,
    ascension_paths_answer,
    bug_report_answer,
    colony_topic_answer,
    criminal_branch_answer,
    diplomacy_gc_answer,
    edicts_answer,
    empire_size_answer,
    exploration_answer,
    fallen_empire_answer,
    format_card,
    leviathans_answer,
    mod_question_answer,
    patch_notes_answer,
    planet_classes_answer,
    planetary_ascension_answer,
    population_detail_answer,
    relays_gateways_answer,
    ship_detail_answer,
    shortage_answer,
    slavery_purge_answer,
    strategic_resources_answer,
    tech_detail_answer,
    war_detail_answer,
)
from .question_context import QuestionContext, classify_question
from .relic_guide import answer_relic_opportunities
from .traditions_data import ASCENSION_PERKS, TRADITIONS, recommend_traditions_and_perks, summarize_save_traditions
from .wiki_knowledge import answer_wiki_concept, is_definitional_query, lookup_concept, strip_query_wrappers


def signed(value: float) -> str:
    return f"{value:+.1f}"


def make_advice(snapshot: dict, history: list[dict], plan: dict | None = None,
                game_dir: str = "") -> dict:
    from .strategy import make_plan
    return make_plan(snapshot, history, plan, game_dir=game_dir)


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _num(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _fmt_metric(value: object, fmt: str, suffix: str = "") -> str:
    parsed = _num(value)
    return f"{format(parsed, fmt)}{suffix}" if parsed is not None else "unknown"


def _planet_resource_summary(snapshot: dict, resource: str) -> str:
    planets = snapshot.get("planets") or []
    producers = []
    drains = []
    for p in planets:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        prod = _num((p.get("produces") or {}).get(resource)) if isinstance(p.get("produces"), dict) else None
        if prod is not None and prod > 0:
            producers.append((prod, p["name"]))
        upkeep = _num((p.get("upkeep") or {}).get(resource)) if isinstance(p.get("upkeep"), dict) else None
        if upkeep is not None and upkeep > 0:
            drains.append((upkeep, p["name"]))
    parts = []
    if producers:
        producers.sort(reverse=True)
        top = ", ".join(f"{name} ({val:g})" for val, name in producers[:2])
        parts.append(f"Top saved colony output: {top}")
    if drains:
        drains.sort(reverse=True)
        top = ", ".join(f"{name} ({val:g})" for val, name in drains[:2])
        parts.append(f"largest colony upkeep: {top}")
    return (". ".join(parts) + ". ") if parts else ""


def _resource_levers(resource: str, snapshot: dict) -> str:
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    policies = snapshot.get("policies") or {}
    is_gestalt = bool(profile.get("is_gestalt"))
    is_machine = bool(profile.get("is_machine"))
    is_nomad = bool(profile.get("is_nomad"))
    net = player.get("net") or {}
    net_known = player.get("net_known") or {}

    if resource == "energy":
        notes = []
        sb_used = _num(player.get("starbase_used"))
        sb_cap = _num(player.get("starbase_capacity"))
        if sb_used is not None and sb_cap is not None and sb_cap > 0 and sb_used > sb_cap:
            notes.append(f"You are over starbase capacity ({sb_used:g}/{sb_cap:g}), which adds a steep Energy upkeep penalty—downgrade excess starbases first.")
        if is_nomad:
            notes.append("Expand Arkship energy modules and Wayline/Waystation coverage, and trim idle fleet/module upkeep.")
        elif is_gestalt:
            notes.append("Build Generator Districts (Technician Drones) on a Generator-designated world with open housing, add Energy Grids when researched, and prioritize Technician jobs before adding more districts.")
        else:
            notes.append("Build Generator Districts (Technician jobs) on a Generator-designated colony with available pops, add an Energy Grid when unlocked, and check whether Trade surplus or excess Market fees are distorting your monthly flow.")
        notes.append("Also check Energy upkeep drains (undocked fleets away from Crew Quarters starbases, unused districts/buildings, active edicts) and consider Capacity Subsidies or energy-output techs.")
        return " ".join(notes)

    if resource == "minerals":
        if is_nomad:
            return ("Prioritize rich mineral systems along your Waylines and Waystations, and check Arkship alloy/industrial upkeep before expanding.")
        worker = "Mining Drones" if is_gestalt else "Miner jobs"
        return (f"Build Mining Districts ({worker}) on a Mining-designated world with pops ready to fill them, build orbital mining stations in owned systems, "
                "and add a Mineral Purification Plant when unlocked. Watch Forge and Factory mineral upkeep before queueing more industrial districts.")

    if resource == "food":
        if profile.get("uses_food") is False:
            return ("This Machine empire profile normally has little or no Food demand unless feeding bio-trophies, livestock, catalytic jobs, or biological ships. "
                    "Verify actual Food upkeep in game before building Agriculture districts.")
        if is_nomad:
            return ("Add Arkship food/hydroponics modules or harvest food-rich systems along your Waylines, and check crew or biological ship upkeep in game.")
        worker = "Agri-Drones" if is_gestalt else "Farmer jobs"
        return (f"Add Hydroponics Bays to starbases for pop-free Food, or build Agriculture Districts ({worker}) on an Agri-World with open pops. "
                "Check pop, catalytic, or biological ship upkeep if Food is dropping quickly.")

    if resource == "consumer_goods":
        if is_gestalt and profile.get("uses_consumer_goods") is not True:
            return ("Most Gestalt empires do not normally use Consumer Goods (exceptions include Rogue Servitors or Obsessional Directive). "
                    "Verify in game whether this empire actually has Consumer Goods upkeep before building industrial jobs.")
        worker = "Artisan Drones" if is_gestalt else "Artisan jobs"
        econ_policy = policies.get("economic_policy")
        policy_note = f" Saved economic policy is {str(econ_policy).replace('_', ' ')}." if econ_policy else ""
        return (f"Designate a Factory World and fill {worker} (Industrial/Factory districts and Civilian Industries), or pause new Research Labs/Unity buildings until positive—a Consumer Goods shortage halves Research and Unity from jobs.{policy_note} "
                "You can also review your Economic Policy (Civilian vs Mixed vs Militarized Economy) and Trade Policy in game.")

    if resource == "alloys":
        mineral_val = _num(net.get("minerals")) if net_known.get("minerals", True) is not False else None
        mineral_note = (f" Saved Minerals net is {signed(mineral_val)}/month—make sure Mineral income stays positive to feed new foundries."
                        if mineral_val is not None else "")
        if is_nomad:
            return (f"Upgrade Arkship alloy/foundry modules and connect mineral-rich Waystations before queueing more ships.{mineral_note} "
                    "Check fleet upkeep and Nomad policies in game.")
        worker = "Fabricators" if is_machine else ("Foundry Drones" if is_gestalt else "Metallurgist jobs")
        econ_policy = policies.get("economic_policy")
        policy_note = f" Saved economic policy is {str(econ_policy).replace('_', ' ')}." if econ_policy else ""
        return (f"Specialize a Forge World with Industrial/Forge districts and Alloy Foundries ({worker}) where pops are available.{mineral_note}{policy_note} "
                "Check Economic Policy (Militarized vs Mixed Economy) and ship upkeep in game before expanding.")

    if resource == "trade":
        if is_nomad:
            return ("Connect Waystations along active Waylines, cut unnecessary recurring Market purchases (base 30% Market fee), and watch logistics upkeep across Arkships (running out of Trade cuts Job Efficiency by 25%).")
        worker = "Logistics Drones" if is_gestalt else "Trader / Commercial jobs"
        return (f"Add {worker} on a Trade-focused colony, reduce local colony resource deficits that consume logistics Trade, park idle fleets at Crew Quarters starbases, "
                "and pause recurring Market purchases (30% base fee)—running out of Trade cuts Job Efficiency by 25%.")

    if resource == "unity":
        size = _num(player.get("empire_size"))
        size_note = f" Saved Empire Size is {size:g}, which increases Tradition and Edict costs." if size is not None else ""
        worker = "Coordinator or Synapse Drone jobs" if is_gestalt else "Bureaucrat or Priest jobs"
        return (f"Build a dedicated Unification colony with {worker} and keep Faction approval (or Gestalt Directives / Willpower Ideologies if active) healthy.{size_note} "
                "Review active Edicts if Unity upkeep is eating your surplus.")

    if resource == "influence":
        return ("Influence mainly comes from Power Projection (fleet size relative to naval cap), Rivals, Protectorates/Vassals, and certain councilor/event bonuses—and is drained by diplomatic pacts, claims, expansion, and Ideology upkeep. "
                "Cancel unnecessary diplomatic pacts, keep a standing fleet for Power Projection, and watch the 1,000 base storage cap so surplus Influence is not wasted.")

    return "Check your largest deficits, open jobs, and colony designations in game before queueing new districts."


def _resource_answer(resource: str, snapshot: dict, mode: str) -> str:
    from .strategy import resource_runway

    player = snapshot.get("player") or {}
    net = player.get("net") or {}
    stock = player.get("stock") or {}
    net_known = player.get("net_known") or {}
    stock_known = player.get("stock_known") or {}
    label = resource.replace("_", " ")

    facts = []
    net_val = _num(net.get(resource)) if net_known.get(resource, True) is not False else None
    stock_val = _num(stock.get(resource)) if stock_known.get(resource, True) is not False else None
    if net_val is not None:
        facts.append(f"{signed(net_val)}/month")
    else:
        facts.append("monthly rate unknown in this save")
    if stock_val is not None:
        facts.append(f"{stock_val:,.1f} stored")
    if net_val is not None and net_val < 0:
        cover = (snapshot.get("resource_runway") or {}).get(resource) or resource_runway(snapshot, resource)
        if cover.get("status") == "depleting":
            facts.append(f"about {cover['months']:g} months cover ({cover['urgency']} Guide warning)")
    header = f"Saved {label}: " + ", ".join(facts) + "."
    colony_note = _planet_resource_summary(snapshot, resource).strip()
    if mode == "status":
        bullets = [("Balance", header)]
        if colony_note:
            bullets.append(("Colonies", colony_note))
        return format_card(
            f"{label.title()} Status",
            bullets,
            "Ask how to increase it for specific levers, or check the Economy tooltip in game for modifier breakdowns.",
        )
    bullets = [("Balance", header)]
    if colony_note:
        bullets.append(("Colonies", colony_note))
    bullets.append(("How to increase", _resource_levers(resource, snapshot)))
    return format_card(
        f"Increasing {label.title()}",
        bullets,
        "Confirm available district slots, open jobs, and active policies in game before building.",
    )


def economy_answer(snapshot: dict, context: QuestionContext | None = None) -> str:
    from .strategy import resource_runway

    if context and context.focus == "strategic_resources":
        return strategic_resources_answer(snapshot)
    if context and context.focus == "shortage":
        return shortage_answer(snapshot)
    if context and context.focus:
        return _resource_answer(context.focus, snapshot, context.mode)

    net = snapshot["player"]["net"]
    keys = ["energy", "minerals", "food", "consumer_goods", "alloys"]
    if "trade" in net and (snapshot["player"].get("net_known") or {}).get("trade", True) is not False:
        keys.append("trade")
    net_known = snapshot["player"].get("net_known") or {}
    unknown_rates = [key for key in keys if _num(net.get(key)) is None or net_known.get(key, True) is False]

    if context and context.mode in ("how_to", "recommendation"):
        deficits = [key for key in keys if key not in unknown_rates and net[key] < 0]
        if deficits:
            worst = min(deficits, key=lambda key: net[key])
            return (f"Start by fixing your biggest saved deficit ({worst.replace('_', ' ')} {signed(net[worst])}/month). "
                    + _resource_answer(worst, snapshot, "how_to"))
        urgent = [p for p in snapshot.get("planets", []) if (p.get("recommendation") or {}).get("level") == "urgent"]
        if urgent:
            col = urgent[0]
            stab = _fmt_metric(col.get("stability"), ".0f", "%")
            amen = _fmt_metric(col.get("free_amenities"), "+.1f")
            min_note = (f" ({signed(net['minerals'])}/month)"
                        if "minerals" not in unknown_rates else "")
            return (f"No tracked monthly deficit is recorded, so stabilize {col['name']} first ({stab} stability, "
                    f"{amen} free amenities) to protect colony output, then convert surplus Minerals{min_note} "
                    "into Alloys or Research. Ask about a specific resource (e.g. energy or alloys) for targeted steps.")
        return ("No tracked monthly deficit is recorded. Specialize colonies by designation (Generator, Mining, Forge, Factory, Tech-World), "
                "avoid building districts ahead of available pops, and keep Trade positive. Ask about a specific resource (e.g. energy, minerals, alloys, consumer goods, unity) for targeted steps.")

    tracked = [f"{key.replace('_', ' ')} {signed(net[key])}/month" if key not in unknown_rates
               else f"{key.replace('_', ' ')} rate unknown" for key in keys]
    covers = snapshot.get("resource_runway", {})
    deficits = []
    for key in keys:
        if key in unknown_rates or net[key] >= 0:
            continue
        cover = covers.get(key) or resource_runway(snapshot, key)
        label = key.replace("_", " ")
        if cover["status"] == "depleting":
            deficits.append(f"{label}: {cover['stock']:,.1f} stock, about {cover['months']:g} months cover at the saved rate ({cover['urgency']} Guide warning)")
        else:
            deficits.append(f"{label}: stock runway unknown")
    ending = " Deficits: " + "; ".join(deficits) + ". Check the next autosave before spending." if deficits else " No confirmed tracked monthly deficit was recorded."
    if unknown_rates:
        ending += " Some resource rates are unavailable in this save; check them in game."
    return "Your latest monthly balance is " + ", ".join(tracked) + "." + ending


def planet_answer(question: str, snapshot: dict) -> str:
    planets = snapshot.get("planets", [])
    if not planets:
        return "I could not read colony details from this save. Make a new autosave and try again."
    lowered = question.lower()
    selected = next((planet for planet in planets if planet["name"].lower() in lowered), None)
    selected = selected or next((planet for planet in planets if planet["recommendation"]["level"] == "urgent"), None) or planets[0]
    rec = selected["recommendation"]
    return (f"{selected['name']} is a {str(selected.get('designation') or 'colony').lower()} colony with "
            f"{_fmt_metric(selected.get('pops'), '.1f')} pops, {_fmt_metric(selected.get('stability'), '.0f', '%')} stability, "
            f"{_fmt_metric(selected.get('free_housing'), '+.1f')} free housing and "
            f"{_fmt_metric(selected.get('free_amenities'), '+.1f')} free amenities. {rec['title']}: {rec['action']} {rec['reason']}")


def _revolt_answer(planet: dict | None, snapshot: dict) -> str:
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    target = planet
    if target is None and planets:
        low = sorted(
            [(stab, p) for p in planets if (stab := _num(p.get("stability"))) is not None and stab < 40],
            key=lambda pair: pair[0],
        )
        target = low[0][1] if low else None
    prefix = ""
    if target:
        stab = _fmt_metric(target.get("stability"), ".0f", "%")
        amen = _fmt_metric(target.get("free_amenities"), "+.1f")
        hous = _fmt_metric(target.get("free_housing"), "+.1f")
        crime = _fmt_metric(target.get("crime"), ".0f", "%")
        prefix = (f"For {target['name']} (saved stability {stab}, free amenities {amen}, "
                  f"free housing {hous}, crime {crime}): ")
    return _guide_steps("revolt", snapshot, lead=prefix)


def _general_planet_answer(context: QuestionContext, snapshot: dict) -> str:
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    if context.focus == "revolt":
        return _revolt_answer(None, snapshot)
    if context.focus in ("specialization", "unemployment", "crime", "terraforming", "habitats", "multi_colony_system"):
        return colony_topic_answer(context.focus, snapshot)
    if context.focus == "colonize":
        player = _dict(snapshot.get("player"))
        profile = _dict(player.get("profile"))
        net = _dict(player.get("net"))
        net_known = _dict(player.get("net_known"))
        year = _save_year(snapshot)
        colonies = _colony_count(player, planets)
        size = _num(player.get("empire_size"))
        if profile.get("is_nomad"):
            return format_card(
                "Colonization (Nomadic Empire)",
                [
                    ("Nomad profile", "Nomads expand via Arkships and Waystations rather than standard settled planet colonization."),
                    ("Focus", "Build Wayline coverage, maintain Operational Reserves, and upgrade Arkship districts."),
                ],
                "Verify Arkship and Waystation limits in game.",
            )
        status_bits = []
        if year is not None:
            status_bits.append(f"Year {year}")
        if colonies is not None:
            status_bits.append(_colony_label(colonies))
        if size is not None:
            status_bits.append(f"Empire Size {size:g}")
        low_stab_pairs = [(s, p) for p in planets if (s := _num(p.get("stability"))) is not None and s < 40]
        low_stab = [p for _, p in sorted(low_stab_pairs, key=lambda item: item[0])]
        deficits = [r.replace("_", " ") for r in ("minerals", "consumer_goods", "energy")
                    if net_known.get(r, True) is not False and (_num(net.get(r)) or 0) < 0]
        hab_note = ("As a Machine empire, you can colonize almost any planet class regardless of climate."
                    if profile.get("is_machine") else
                    "Prioritize 70%+ (green) habitability worlds first; avoid <50% (red) worlds early until you have terraforming, migration treaties, gene-modding, or droids (low habitability raises pop upkeep/amenities demand and cuts output & growth).")
        if low_stab:
            caution = f"Stabilize {low_stab[0]['name']} ({_fmt_metric(low_stab[0].get('stability'), '.0f', '%')} stability) before over-extending."
        elif deficits:
            caution = f"Fix your saved {', '.join(deficits)} deficit so new colonies do not strain your economy."
        else:
            caution = "Your saved balance looks healthy enough to colonize your next high-habitability worlds now."
        bullets: list[tuple[str, str]] = []
        if status_bits:
            bullets.append(("Your save", ", ".join(status_bits) + "."))
        bullets.extend([
            ("Early pacing", "Colonize your 2 guaranteed habitable worlds right away (aiming for ~3–5 colonies by 2220–2230), since every colony grows pops independently."),
            ("Habitability rule", hab_note),
            ("Empire Size", "Each colony adds +10 base Empire Size (cut by Expansion -15% or Imperial Prerogative -25%), so keep colonizing good worlds as long as Minerals, Consumer Goods, and Stability hold."),
            ("Recommendation", caution),
        ])
        return format_card("How Many Planets to Colonize", bullets)
    if not planets:
        return "I could not read colony details from this save. Make a new autosave and try again."
    focus = context.focus
    if focus == "amenities":
        low = sorted([p for p in planets if (_num(p.get("free_amenities")) or 0) < 0],
                     key=lambda p: _num(p.get("free_amenities")) or 0)
        if not low:
            return "No saved colony currently shows negative free amenities. Check in-game colony tooltips after the next autosave if stability drops."
        listed = "; ".join(
            f"{p['name']} ({_fmt_metric(p.get('free_amenities'), '+.1f')} amenities, {_fmt_metric(p.get('stability'), '.0f', '%')} stability)"
            for p in low[:3]
        )
        return (f"Saved colonies with an amenities deficit: {listed}. "
                "Check open Entertainer or Maintenance Drone jobs first, or add a Holo-Theatre / amenities source before expanding further.")
    if focus == "housing":
        low = sorted([p for p in planets if (_num(p.get("free_housing")) or 0) < 0],
                     key=lambda p: _num(p.get("free_housing")) or 0)
        if not low:
            return "No saved colony currently shows negative free housing. Check individual colony tabs before resettling more pops."
        listed = "; ".join(f"{p['name']} ({_fmt_metric(p.get('free_housing'), '+.1f')} free housing)" for p in low[:3])
        return f"Saved colonies with overcrowding: {listed}. Build City/Housing districts or resettle excess pops, and confirm open jobs in game."
    if focus == "stability":
        with_stab = [(stab, p) for p in planets if (stab := _num(p.get("stability"))) is not None]
        if not with_stab:
            return "Colony stability values were not readable in this save. Check your Colonies screen in game."
        low = sorted([(stab, p) for stab, p in with_stab if stab < 55], key=lambda item: item[0])
        if not low:
            lowest_stab, lowest = min(with_stab, key=lambda item: item[0])
            return (f"No saved colony is below 55% stability (lowest is {lowest['name']} at {lowest_stab:.0f}%). "
                    "Keep amenities positive, crime low, and factions happy to sustain output bonuses.")
        listed = "; ".join(
            f"{p['name']} ({stab:.0f}% stability, {_fmt_metric(p.get('free_amenities'), '+.1f')} amenities)"
            for stab, p in low[:3]
        )
        return (f"Lowest-stability saved colonies: {listed}. Fix negative amenities and high crime first (below 25% risks revolt), "
                "then check faction approval, housing, and martial/anti-crime decisions in game.")
    if focus in ("attention", "build") or context.mode in ("recommendation", "how_to"):
        urgent = [p for p in planets if (p.get("recommendation") or {}).get("level") == "urgent"]
        if urgent:
            first = urgent[0]
            rec = first["recommendation"]
            extra = f" Also watch: {', '.join(p['name'] for p in urgent[1:3])}." if len(urgent) > 1 else ""
            return (f"Start with {first['name']} ({str(first.get('designation') or 'colony').lower()}, "
                    f"{_fmt_metric(first.get('stability'), '.0f', '%')} stability, "
                    f"{_fmt_metric(first.get('free_amenities'), '+.1f')} free amenities, "
                    f"{_fmt_metric(first.get('free_housing'), '+.1f')} free housing). "
                    f"{rec['title']}: {rec['action']} {rec['reason']}{extra}")
        return planet_answer("", snapshot)
    return "Which colony do you mean? Enter its name, or open Planets to compare your colonies."


def tech_answer(snapshot: dict, context: QuestionContext | None = None) -> str:
    branches = snapshot.get("technology", {}).get("branches", {})
    player = snapshot.get("player") or {}
    research = player.get("research") or {}
    focus = context.focus if context else None
    mode = context.mode if context else "status"

    if focus in ("tech_tiers", "mega_engineering", "early_expansion_tech"):
        return tech_detail_answer(focus, snapshot)

    if focus == "research_output" or (focus is None and mode == "how_to"):
        rate_parts = [f"{name.title()} {val:.1f}/mo" for name in ("physics", "society", "engineering")
                      if (val := _num(research.get(name))) is not None]
        size = _num(player.get("empire_size"))
        net = player.get("net") or {}
        net_known = player.get("net_known") or {}
        cg_val = _num(net.get("consumer_goods")) if net_known.get("consumer_goods", True) is not False else None
        header = ("Saved research output: " + ", ".join(rate_parts) + ". ") if rate_parts else ""
        size_note = f"Saved Empire Size is {size:g} (higher Empire Size increases tech costs). " if size is not None else ""
        cg_note = (f"Watch Consumer Goods ({signed(cg_val)}/mo) before adding more labs. "
                   if cg_val is not None and cg_val < 0 else "")
        return (header + size_note + cg_note +
                "To increase research: specialize a Tech-World with Research Labs and Researchers (or Calculators/Brain Drones for Gestalt), "
                "build orbital research stations, assign research-focused Councilors/scientists, and keep Empire Size under control. Confirm upkeep and open jobs in game.")

    if focus in ("physics", "society", "engineering"):
        branch = branches.get(focus, {})
        rate = _num(research.get(focus))
        rate_str = f" ({rate:.1f}/month)" if rate is not None else ""
        if not branch:
            return (f"{focus.title()}{rate_str}: active research queue was not readable from this save. "
                    "Specialize a Tech-World, build orbital stations, and check Tech Tree in game.")
        return (f"{focus.title()}{rate_str}: currently researching {branch.get('current', 'unknown')}; "
                f"suggested next pick is {branch.get('recommendation', 'review options')}. "
                "Open Tech Tree and click Route to inspect exact prerequisites before picking.")

    if not branches:
        return "I could not read the research queues from this save."

    if focus == "branch_compare":
        rates = [(val, name) for name in ("physics", "society", "engineering")
                 if (val := _num(research.get(name))) is not None]
        if rates:
            rates.sort()
            low_val, low_name = rates[0]
            summary = ", ".join(f"{name.title()} {_num(research.get(name)):.1f}/mo" for name in ("physics", "society", "engineering") if _num(research.get(name)) is not None)
            branch = branches.get(low_name, {})
            return (f"Saved research output: {summary}. {low_name.title()} is your lowest branch at {low_val:.1f}/month "
                    f"(researching {branch.get('current', 'unknown')}; suggested next pick: {branch.get('recommendation', 'review options')}). "
                    "Check orbital stations, scientist traits, and specialty labs in game.")

    if mode == "recommendation":
        picks = [f"{name.title()}: {branches.get(name, {}).get('recommendation', 'review options')}"
                 for name in ("physics", "society", "engineering")]
        return ("Suggested next research picks — " + "; ".join(picks) +
                ". Open Tech Tree and click Route to verify prerequisites and check each tech's in-game effect before choosing.")

    parts = []
    for name in ("physics", "society", "engineering"):
        branch = branches.get(name, {})
        rate = _num(research.get(name))
        rate_str = f" ({rate:.1f}/mo)" if rate is not None else ""
        parts.append(f"{name.title()}{rate_str}: researching {branch.get('current', 'unknown')}; suggested next pick {branch.get('recommendation', 'review options')}")
    return ". ".join(parts) + ". Check each technology's in-game effect before choosing."


def ship_answer(snapshot: dict, context: QuestionContext | None = None) -> str:
    player = snapshot.get("player") or {}
    focus = context.focus if context else None
    mode = context.mode if context else "status"

    if focus in ("ship_designer", "fleet_stuck",
                 "hull_corvette", "hull_battleship", "hull_cruiser", "cloaking"):
        return ship_detail_answer(focus, snapshot)

    if focus == "science_ship":
        year = _save_year(snapshot)
        net = _dict(player.get("net"))
        net_known = _dict(player.get("net_known"))
        alloys = _num(net.get("alloys")) if net_known.get("alloys", True) is not False else None
        summary = summarize_save_traditions(snapshot)
        profile = _dict(player.get("profile"))
        raw_tr = set(profile.get("traditions")) if isinstance(profile.get("traditions"), (list, tuple)) else set()
        cap = 3
        cap_sources = []
        if "tr_discovery_science_division" in raw_tr:
            cap += 1
            cap_sources.append("Discovery Science Division +1")
        if "tr_aptitude_psychological_profiling" in raw_tr:
            cap += 1
            cap_sources.append("Aptitude +1")
        if "transcendent_learning" in summary["perk_keys"]:
            cap += 2
            cap_sources.append("Transcendent Learning +2")
        if "archaeoengineers" in summary["perk_keys"]:
            cap += 1
            cap_sources.append("Archaeo-Engineers +1")
        yr_txt = f"Year {year}" if year else "early game"
        alloy_txt = f", Alloys {signed(alloys)}/mo" if alloys is not None else ""
        cap_txt = f" ({', '.join(cap_sources)})" if cap_sources else " (base cap 3; raise with Discovery +1, Transcendent Learning +2, or Aptitude +1)"
        push_txt = ("Push to 4–5 Science Ships if you raise Scientist cap so you can race to chokepoints and habitable worlds; skip slow high-level anomalies until borders are secured."
                    if cap <= 3 else
                    "Use your extra Scientist cap to race to chokepoints and habitable worlds; skip slow high-level anomalies until borders are secured.")
        return format_card(
            f"Science Ships to Build ({yr_txt}{alloy_txt})",
            [
                ("Recommended count", f"Build up to **{cap} Science Ships** early to match your estimated Scientist Leader Capacity of {cap}{cap_txt}."),
                ("Council & Eager tip", "Your Head of Research on the Council can still command a Science Ship, and Eager scientists below level 4 do not count against cap."),
                ("Early priority", push_txt),
                ("Cap warning & scaling", "Exceeding Scientist cap multiplies leader upkeep and cuts XP by 0.85^(over cap). Scale down to 1–2 ships in mid/late game for digs, rifts, and debris."),
            ],
            "Confirm your current Science Ship and Scientist count in the Outliner and Leaders screen.",
        )

    if focus == "construction_ship":
        year = _save_year(snapshot)
        profile = _dict(player.get("profile"))
        net = _dict(player.get("net"))
        net_known = _dict(player.get("net_known"))
        inf = _num(net.get("influence")) if net_known.get("influence", True) is not False else None
        yr_txt = f"Year {year}" if year else "early game"
        inf_txt = f" (saved Influence {signed(inf)}/mo)" if inf is not None else ""
        if profile.get("is_nomad"):
            return format_card(
                f"Construction Ships for Nomads ({yr_txt})",
                [
                    ("Recommended count", f"2 Constructors are usually plenty{inf_txt} — one placing Waystations along active Waylines and one harvesting or building orbital infrastructure."),
                    ("Upkeep", "Watch Influence and Alloy costs before building extra idle constructors."),
                ],
                "Verify Waystation and Wayline limits in game.",
            )
        return format_card(
            f"Construction Ships to Build ({yr_txt})",
            [
                ("Early game", f"Build **2 Construction Ships**{inf_txt} — use one to claim star systems toward chokepoints and habitable worlds, and the second to build mining/research stations behind it."),
                ("When to add a 3rd", "Only if expanding rapidly on two opposite fronts; Influence (75 base per outpost) is usually the real bottleneck, and idle constructors drain Energy upkeep."),
                ("Mid / late game", "Keep 1–2 constructors for Hyper Relays, Gateways, and Megastructures."),
            ],
            "Watch your Influence income before queueing extra outposts.",
        )

    if focus == "colony_ship":
        profile = _dict(player.get("profile"))
        if profile.get("is_nomad"):
            return format_card("Colony Ships (Nomadic Empire)", [("Nomad profile", "Nomadic empires expand through Arkships and Waystations rather than standard Colony Ships.")])
        colonies = _colony_count(player, [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")])
        col_txt = f" (currently {_colony_label(colonies)})" if colonies is not None else ""
        return format_card(
            "Colony Ships to Build",
            [
                ("On demand only", f"Build **1 Colony Ship per target habitable world**{col_txt} right as you claim its system — don't stockpile idle Colony Ships (they cost Alloys, Food/CG, and Energy upkeep)."),
                ("Habitability", "Prioritize 70%+ (green) habitability worlds first."),
            ],
            "Confirm the target planet's habitability and modifiers in game before launching.",
        )

    if focus == "titan":
        apoc = has_dlc(snapshot, "apocalypse")
        dlc_note = ("Apocalypse DLC is not recorded in this save (required for player Titans). "
                    if apoc is False else "")
        return (dlc_note +
                "Post-4.3 Titan rules: Titan Cap is 1 + 1 per 800 Naval Capacity (capped at 13 Titans at 9,999 naval cap). "
                "Fixed slots: 1 Titanic Perdition Beam, 6 Large weapons, 12 Large utility, 3 Aux, and 1 Aura. "
                "Standard build: Perdition Beam + 6x Kinetic Artillery + 3x Auxiliary Fire-Control + Artillery computer. "
                "Aura stacking: hostile auras (e.g. Shield Dampener) apply once per battle in the main fleet; friendly support auras apply per fleet. "
                "Confirm unlocked components and alloy upkeep in Ship Designer.")

    if focus == "starbase_capacity":
        sb_used = _num(player.get("starbase_used"))
        sb_cap = _num(player.get("starbase_capacity"))
        sb_text = (f"Saved starbases: {sb_used:g} / {sb_cap:g}."
                   if sb_used is not None and sb_cap is not None else "Saved starbase capacity is unavailable in this save.")
        over_note = (" You are currently over cap, which adds a steep Energy upkeep penalty—downgrade low-value starbases first."
                     if sb_used is not None and sb_cap is not None and sb_cap > 0 and sb_used > sb_cap else "")
        profile = player.get("profile") or {}
        if profile.get("is_nomad"):
            levers = "Expand Waystation/Wayline capacity through Nomad technologies and traditions rather than standard settled starbases."
        else:
            levers = ("Increase Starbase Capacity by owning more systems, researching Starbase Capacity technologies (such as Interstellar Economics / Doctrine techs), "
                      "picking Unyielding or Supremacy traditions, using the Fortify the Border edict, or taking Grasp the Void. "
                      "You can also downgrade unneeded starbases back to Outposts.")
        return f"{sb_text}{over_note} {levers} Confirm exact bonuses and eligibility in game."

    if focus == "naval_capacity":
        naval_used = _num(player.get("naval_used"))
        naval_cap = _num(player.get("naval_capacity"))
        sb_used = _num(player.get("starbase_used"))
        sb_cap = _num(player.get("starbase_capacity"))
        used_text = f"{naval_used:g}" if naval_used is not None else "unknown"
        cap_text = f"{naval_cap:g}" if naval_cap is not None else "unknown in save"
        sb_text = (f" Starbases: {sb_used:g}/{sb_cap:g}."
                   if sb_used is not None and sb_cap is not None else "")
        profile = player.get("profile") or {}
        if profile.get("is_nomad"):
            levers = "Expand Arkship naval modules, Waystation support, and naval-capacity technologies/traditions."
        else:
            levers = ("Build Anchorage starbases with Naval Logistics Offices (staying within Starbase Capacity), "
                      "add Strongholds/Fortresses (Soldier jobs) on border worlds, and prioritize Naval Capacity technologies and Supremacy traditions.")
        return f"Saved naval usage: {used_text} / {cap_text}.{sb_text} {levers} Confirm your exact naval cap and alloy upkeep in game."

    rec = snapshot.get("ship_builds", {}).get("recommendation", {})
    if focus == "ship_config" or mode == "how_to":
        lead = (f"Current saved build focus: {rec['title']} ({rec['quantity']}). "
                if isinstance(rec, dict) and rec.get("title") and rec.get("quantity") else "")
        return (lead +
                "General Ship Designer configuration: start with ~50% Armor / ~50% Shields and mixed Kinetic + Energy (or Disruptors/Missiles) when enemy gear is unknown. "
                "Counter visible enemies: use Armor-heavy (~70-80%) vs Kinetic weapons, Shield-heavy (~70-80%) vs Energy weapons, Armor + Point-Defense/Flak vs Missiles/Torpedoes; "
                "use Kinetic or bypass weapons vs Shield-heavy enemies and Energy/Torpedoes vs Armor-heavy enemies. Add Afterburners on Corvettes/Frigates/Cruisers and open Fleet → Design Finder for hull-by-hull blueprints. "
                "Confirm unlocked tiers, reactor power, and alloy upkeep in Ship Designer.")

    if not rec:
        return "I could not read your owned ship designs from this save."
    return f"{rec['title']}. {rec['quantity']}. {rec['reason']} {rec['caveat']}"


AI_PERSONALITY_WARNINGS = {
    "fanatical_befrienders": "Fanatical Befrienders (+100 base opinion masks 2x Aggressiveness and 1.5x Bravery—willing to attack Superior empires)",
    "fanatic_purifiers": "Fanatic Purifiers (total-war genocidal AI; diplomacy is disabled)",
    "devouring_swarm": "Devouring Swarm (total-war Hive Mind; diplomacy is disabled)",
    "exterminators": "Determined Exterminators (total-war Machine Intelligence toward organics)",
    "metalhead": "Metalheads (extreme aggression and bravery; hostile toward almost everyone)",
    "hegemonic_imperialists": "Hegemonic Imperialists (aggressive conqueror/subjugator)",
    "democratic_crusaders": "Democratic Crusaders (aggressive toward non-democratic empires)",
    "slaving_despots": "Slaving Despots (expansionist conqueror/raider)",
    "honorbound_warriors": "Honorbound Warriors (high bravery; willing to challenge stronger fleets)",
}


def threat_answer(snapshot: dict) -> str:
    contacts = snapshot.get("contacts", [])
    if not contacts:
        return "No contacted empires were readable. Check the in-game diplomacy screen."
    spoilers = snapshot.get("_spoilers_active") is True
    risky = []
    for item in contacts:
        intel = _num(item.get("intel"))
        if not spoilers and (intel is None or intel < 10):
            continue
        pers = str(item.get("personality") or "").lower()
        if pers in AI_PERSONALITY_WARNINGS:
            risky.append((item["name"], AI_PERSONALITY_WARNINGS[pers]))
    known = [item for item in contacts if item.get("opinion") is not None]
    if not known and not risky:
        return "Contacts exist, but their opinions were not readable. Check in-game intel before naming a threat."
    parts = []
    if known:
        top = min(known, key=lambda item: item["opinion"])
        parts.append(f"Review {top['name']} first: recorded opinion {top['opinion']:+d}.")
    if risky:
        flagged = "; ".join(f"{name}: {note}" for name, note in risky[:2])
        parts.append(f"High-risk AI personalities recorded: {flagged}.")
    parts.append("Check borders, visible naval strength, treaties and intentions in game. "
                 "A save can contain foreign power your empire has not discovered.")
    return " ".join(parts)


def _guide_steps(topic: str, snapshot: dict, lead: str = "") -> str:
    card = rule_for(topic, snapshot)
    if not card:
        return "I do not have verified steps for this topic yet. Check the relevant screen in Stellaris."
    bullets = "\n".join(f"- {step}" for step in card["steps"])
    suffix = card["check"]
    if card["applicability"] != "version_checked":
        suffix += " Your game version, DLC or mod rules have not been confirmed against this guide."
    header = (lead.strip() + "\n") if lead.strip() else ""
    return f"{header}{bullets}\nCheck: {suffix}"


def _named_problem(context: QuestionContext) -> str | None:
    if context.ambiguous:
        return "I found more than one possible name in this save. Please choose the exact planet or empire name."
    if context.missing_name:
        kind = "empire" if context.scope == "contact" else "colony"
        article = "an" if kind == "empire" else "a"
        return (f"I could not match {context.missing_name} to {article} {kind} in this selected save. "
                f"Check the selected campaign and use the {kind}'s name as shown in Stellaris.")
    return None


def _population_answer(context: QuestionContext, snapshot: dict) -> str:
    if context.planet is None:
        return _guide_steps("population", snapshot, lead="To grow a colony's population:")
    planet = context.planet
    name = planet["name"]
    facts = [f"{name} has {planet['pops']:g} recorded pops"] if isinstance(planet.get("pops"), (int, float)) else [f"{name}'s population was not readable"]
    housing = planet.get("free_housing")
    if isinstance(housing, (int, float)):
        facts.append(f"{housing:+g} free housing")
    lead = ", ".join(facts) + ". The save does not verify its growth, assembly or migration rate."
    return _guide_steps("population", snapshot, lead=lead)


def _policy_answer(context: QuestionContext, snapshot: dict) -> str:
    subject = f"For {context.planet['name']}, " if context.planet else ""
    selected = snapshot.get("policies") or {}
    selected_note = (f"The save records {len(selected)} selected empire policies, but cannot prove that "
                     "an alternative is available for you now. ") if isinstance(selected, dict) and selected else ""
    return _guide_steps("policy", snapshot, lead=subject + selected_note)


def _planet_economy_answer(planet: dict, snapshot: dict) -> str:
    def listed(values: object) -> str:
        if not isinstance(values, dict):
            return "not readable"
        shown = [(key.replace("_", " "), value) for key, value in values.items()
                 if isinstance(value, (int, float)) and value > 0]
        return ", ".join(f"{key} {value:g}" for key, value in shown[:5]) or "none recorded"

    name = planet["name"]
    lead = (f"{name}'s saved local production: {listed(planet.get('produces'))}; "
            f"upkeep: {listed(planet.get('upkeep'))}. This is the colony, not your empire-wide balance.")
    return _guide_steps("planet_economy", snapshot, lead=lead)


def _espionage_answer(context: QuestionContext, snapshot: dict) -> str:
    contact = context.contact
    if not contact and context.mode != "how_to":
        return "Which known empire do you mean? Enter its name from Contacts to check its recorded intel and spy network."
    if contact:
        facts = []
        if contact.get("intel") is not None:
            facts.append(f"recorded intel {contact['intel']:g}" if isinstance(contact["intel"], (int, float)) else "intel recorded")
        facts.append("a spy network is recorded" if contact.get("spy_network") is True else
                     "a spy network is not verified from this save")
        prefix = f"For {contact['name']}, the selected save shows " + "; ".join(facts) + ". "
        if context.mode == "recommendation":
            return (prefix + "Whether an espionage operation is available or worthwhile is not verified by this save. "
                    "Check the target's Espionage screen, operation cost and likely diplomatic consequences in game.")
        if context.mode == "status":
            return prefix + "Check the target's Espionage screen for current operation progress and availability."
    else:
        prefix = "How to investigate another empire (Espionage)"
    return _guide_steps("espionage", snapshot, lead=prefix)


def _nomads_answer(snapshot: dict) -> str:
    nomads = has_dlc(snapshot, "nomads")
    if nomads is False:
        return ("Nomads DLC is not recorded in this save's required_dlcs. "
                "Standard settled-empire colony, starbase, and fleet guidance applies to this campaign.")
    profile = (snapshot.get("player") or {}).get("profile") or {}
    prefix = ("This save shows a Nomadic empire profile." if profile.get("is_nomad")
              else "Nomads DLC is recorded (or unconfirmed) in this save, though this empire does not look actively Nomadic.")
    return _guide_steps("nomads", snapshot, lead=prefix)


def _ideologies_answer(snapshot: dict) -> str:
    version = (snapshot.get("campaign") or {}).get("save_version") or snapshot.get("version")
    release = parse_release_tuple(version)
    if release and release < (4, 6, 0):
        return (f"This save is {version}, which predates Stellaris 4.6 Corona Borealis and the Willpower expansion. "
                "Ideologies, Fanatic Factions, and Galactic Halls are not available in 4.5 Cygnus campaigns.")
    willpower = has_dlc(snapshot, "willpower")
    if willpower is False:
        return ("Willpower DLC is not recorded in this save's required_dlcs. "
                "Base-game faction approval and Unity/Stability mechanics apply instead of Willpower Ideologies.")
    return _guide_steps("ideologies", snapshot, lead="Willpower Ideologies (4.6 Corona Borealis)")


def _trade_storage_answer(snapshot: dict) -> str:
    player = snapshot.get("player") or {}
    net = player.get("net") or {}
    stock = player.get("stock") or {}
    facts = []
    if "trade" in net and (player.get("net_known") or {}).get("trade", True) is not False:
        facts.append(f"monthly trade {signed(net['trade'])}")
    if "trade" in stock and (player.get("stock_known") or {}).get("trade", True) is not False:
        facts.append(f"stored trade {stock['trade']:,.1f}")
    if "influence" in stock and (player.get("stock_known") or {}).get("influence", True) is not False:
        facts.append(f"stored influence {stock['influence']:,.0f}")
    prefix = ("From this save: " + ", ".join(facts) + ".") if facts else "Trade, Market & Storage Caps"
    return _guide_steps("trade_storage", snapshot, lead=prefix)


def _crisis_answer(context: QuestionContext, snapshot: dict) -> str:
    counters = {
        "prethoryn": (
            "Prethoryn Scourge counter: Prethoryn use zero shields (all armor + huge hull) with biological missiles and strike craft. "
            "Fit 100% Armor (skip shields) + Flak/Point-Defense escorts, and arm fleets with Energy weapons (Tachyon Lances, Plasma, Lasers) and Strike Craft. "
        ),
        "unbidden": (
            "The Unbidden (Extradimensional Invaders) counter: Unbidden use massive shields and zero armor, with anti-armor weapons and slow sublight speed. "
            "Fit Maximum Shields + Shield Capacitors (skip armor) and pure long-range Kinetic weapons (Giga Cannons, Kinetic Artillery) to kite them; "
            "avoid pure bypass weapons inside Dimensional Anchor systems where shield hardening spikes. "
        ),
        "contingency": (
            "The Contingency counter: Contingency ships use balanced 1:4:4 Hull/Armor/Shields with low hardening and heavy mixed weapons. "
            "Fit balanced Shields + Armor with Shield Capacitors/Afterburners, and use shield/armor bypass weapons (Focused Arc Emitters, Disruptors, Missiles, Strike Craft). "
        ),
        "cetana": (
            "Cetana (The Synthetic Queen, The Machine Age DLC) counter: her flagship structures have huge health pools and resist penetration/bypass builds. "
            "Field massed Devastator Torpedo Frigates with Afterburners for raw DPS against the flagship, supported by artillery/carrier fleets to clear patrols. "
        ),
        "midgame": (
            "Midgame Crises & Great Khan: in 4.x the Great Khan scales more dangerously than older patches (prepare ~40k+ fleets, kill the flagship twice, or submit as a Satrapy temporarily to preserve your empire). "
            "Other midgame threats: Gray Tempest (Distant Stars — destroy Central Factory in L-Cluster), Voidworm Plague (Grand Archive — clear Nests early), Crystal Rift / The Formless (Astral Planes), and War in Heaven (Leviathans)."
        ),
    }
    prefix = counters.get(context.focus or "", "")
    profile = (snapshot.get("player") or {}).get("profile") or {}
    nomad_note = "Nomad warning: crisis fleets destroy Arkships outright rather than disabling them. " if profile.get("is_nomad") else ""
    lead = (prefix + nomad_note).strip() or "Endgame & Midgame Crisis Readiness"
    return _guide_steps("crisis", snapshot, lead=lead)


def _council_answer(snapshot: dict) -> str:
    version = (snapshot.get("campaign") or {}).get("save_version") or snapshot.get("version")
    release = parse_release_tuple(version)
    size = _num((snapshot.get("player") or {}).get("empire_size"))
    parts = []
    if size is not None:
        agenda_cost = round(7000 * (1 + max(0.0, size - 100) * 0.001))
        parts.append(f"At saved Empire Size {size:g}, estimated base Agenda progress cost is ~{agenda_cost:,}.")
    if release and release < (4, 6, 0):
        parts.append(f"This save is {version} (pre-4.6): the 5th Council seat still follows 4.5 civic unlock rules rather than 4.6's Galactic Administration tech.")
    elif release and release >= (4, 6, 0):
        parts.append("In 4.6 Corona Borealis, the 5th Council seat unlocks via Galactic Administration tech rather than a 3rd civic.")
    lead = " ".join(parts) if parts else "Council & Agendas"
    return _guide_steps("council", snapshot, lead=lead)


def _leaders_answer(snapshot: dict) -> str:
    paragons = has_dlc(snapshot, "galactic_paragons")
    prefix = ("With Galactic Paragons active, you manually pick traits, Veteran classes unlock at level 4 (Tier 3 cap), and Destiny traits at level 8."
              if paragons is True else
              "Without Galactic Paragons listed, traits auto-roll and Veteran traits cap at Tier 2."
              if paragons is False else "Leaders & Leader Capacity")
    return _guide_steps("leaders", snapshot, lead=prefix)


def _subjects_answer(snapshot: dict) -> str:
    overlord = has_dlc(snapshot, "overlord")
    prefix = ("Overlord DLC is active, enabling negotiable Agreement terms, Specialist Subjects (Bulwark/Scholarium/Prospectorium), and Overlord Holdings."
              if overlord is True else
              "Overlord DLC is not recorded in this save, so specialized subject types and custom holdings are unavailable."
              if overlord is False else "Subjects & Vassal Loyalty")
    return _guide_steps("subjects", snapshot, lead=prefix)


def _megastructures_answer(snapshot: dict) -> str:
    profile = (snapshot.get("player") or {}).get("profile") or {}
    parts = []
    if profile.get("is_nomad"):
        parts.append("This empire has a Nomadic profile: Habitats, Deep Space Citadels, Orbital Rings, and most multi-stage megastructures are blocked (only Quantum Catapult, Arc Furnace, and Ambition megastructures).")
    if has_dlc(snapshot, "biogenesis") is True:
        parts.append("BioGenesis DLC enables Deep Space Citadels (1/system cap, +1 with Eternal Vigilance or Starlit Citadel).")
    lead = " ".join(parts) if parts else "Megastructures & Deep Space Citadels"
    return _guide_steps("megastructures", snapshot, lead=lead)


def _government_answer(snapshot: dict) -> str:
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    version = (snapshot.get("campaign") or {}).get("save_version") or snapshot.get("version")
    release = parse_release_tuple(version)
    parts = []
    if profile.get("authority"):
        auth_label = str(profile["authority"]).removeprefix("auth_").replace("_", " ")
        parts.append(f"Saved authority: {auth_label}.")
    size = _num(player.get("empire_size"))
    if size is not None:
        parts.append(f"At saved Empire Size {size:g}, reforming government costs about {int(round(size * 10)):,} Unity (20-year cooldown).")
    if release and release < (4, 6, 0):
        parts.append(f"Note: this save is {version} (4.5 rules), where Corporate empires still cannot take Fanatic Authoritarian/Egalitarian.")
    lead = " ".join(parts) if parts else "Government & Reforms"
    return _guide_steps("government", snapshot, lead=lead)


def _save_year(snapshot: dict) -> int | None:
    date_text = str(snapshot.get("date") or (snapshot.get("campaign") or {}).get("save_date") or "")
    parts = date_text.split(".")
    if parts and parts[0].isdigit():
        return int(parts[0])
    return None


def _colony_count(player: dict, planets: list[dict]) -> float | None:
    explicit = _num(player.get("colonies"))
    if explicit is not None:
        return explicit
    return float(len(planets)) if planets else None


def _is_dlc_missing(snapshot: dict, dlc_label: str | None) -> bool:
    if not dlc_label:
        return False
    parts = [part.strip() for part in dlc_label.split("/") if part.strip()]
    return bool(parts) and all(has_dlc(snapshot, part) is False for part in parts)


def _colony_label(count: float) -> str:
    n = int(count)
    return f"{n} colony" if n == 1 else f"{n} colonies"


def _tradition_fit_note(key: str, snapshot: dict, summary: dict) -> str:
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    net = player.get("net") or {}
    net_known = player.get("net_known") or {}
    research = player.get("research") or {}
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    year = _save_year(snapshot)
    colonies = _colony_count(player, planets)
    size = _num(player.get("empire_size"))
    is_gestalt = bool(profile.get("is_gestalt"))
    is_machine = bool(profile.get("is_machine"))
    is_megacorp = bool(profile.get("is_megacorp"))
    is_nomad = bool(profile.get("is_nomad"))
    low_stab = sorted(
        [(s, p["name"]) for p in planets if (s := _num(p.get("stability"))) is not None and s < 40],
        key=lambda item: item[0],
    )

    if key == "prosperity":
        notes = []
        if is_nomad:
            notes.append("For your Nomadic empire, Prosperity swaps mining-station bonuses for Arkship harvest output (+10% adopt, +15% finish) and +1 max Arkship district.")
        else:
            col_txt = _colony_label(colonies) if colonies is not None else "your colonies"
            yr_txt = f"Year {year}, " if year else ""
            deficits = [r.replace("_", " ") for r in ("energy", "minerals", "consumer_goods", "alloys")
                        if net_known.get(r, True) is not False and (_num(net.get(r)) or 0) < 0]
            if deficits:
                notes.append(f"For your save ({yr_txt}{col_txt}, deficits in {', '.join(deficits)}), Prosperity helps trim structure/job upkeep (-10%/-5%) and lift all colony job output (+5%) once districts are built.")
            else:
                notes.append(f"For your save ({yr_txt}{col_txt}), Prosperity is a strong economic multiplier once you are building up districts and specialist worlds.")
        if low_stab:
            notes.append(f"Note: Prosperity does not directly fix revolt risk — stabilize {low_stab[0][1]} ({low_stab[0][0]:.0f}% stability) first (or consider Harmony/Synchronicity for +3 Stability).")
        return " ".join(notes)

    if key == "discovery":
        tot_sci = sum(v for k in ("physics", "society", "engineering") if (v := _num(research.get(k))) is not None)
        sci_txt = f" (saved research ~{tot_sci:.0f}/mo)" if tot_sci > 0 else ""
        if year and year < 2235:
            return f"At Year {year}{sci_txt}, Discovery is at peak value while your science ships are still surveying and hunting anomalies."
        return f"At your current stage{sci_txt}, Discovery's +1 tech alternative and +10% Research Speed finisher remain useful, though early survey speed matters less once borders are mapped."

    if key == "expansion":
        col_txt = f" ({_colony_label(colonies)})" if colonies is not None else ""
        if year and year < 2240:
            return f"At Year {year}{col_txt}, Expansion pays off best while you are still claiming systems and founding early colonies."
        return f"Past the early land-grab{col_txt}, Expansion loses value compared to Prosperity, Statecraft, or Supremacy unless you are still colonizing heavily."

    if key == "supremacy":
        nav_used = _num(player.get("naval_used"))
        nav_cap = _num(player.get("naval_capacity"))
        nav_txt = f" (saved naval usage {nav_used:g}" + (f"/{nav_cap:g})" if nav_cap is not None else ")") if nav_used is not None else ""
        return f"Strong pick whenever you are preparing for war, facing aggressive neighbors, or scaling fleets{nav_txt}."

    if key == "unyielding":
        sb_used = _num(player.get("starbase_used"))
        sb_cap = _num(player.get("starbase_capacity"))
        if sb_used is not None and sb_cap is not None:
            return f"Your save is at {sb_used:g}/{sb_cap:g} starbases — Unyielding adds +4 total Starbase Capacity for extra Anchorages, Hydroponics Bays, or border bastions."
        return "Best when you need +4 Starbase Capacity for Anchorages/Hydroponics or want to fortify chokepoints."

    if key == "mercantile":
        if is_gestalt:
            return "Note: Gestalt empires use Logistics instead of Mercantile."
        trade = _num(net.get("trade")) if net_known.get("trade", True) is not False else None
        trade_txt = f" (saved monthly Trade {signed(trade)})" if trade is not None else ""
        if is_megacorp:
            return f"Core pick for your MegaCorp{trade_txt}: Consumer Benefits / Marketplace of Ideas let Trade cover Consumer Goods or Unity."
        return f"Best if you lean into Trader jobs or need Trade to cover Consumer Goods/Unity{trade_txt}; skip if your economy is basic-resource/alloy focused."

    if key == "logistics":
        if not is_gestalt:
            return "Note: Logistics is the Gestalt trade/logistics tree; non-Gestalt empires use Mercantile."
        return "Helps Gestalt empires keep Trade positive and reduce ship and structure logistics upkeep."

    if key == "harmony":
        if is_gestalt:
            return "Note: Gestalt empires use Synchronicity instead of Harmony."
        if low_stab:
            return f"Directly helps your low-stability colony ({low_stab[0][1]} at {low_stab[0][0]:.0f}%) via +3 Stability, -10 Crime, and -10% pop upkeep."
        return "Best for mid/late-game tall play, cutting pop Empire Size (-5%), and stacking Planetary Ascension (+25% effect)."

    if key == "synchronicity":
        if not is_gestalt:
            return "Note: Synchronicity is the Gestalt counterpart to Harmony."
        if low_stab:
            return f"Directly helps stabilize {low_stab[0][1]} ({low_stab[0][0]:.0f}%) while cutting pop and leader upkeep."
        return "Strong Gestalt midgame tree for -10% pop upkeep, -20% leader upkeep, +3 Stability, and Planetary Ascension."

    if key == "statecraft":
        size_txt = f" (saved Empire Size {size:g})" if size is not None else ""
        return f"High-value across almost every campaign{size_txt}: rapid Councilor XP from finishing Agendas snowballs your whole empire."

    if key == "versatility":
        if not is_machine:
            return "Note: Versatility is exclusive to Machine Intelligence empires."
        return "Solid Machine Intelligence utility tree for +10% Pop Assembly speed and Unity from Maintenance Drones."

    if key in ("genetics", "cybernetics", "synthetics", "psionics"):
        remaining = max(0, 7 - summary["tree_count"])
        return f"You currently have {summary['tree_count']}/7 Tradition tree slots used ({remaining} open) — keep an open slot ready for your chosen Ascension Path."

    return TRADITIONS[key]["role"]


def _perk_fit_note(key: str, snapshot: dict) -> str:
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    research = player.get("research") or {}
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    colonies = _colony_count(player, planets)
    size = _num(player.get("empire_size"))
    is_megacorp = bool(profile.get("is_megacorp"))
    is_nomad = bool(profile.get("is_nomad"))
    is_gestalt = bool(profile.get("is_gestalt"))

    if key == "imperial_prerogative":
        if is_megacorp:
            return "Eligibility note: MegaCorp empires cannot take Imperial Prerogative."
        if is_nomad:
            return "For Nomads, Imperial Prerogative grants +15% Ruler workforce and +2 Official cap instead of colony Empire Size reduction."
        bits = []
        if colonies is not None:
            bits.append(_colony_label(colonies))
        if size is not None:
            bits.append(f"Empire Size {size:g}")
        ctx = f" ({', '.join(bits)})" if bits else ""
        return f"For your save{ctx}, -25% Empire Size from colonies scales better the wider you expand (typically worth taking at 5+ colonies)."

    if key == "technological_ascendancy":
        tot_sci = sum(v for k in ("physics", "society", "engineering") if (v := _num(research.get(k))) is not None)
        sci_txt = f"At your saved research output (~{tot_sci:.0f}/mo), it" if tot_sci > 0 else "It"
        return f"{sci_txt} shines when chasing rare ship, megastructure, or strategic techs and steering branch priority with Research Focus."

    if key == "grasp_the_void":
        sb_used = _num(player.get("starbase_used"))
        sb_cap = _num(player.get("starbase_capacity"))
        if sb_used is not None and sb_cap is not None:
            return f"Your save is at {sb_used:g}/{sb_cap:g} starbases — +5 Starbase Capacity immediately removes starbase-cap pressure or funds 5 more Anchorage/Hydroponics starbases."
        return ASCENSION_PERKS[key]["role"]

    if key == "galactic_force_projection":
        nav_used = _num(player.get("naval_used"))
        nav_cap = _num(player.get("naval_capacity"))
        if nav_used is not None:
            cap_str = f"/{nav_cap:g}" if nav_cap is not None else ""
            return f"Saved naval usage is {nav_used:g}{cap_str} — +150 Naval Cap and +2 Power Projection Influence give a sharp military and Influence spike."
        return ASCENSION_PERKS[key]["role"]

    if key == "arcology_project":
        if is_nomad:
            return "Eligibility note: Nomadic empires cannot take Arcology Project."
        if is_gestalt:
            return "Eligibility note: Only Rogue Servitors among Gestalt empires can take Arcology Project; Hive/Machine empires use Hive Worlds or Machine Worlds."
        return ASCENSION_PERKS[key]["role"]

    if key == "galactic_wonders" and is_nomad:
        return "Eligibility note: Nomadic empires cannot take Galactic Wonders."

    return ASCENSION_PERKS[key]["role"]


def _format_single_tp(kind: str, key: str, snapshot: dict, summary: dict, raw_text: str) -> str:
    lowered = raw_text.casefold()
    bullets: list[tuple[str, str]] = []
    if kind == "tradition":
        item = TRADITIONS[key]
        mislabel = any(w in lowered for w in ("perk", "perks")) and "tradition" not in lowered
        title = (f"{item['name']} is a Tradition tree (not an Ascension Perk)"
                 if mislabel else f"{item['name']} (Tradition Tree)")
        st = summary["trees"].get(key)
        if st and st["finished"]:
            bullets.append(("Your save", f"Already finished {item['name']} ({summary['tree_count']}/7 Tradition slots used)."))
        elif st and st["adopted"]:
            bullets.append(("Your save", f"Adopted {item['name']} ({st['picks']}/5 picks; {summary['tree_count']}/7 Tradition slots used)."))
        elif summary["tree_count"] > 0:
            started = ", ".join(TRADITIONS[k]["name"] for k in summary["trees"] if k in TRADITIONS)
            bullets.append(("Your save", f"Not adopted yet ({summary['tree_count']}/7 Tradition slots used: {started})."))
        else:
            bullets.append(("Your save", "No adopted Tradition trees are recorded in this save yet."))
        if _is_dlc_missing(snapshot, item.get("dlc")):
            bullets.append(("DLC note", f"{item['dlc']} is not listed in this save's active DLCs."))
        bullets.extend([
            ("Adopt (4.6)", item["adopt"] + "."),
            ("Key picks", item["picks"] + "."),
            ("Finisher", item["finish"] + "."),
            ("Fit for your save", _tradition_fit_note(key, snapshot, summary)),
        ])
    else:
        item = ASCENSION_PERKS[key]
        mislabel = "tradition" in lowered and not any(w in lowered for w in ("perk", "perks", "ascension"))
        title = (f"{item['name']} is an Ascension Perk (unlocked by finishing a Tradition tree)"
                 if mislabel else f"{item['name']} (Ascension Perk)")
        if key in summary["perk_keys"]:
            bullets.append(("Your save", f"You already have {item['name']}."))
        elif summary["perk_names"]:
            bullets.append(("Your save", f"Not taken yet (current perks: {', '.join(summary['perk_names'][:4])})."))
        else:
            bullets.append(("Your save", "No Ascension Perks are recorded in this save yet."))
        if _is_dlc_missing(snapshot, item.get("dlc")):
            bullets.append(("DLC note", f"{item['dlc']} is not listed in this save's active DLCs."))
        bullets.extend([
            ("4.6 effect", item["effects"] + "."),
            ("Fit for your save", _perk_fit_note(key, snapshot)),
        ])
    return format_card(title, bullets, "Verify exact prerequisites in your Traditions & Relics screen.")


def _pop_growth_tech_answer(snapshot: dict) -> str:
    """Recommend verified Stellaris 4.6 pop-growth technologies matched against the save's tech state."""
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    tech = snapshot.get("technology") or {}
    researched = set((tech.get("researched") or {}).keys())
    branches = tech.get("branches") or {}
    visible_opts = {
        tid for b in branches.values() if isinstance(b, dict)
        for tid in (b.get("alternative_ids") or [])
    }

    if profile.get("is_machine"):
        chain = [
            ("tech_assembly_pattern", "Assembly Patterns (Engineering T2 — +15% build/assembly scaling)"),
            ("tech_robot_assembly_complex", "Robot Assembly Complex (Engineering T4 — upgraded replicators)"),
        ]
        role_note = "Machine empires grow primarily via Machine Assembly Plants (Replicators) on every colony."
    elif profile.get("is_hive"):
        chain = [
            ("tech_genome_mapping", "Genome Mapping (Society T1 — +10% Pop Growth Speed)"),
            ("tech_cloning", "Cloning (Society T2 — unlocks Clone Vats for +3 organic assembly)"),
            ("tech_gene_tailoring", "Gene Tailoring (Society T3 — add Rapid Breeders / Budding traits)"),
            ("tech_vitality_boosters", "Vitality Boosters (Society T2 — +lifespan & organic durability)"),
        ]
        role_note = "Hive Minds combine Spawning Pools on every colony with Clone Vats and Society growth techs."
    else:
        chain = [
            ("tech_robotic_workers", "Robotic Workers (Engineering T1 — unlocks Robot Assembly Plants: #1 early parallel pop multiplier!)"),
            ("tech_genome_mapping", "Genome Mapping (Society T1 — +10% Pop Growth Speed)"),
            ("tech_frontier_health", "Frontier Health (Society T1 — unlocks Gene Clinics for harsh/mature worlds)"),
            ("tech_cloning", "Cloning (Society T2 — unlocks Clone Vats for +3 organic Pop Assembly)"),
            ("tech_droid_workers", "Droids (Engineering T2 — Robots can work Specialist jobs)"),
            ("tech_frontier_hospital", "Frontier Hospital (Society T2 — Cyto-Revitalization Centers)"),
            ("tech_gene_tailoring", "Gene Tailoring (Society T3 — gene-mod Rapid Breeders / climate preference)"),
        ]
        role_note = "Individualists grow fastest by running parallel Robot Assembly + Organic Growth while keeping Free Housing high for Logistic Growth."

    done = [desc.split(" (")[0] for tid, desc in chain if tid in researched]
    on_cards = [desc for tid, desc in chain if tid in visible_opts and tid not in researched]
    next_up = [desc for tid, desc in chain if tid not in researched and tid not in visible_opts]

    bullets: list[tuple[str, str]] = [("Core principle", role_note)]
    if done:
        bullets.append(("Already researched", ", ".join(done) + "."))
    if on_cards:
        bullets.append(("Pick on your cards NOW", " · ".join(on_cards[:2])))
    if next_up:
        bullets.append(("Next priority targets", " → ".join(next_up[:3])))
    bullets.append(("Colony buildings", "Use **Luxury Residences** (0 pops, boosts Logistic Growth housing) on young/workforce-starved worlds; add **Gene Clinics** on <75% Habitability or mature Assembly worlds."))
    bullets.append(("Wiki source", "https://stellaris.paradoxwikis.com/Population"))
    return format_card(
        "Best Technologies for Population Growth",
        bullets,
        "Ask 'luxury residence or gene clinic on <Colony>' for a colony-specific building verdict.",
    )


def _clinic_vs_residence_answer(snapshot: dict, planet: dict | None = None) -> str:
    """Compare Luxury Residences vs Gene Clinics (Medical Centers) for a specific colony or the whole empire."""
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    if planet:
        purpose = (planet.get("recommendation") or {}).get("purpose") or {}
        gt = purpose.get("growth_tip") or {}
        hab = purpose.get("habitability") or {}
        pops_str = _fmt_metric(planet.get("pops"), "g")
        housing_str = _fmt_metric(planet.get("free_housing"), "+.1f")
        amen_str = _fmt_metric(planet.get("free_amenities"), "+.1f")
        bullets = [
            ("Colony stats", f"{planet['name']}: {pops_str} pops, {housing_str} free housing, {amen_str} free amenities" + (f", {hab['note']}" if hab.get("note") else "") + "."),
            ("Best pick here", f"**{gt.get('building') or 'Luxury Residences'}** — {gt.get('why') or 'Boosts Housing & Amenities with 0 pop cost.'}"),
            ("Trade-off", gt.get("comparison") or "Luxury Residences cost 0 pops and immediately raise Logistic Growth capacity; Gene Clinics need 2 Medical Workers and shine on <75% Habitability or Assembly worlds."),
        ]
        return format_card(f"Luxury Residences vs Gene Clinics — {planet['name']}", bullets)

    bullets = [
        ("Luxury Residences (0 pops)", "Best on **young colonies (<15 pops)**, **workforce-starved colonies** (open jobs), or worlds with **<10 Free Housing** — raises Planetary Capacity (Logistic Pop Growth) +5 Amenities without pulling workers off Alloys/Tech."),
        ("Gene Clinics / Medical Centers (2–4 pops)", "Best on **low/moderate Habitability worlds (<75%)** with ≥15 pops (adds +2.5–5% Habitability across the whole colony!) OR **mature worlds (≥20 pops) stacked with Robot Assembly / Clone Vats**."),
        ("Rule of thumb", "On high-habitability (80%+) early colonies without Assembly, **Robot Assembly Plants** or **Luxury Residences** beat Gene Clinics (2 Medical Workers take ~40–60+ years to repay their pop cost)."),
    ]
    if planets:
        picks = []
        for p in planets[:4]:
            gt = ((p.get("recommendation") or {}).get("purpose") or {}).get("growth_tip") or {}
            if gt.get("building"):
                picks.append(f"{p['name']} → **{gt['building']}**")
        if picks:
            bullets.append(("Your colonies right now", " · ".join(picks)))
    return format_card("Luxury Residences vs Gene Clinics (Medical Centers)", bullets)


def _smart_designation_answer(planet: dict, snapshot: dict) -> str:
    """Explain the multi-factor Smart Colony Designation for a named colony."""
    purpose = (planet.get("recommendation") or {}).get("purpose") or {}
    hab = purpose.get("habitability") or {}
    gt = purpose.get("growth_tip") or {}
    reasons = purpose.get("reasons") or []
    mods = [m.replace("_", " ").title() for m in (planet.get("modifiers") or [])]
    bullets = [
        ("Current → Recommended", f"{purpose.get('current') or planet.get('designation') or 'Colony'} → **{purpose.get('recommended') or 'Specialize colony'}**"),
        ("Why this role", (" · ".join(reasons) if reasons else purpose.get("reason") or "Matches colony size and empire bottleneck.")),
    ]
    if mods:
        bullets.append(("Planet modifiers", ", ".join(mods)))
    if hab.get("note"):
        bullets.append(("Species & Habitability", hab["note"]))
    if gt.get("building"):
        bullets.append(("Growth building", f"**{gt['building']}** — {gt['why']}"))
    if purpose.get("trade_warning"):
        bullets.append(("Trade caution", purpose["trade_warning"]))
    bullets.append(("Wiki source", "https://stellaris.paradoxwikis.com/Designation"))
    return format_card(
        f"Smart Designation — {planet['name']}",
        bullets,
        f"Open Outliner → Planets → {planet['name']} → Surface (Z) to lock its manual Designation.",
    )


def _border_defense_answer(snapshot: dict) -> str:
    """Answer war border chokepoint and First Wall defense build questions from save border data."""
    bd = snapshot.get("border_defenses") or {}
    chokes = bd.get("chokepoints") or []
    sb_used = bd.get("starbase_used", (snapshot.get("player") or {}).get("starbase_used"))
    sb_cap = bd.get("starbase_capacity", (snapshot.get("player") or {}).get("starbase_capacity"))
    bullets: list[tuple[str, str]] = []

    if chokes:
        lines = []
        for c in chokes[:3]:
            enemies = ", ".join(e["name"] for e in (c.get("enemies") or [])) or "hostile border"
            tag = "ACTIVE WAR" if c.get("threat") == "war_front" else "Hostile border"
            col_txt = f" · Colony: **{c['fortress_colony']}** (Fortress World!)" if c.get("fortress_colony") else ""
            lines.append(f"**{c['system']}** ({tag} vs {enemies}; currently {c.get('starbase_level')}{col_txt})")
        bullets.append(("Priority First-Wall Chokepoints", " | ".join(lines)))
    else:
        bullets.append(("Border scan", bd.get("summary") or "No active war or hostile-border chokepoint was readable from this save — inspect single-hyperlane entries bordering rivals on the Galaxy Map."))

    cap_note = f" (Saved Starbases: {sb_used}/{sb_cap} — stay within cap to avoid +25% Energy upkeep penalty!)" if sb_cap else ""
    bullets.extend([
        ("1. Bastion Starbase", f"Upgrade frontline chokepoints to **Starhold / Star Fortress / Citadel** with **Hangar Bays + Missile Batteries**, **Target Uplink Computer** (+50% range), and **Communications Jammer** (-20% enemy speed & disengage).{cap_note}"),
        ("2. Defense Platforms", "Add **Hangar / Missile / Ion Cannon** Defense Platforms up to Bastion cap — but keep at least 60–70% of Alloys in **mobile fleets**, since platforms cannot relocate."),
        ("3. Fortress Worlds & Armies", "If a chokepoint system has a colony, build **Strongholds / Fortresses** (adds **FTL Inhibitor** blocking enemy advance, spawns **Defense Armies** automatically, AND adds Naval Cap!) + **Planetary Shield Generator** (-50% bombardment). Stage **Assault Armies** behind the front to capture enemy worlds."),
        ("4. Fleet Staging & Energy", "Park defensive fleets at a **Crew Quarters** starbase 1–2 jumps behind the wall to cut wartime Energy upkeep and reinforce immediately when the Bastion engages."),
        ("Wiki source", "https://stellaris.paradoxwikis.com/Starbase"),
    ])
    return format_card(
        "War Border Chokepoints & First Wall Defense",
        bullets,
        "Open the Fleet tab to review the full Border Chokepoints & First Wall panel.",
    )


def _tradition_perk_answer(context: QuestionContext, snapshot: dict) -> str:
    focus = context.focus or "general"
    if focus == "ascension_paths":
        return ascension_paths_answer(snapshot)
    summary = summarize_save_traditions(snapshot)

    if focus.startswith("tradition:"):
        key = focus.split(":", 1)[1]
        if key in TRADITIONS:
            return _format_single_tp("tradition", key, snapshot, summary, context.text)
    if focus.startswith("perk:"):
        key = focus.split(":", 1)[1]
        if key in ASCENSION_PERKS:
            return _format_single_tp("perk", key, snapshot, summary, context.text)
    if focus.startswith("compare:"):
        raw_pairs = focus.split(":", 1)[1].split(",")
        bullets: list[tuple[str, str]] = []
        names: list[str] = []
        for entry in raw_pairs[:2]:
            if ":" not in entry:
                continue
            kind, key = entry.split(":", 1)
            if kind == "tradition" and key in TRADITIONS:
                it = TRADITIONS[key]
                names.append(it["name"])
                bullets.append((f"{it['name']} (Tradition)", f"{it['role']} Key gains: {it['picks']}; Finisher: {it['finish']}."))
            elif kind == "perk" and key in ASCENSION_PERKS:
                it = ASCENSION_PERKS[key]
                names.append(it["name"])
                bullets.append((f"{it['name']} (Ascension Perk)", f"{it['effects']}. {it['role']}"))
        if bullets:
            status_notes = []
            for entry in raw_pairs[:2]:
                if ":" not in entry:
                    continue
                kind, key = entry.split(":", 1)
                if kind == "tradition" and key in summary["trees"] and key in TRADITIONS:
                    st = summary["trees"][key]
                    label = "finished" if st["finished"] else f"in progress ({st['picks']}/5)"
                    status_notes.append(f"{TRADITIONS[key]['name']} is already {label}")
                elif kind == "perk" and key in summary["perk_keys"] and key in ASCENSION_PERKS:
                    status_notes.append(f"you already have {ASCENSION_PERKS[key]['name']}")
            year = _save_year(snapshot)
            if status_notes:
                bullets.append(("Your save", "; ".join(status_notes) + " — finish an open tree for its finisher & Ascension Perk slot before splitting Unity."))
            elif year:
                bullets.append(("Verdict", f"At Year {year}, pick whichever solves your immediate bottleneck first."))
            title = " vs ".join(names) if len(names) == 2 else "Comparison"
            return format_card(title, bullets, "Confirm your current open slots in Traditions & Relics.")

    # Save-aware recommendations for early-game, tradition overview, or general perk questions.
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    net = player.get("net") or {}
    net_known = player.get("net_known") or {}
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict) and p.get("name")]
    year = _save_year(snapshot)
    colonies = _colony_count(player, planets)
    size = _num(player.get("empire_size"))
    is_megacorp = bool(profile.get("is_megacorp"))
    is_gestalt = bool(profile.get("is_gestalt"))
    is_nomad = bool(profile.get("is_nomad"))
    low_stab_pairs = [(s, p) for p in planets if (s := _num(p.get("stability"))) is not None and s < 40]
    low_stab = [p for _, p in sorted(low_stab_pairs, key=lambda item: item[0])]
    deficits = [r for r in ("energy", "minerals", "consumer_goods", "alloys")
                if net_known.get(r, True) is not False and (_num(net.get(r)) or 0) < 0]

    # Use the unified stage/profile/war-aware Traditions & Perks scorer.
    rec_guide = recommend_traditions_and_perks(snapshot)
    yr_prefix = f"Year {year}" if year else "this save"
    if summary["tree_count"] > 0 or summary["perk_names"]:
        tr_list = ", ".join(
            f"{TRADITIONS[k]['name']} ({'done' if st['finished'] else str(st['picks']) + '/5'})"
            for k, st in summary["trees"].items() if k in TRADITIONS
        ) or "none recorded"
        ap_list = ", ".join(summary["perk_names"]) if summary["perk_names"] else "none yet"
        saved_summary = f"{summary['tree_count']}/7 Tradition trees ({tr_list}); Ascension Perks: {ap_list}."
    else:
        saved_summary = "No adopted Tradition trees or Ascension Perks recorded yet (0/7 Tradition slots used)."

    if focus == "traditions_overview":
        top_t = rec_guide["recommended_traditions"]
        bullets = [("Saved progress", saved_summary)]
        if top_t:
            bullets.append(("Best next Tradition trees", "; ".join(f"**{t['name']}** [{t['tag']}] ({t['why'].rstrip('.')})" for t in top_t[:3]) + "."))
        else:
            bullets.append(("Next trees", "You already hold the core economic/research trees — look to your Ascension Path, Supremacy, or Harmony/Synchronicity."))
        if rec_guide.get("slot_warning"):
            bullets.append(("Slot rule", rec_guide["slot_warning"]))
        return format_card(
            f"Tradition Trees ({yr_prefix})",
            bullets,
            "Ask about any specific tree (e.g. 'benefit of Prosperity' or 'Discovery vs Prosperity') for full 4.6 effects.",
        )

    top_p = rec_guide["recommended_perks"]
    top_t = rec_guide["recommended_traditions"]
    stage_label = "War / Crisis Priority Perks" if rec_guide.get("war_or_crisis") else (
        "Best early-game Ascension Perks" if (focus == "early_game" or (year is not None and year < 2255) or len(summary["perk_names"]) <= 1)
        else "Strong Ascension Perks for your current stage"
    )
    bullets = [("Saved progress", saved_summary)]
    if top_p:
        bullets.append((stage_label, "; ".join(f"**{p['name']}** [{p['tag']}] ({p['why'].rstrip('.')})" for p in top_p[:4]) + "."))
    else:
        bullets.append((stage_label, "You already hold the core perks for this stage — consider Galactic Wonders, Master Builders, or your Ascension Path."))
    if top_t:
        bullets.append(("Top Tradition picks", "; ".join(f"**{t['name']}** ({t['why'].rstrip('.')})" for t in top_t[:2]) + "."))
    if rec_guide.get("slot_warning"):
        bullets.append(("Slot rule", rec_guide["slot_warning"]))
    return format_card(
        f"Ascension Perks & Traditions ({yr_prefix})",
        bullets,
        "Ask about any specific tree or perk (e.g. 'benefit of Prosperity' or 'One Vision') for exact 4.6 bonuses.",
    )


def _benchmark_answer(snapshot: dict) -> str:
    from .strategy import build_campaign_benchmark

    bench = build_campaign_benchmark(snapshot)
    year = bench.get("year")
    year_str = f"Year {year}" if year else "this save"
    bullets: list[tuple[str, str]] = []
    for m in bench.get("metrics") or []:
        cur = f"{m['current']:,.1f}{m['unit']}" if isinstance(m["current"], (int, float)) else "unknown"
        bullets.append((m["label"], f"{cur} (1x target {m['target_low']:,}–{m['target_high']:,}{m['unit']}, {m['status'].replace('_', ' ')})"))
    warn_checks = [c["detail"] for c in (bench.get("checks") or []) if not c.get("ok")]
    bullets.append((
        "Readiness",
        ("Priority fixes first: " + " ".join(warn_checks)) if warn_checks else "Core readiness checks (economy flow, stability, starbase cap) look healthy.",
    ))
    nxt = bench.get("next")
    if nxt:
        bullets.append((f"Next milestone (Year {nxt['year']})", nxt["focus"]))
    cp_label = (f"building toward Year {bench['current_year']}"
                if bench.get("before_first") else f"checkpoint Year {bench['current_year']}")
    return format_card(
        f"Stage {bench['stage']} ({bench['stage_name']}) at {year_str} — {cp_label}",
        bullets,
        bench["caveat"],
    )


def chat_wiki_meta(question: str, snapshot: dict | None = None) -> dict | None:
    """Return lightweight Wiki Knowledge Graph metadata when a chat question references a known concept."""
    concept = lookup_concept(question, snapshot)
    if not concept:
        return None
    return {
        "id": concept["id"],
        "title": concept["title"],
        "category": concept["category"],
        "wiki_url": concept["wiki_url"],
    }


def answer_question(question: str, snapshot: dict, advice: dict | None = None) -> str:
    context = classify_question(question, snapshot)
    if not context.text:
        return "Type a question about your campaign or a Stellaris mechanic."
    if is_definitional_query(context.text) and (context.topic == "unknown" or (context.topic == "planet" and not context.focus)):
        planet_name_norm = " ".join(str((context.planet or {}).get("name") or "").casefold().split())
        cleaned_query = strip_query_wrappers(context.text, snapshot)
        if not (context.planet and planet_name_norm and cleaned_query == planet_name_norm):
            wiki_hit = answer_wiki_concept(context.text, snapshot)
            if wiki_hit and (context.topic == "unknown" or wiki_hit["concept_id"] not in (
                "planetary_management", "celestial_body", "colonization", "stability",
                "amenities", "crime", "districts", "jobs", "designation",
            )):
                return wiki_hit["answer"]
    problem = _named_problem(context)
    if problem:
        return problem
    if context.topic == "mod_question":
        return mod_question_answer(snapshot)
    if context.topic == "bug_report":
        return bug_report_answer(snapshot)
    if context.topic == "patch_notes":
        return patch_notes_answer(snapshot)
    if context.topic == "criminal_branch":
        return criminal_branch_answer(snapshot)
    if context.topic == "slavery_purge":
        return slavery_purge_answer(snapshot)
    if context.topic == "fallen_empire":
        return fallen_empire_answer(snapshot, context.text)
    if context.topic == "leviathans":
        return leviathans_answer(snapshot)
    if context.topic == "planet_classes":
        return planet_classes_answer(snapshot, context.text)
    if context.topic == "empire_size":
        return empire_size_answer(snapshot)
    if context.topic == "edicts":
        return edicts_answer(snapshot)
    if context.topic == "exploration":
        if context.focus == "relic_opportunities":
            return answer_relic_opportunities(snapshot, context.text)
        return exploration_answer(context.focus, snapshot)
    if context.topic == "diplomacy_gc":
        return diplomacy_gc_answer(context.focus or "relations", snapshot)
    if context.topic == "roleplay":
        return ai_personalities_roleplay_answer(context.focus or "roleplay_starters", snapshot)
    if context.topic == "espionage":
        return _espionage_answer(context, snapshot)
    if context.topic == "ideologies":
        return _ideologies_answer(snapshot)
    if context.topic == "nomads":
        return _nomads_answer(snapshot)
    if context.topic == "trade_storage":
        return _trade_storage_answer(snapshot)
    if context.topic == "dangerous_tech":
        return _guide_steps("dangerous_tech", snapshot, lead="Dangerous (Red) Technologies")
    if context.topic == "ascension_perks":
        return _tradition_perk_answer(context, snapshot)
    if context.topic == "automation":
        return _guide_steps("automation", snapshot, lead="Planetary Automation & Automation Buildings")
    if context.topic == "benchmark":
        return _benchmark_answer(snapshot)
    if context.topic == "crisis":
        return _crisis_answer(context, snapshot)
    if context.topic == "council":
        return _council_answer(snapshot)
    if context.topic == "leaders":
        return _leaders_answer(snapshot)
    if context.topic == "subjects":
        return _subjects_answer(snapshot)
    if context.topic == "megastructures":
        if context.focus == "relays_gateways":
            return relays_gateways_answer(snapshot)
        return _megastructures_answer(snapshot)
    if context.topic == "government":
        if context.focus == "planetary_ascension":
            return planetary_ascension_answer(snapshot)
        return _government_answer(snapshot)
    if context.topic == "policy":
        return _policy_answer(context, snapshot)
    if context.topic == "population":
        if context.focus == "clinic_vs_residence":
            return _clinic_vs_residence_answer(snapshot, context.planet)
        if context.focus == "pop_tech":
            return _pop_growth_tech_answer(snapshot)
        if context.focus in ("resettlement", "pop_assembly", "pop_not_growing"):
            return population_detail_answer(context.focus, snapshot, context.planet)
        return _population_answer(context, snapshot)
    if context.topic == "planet" and context.planet and context.focus == "revolt":
        return _revolt_answer(context.planet, snapshot)
    if context.topic == "planet" and context.planet and context.focus == "crime":
        return colony_topic_answer("crime", snapshot, context.planet)
    if context.topic == "planet" and context.planet and context.focus == "specialization":
        return _smart_designation_answer(context.planet, snapshot)
    if context.topic == "planet" and context.planet:
        return planet_answer(context.planet["name"], snapshot)
    if context.topic == "planet":
        return _general_planet_answer(context, snapshot)
    if context.topic == "technology":
        return tech_answer(snapshot, context)
    if context.topic == "ships":
        if context.focus == "border_defense":
            return _border_defense_answer(snapshot)
        return ship_answer(snapshot, context)
    if context.topic == "economy" and context.planet:
        return _planet_economy_answer(context.planet, snapshot)
    if context.topic == "economy":
        return economy_answer(snapshot, context)
    if context.topic in ("threat", "contact"):
        return threat_answer(snapshot)
    if context.topic == "war":
        if context.focus == "border_defense":
            return _border_defense_answer(snapshot)
        if context.focus in ("ground_combat", "claims_wargoals", "war_exhaustion", "avoid_war", "war_tactics"):
            return war_detail_answer(context.focus, snapshot)
        return ("Check visible fleet strength, allies, war goals, border position, reinforcements "
                "and the target's treaties in game. Hidden foreign power in a save and a friendly "
                "opinion cannot establish that an attack is safe.")
    if context.topic == "next_move":
        goals = (advice or {}).get("goals", [])
        if goals:
            return "Your clearest next move is: " + goals[0]["title"] + ". " + goals[0]["detail"]
        return "This selected save has no verified next move yet. Check the Main page after the next autosave."
    wiki_fallback = answer_wiki_concept(context.text, snapshot)
    if wiki_fallback:
        return wiki_fallback["answer"]
    return ("I do not have a reliable answer to that question yet. Ask about a named colony, "
            "your economy, benchmark, research, ships, crises, diplomacy, spying, or any Stellaris term; I will say when a detail is unknown.")
