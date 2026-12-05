"""Stellaris 4.6 Wiki Knowledge Base & Interactive Concept Interaction Graph.

Loads the bundled partial-updatable `wiki_knowledge_graph.json` grounded in
`https://stellaris.paradoxwikis.com/` Game Concepts (all 13 categories),
resolves exact + fuzzy concept lookups for Campaign Guide chat, enriches
answers with spoiler-safe player save context, and serves the interactive
Concept Graph payload for both Desktop and Web modes.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import json
from pathlib import Path
import re

from .guide_topics import format_card
from .question_context import _damerau_distance
from .ui_menus import resolve_menu_path

WIKI_GRAPH_FILE = Path(__file__).with_name("wiki_knowledge_graph.json")
WIKI_URL_PREFIX = "https://stellaris.paradoxwikis.com/"

_OPPOSING_ETHICS: dict[str, str] = {
    "xenophobe": "xenophile",
    "xenophile": "xenophobe",
    "spiritualist": "materialist",
    "materialist": "spiritualist",
    "militarist": "pacifist",
    "pacifist": "militarist",
    "egalitarian": "authoritarian",
    "authoritarian": "egalitarian",
}

_ETHIC_CONCEPT_IDS = frozenset((*_OPPOSING_ETHICS.keys(), "gestalt_consciousness"))

_DEFINITIONAL_START_RE = re.compile(
    r"^\s*(?:"
    r"what\s+(?:is|are|'s)\b|"
    r"whats\s+|"
    r"what\s+does\b|"
    r"explain\b|"
    r"define\b|"
    r"definition\s+of\b|"
    r"meaning\s+of\b|"
    r"tell\s+me\s+about\b|"
    r"wiki\s+|"
    r"rise\s+of\b"
    r")",
    re.I,
)

_SAVE_POSSESSIVE_RE = re.compile(
    r"\b(?:my|our|wrong|should\s+i|next\s+move|next\s+moves|best|increase|improve|fix|boost|"
    r"which\s+(?:colony|planet|branch|tech|technology|ship|tradition|policy)|"
    r"how\s+am\s+i|am\s+i\s+(?:on\s+track|behind|ahead))\b",
    re.I,
)

_STRIP_PREFIX_RE = re.compile(
    r"^(?:what\s+(?:is|are|does)|whats|explain|define|definition\s+of|meaning\s+of|"
    r"tell\s+me\s+about|how\s+(?:does|do)|wiki|rise\s+of)\s+",
    re.I,
)

_STRIP_SUFFIX_RE = re.compile(
    r"\s+(?:mean|means|meaning|work|works|do|does|in\s+stellaris|stellaris|wiki)$",
    re.I,
)

_ARTICLE_PREFIX_RE = re.compile(r"^(?:a|an|the)\s+", re.I)


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_UNSAFE_URL_RE = re.compile(r"[\x00-\x20\x7f<>\"'`\\]")
_SLASH_ASK_RE = re.compile(r"^\s*/ask\b\s*", re.I)


def _safe_hex_color(value: object, fallback: str = "#58ded7") -> str:
    if isinstance(value, str) and _HEX_COLOR_RE.fullmatch(value.strip()):
        return value.strip()
    return fallback


def is_valid_wiki_url(url: object) -> bool:
    """Strictly allow only https://stellaris.paradoxwikis.com/ URLs with no unsafe or control chars."""
    if not isinstance(url, str) or not url.startswith(WIKI_URL_PREFIX):
        return False
    if len(url) <= len(WIKI_URL_PREFIX) or len(url) > 240:
        return False
    return not _UNSAFE_URL_RE.search(url)


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").casefold()))


@lru_cache(maxsize=2)
def load_wiki_graph(path: Path = WIKI_GRAPH_FILE) -> dict:
    """Load and validate the bundled Wiki Knowledge Graph JSON."""
    empty = {"schema": 1, "baseline_release": "4.6", "source_base": WIKI_URL_PREFIX, "categories": [], "edge_types": {}, "concepts": [], "by_id": {}}
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return empty
    if not isinstance(raw, dict):
        return empty

    raw_cats = raw.get("categories")
    categories: list[dict] = []
    seen_cats: set[str] = set()
    if isinstance(raw_cats, list):
        for c in raw_cats:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or "").strip()
            label = str(c.get("label") or "").strip()
            if not cid or not label or cid in seen_cats:
                continue
            seen_cats.add(cid)
            categories.append({
                "id": cid,
                "label": label,
                "color": _safe_hex_color(c.get("color")),
            })
    cat_ids = {c["id"] for c in categories}

    raw_edge_types = raw.get("edge_types")
    edge_types: dict[str, dict] = {}
    if isinstance(raw_edge_types, dict):
        for k, v in raw_edge_types.items():
            if isinstance(k, str) and isinstance(v, dict):
                edge_types[k] = {
                    "label": str(v.get("label") or k).strip(),
                    "group": str(v.get("group") or "affects").strip(),
                    "color": _safe_hex_color(v.get("color")),
                }

    raw_concepts = raw.get("concepts")
    if not isinstance(raw_concepts, list):
        return {**empty, "categories": categories, "edge_types": edge_types}

    clean_concepts: list[dict] = []
    by_id: dict[str, dict] = {}
    raw_by_id: dict[str, dict] = {}
    for entry in raw_concepts:
        if not isinstance(entry, dict):
            continue
        cid = str(entry.get("id") or "").strip()
        title = str(entry.get("title") or "").strip()
        cat = str(entry.get("category") or "").strip()
        if not cid or not title or cat not in cat_ids or cid in by_id:
            continue
        raw_by_id.setdefault(cid, entry)
        wiki_url = entry.get("wiki_url") if is_valid_wiki_url(entry.get("wiki_url")) else f"{WIKI_URL_PREFIX}Stellaris_Wiki"
        raw_aliases = entry.get("aliases")
        aliases = [str(a).strip() for a in raw_aliases if isinstance(a, str) and a.strip()] if isinstance(raw_aliases, list) else []
        raw_mechanics = entry.get("mechanics")
        mechanics = [str(m).strip() for m in raw_mechanics if isinstance(m, str) and m.strip()] if isinstance(raw_mechanics, list) else []
        raw_dlc = entry.get("dlc")
        dlc = [str(d).strip() for d in raw_dlc if isinstance(d, str) and d.strip()] if isinstance(raw_dlc, list) else []
        item = {
            "id": cid,
            "title": title,
            "category": cat,
            "aliases": aliases,
            "wiki_url": wiki_url,
            "dlc": dlc,
            "summary": str(entry.get("summary") or "").strip(),
            "mechanics": mechanics,
            "in_game_menu": entry.get("in_game_menu") if isinstance(entry.get("in_game_menu"), str) else None,
            "in_game_action": str(entry.get("in_game_action") or "").strip(),
            "edges": [],
        }
        clean_concepts.append(item)
        by_id[cid] = item

    # Second pass: keep only valid directed edges (no dangling targets or self-loops).
    for item in clean_concepts:
        seen_edges: set[tuple[str, str]] = set()
        raw_edges = (raw_by_id.get(item["id"]) or {}).get("edges")
        if not isinstance(raw_edges, list):
            continue
        for edge in raw_edges:
            if not isinstance(edge, dict):
                continue
            target = str(edge.get("to") or "").strip()
            etype = str(edge.get("type") or "affects").strip()
            label = str(edge.get("label") or "").strip()
            if not target or target == item["id"] or target not in by_id:
                continue
            if edge_types and etype not in edge_types:
                etype = "affects"
            key = (target, etype)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            item["edges"].append({"to": target, "type": etype, "label": label})

    raw_schema = raw.get("schema")
    schema_num = raw_schema if isinstance(raw_schema, int) and not isinstance(raw_schema, bool) else 1
    return {
        "schema": schema_num,
        "baseline_release": str(raw.get("baseline_release") or "4.6"),
        "source_base": WIKI_URL_PREFIX,
        "categories": categories,
        "edge_types": edge_types,
        "concepts": clean_concepts,
        "by_id": by_id,
    }


@lru_cache(maxsize=2)
def _alias_index(path: Path = WIKI_GRAPH_FILE) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Build exact alias->id map and sorted phrase list (longest first) for fast lookup."""
    graph = load_wiki_graph(path)
    exact: dict[str, str] = {}
    phrases: list[tuple[str, str]] = []
    for node in graph["concepts"]:
        cid = node["id"]
        # Prefer explicit aliases first, then title, then id.
        candidates = [*node["aliases"], node["title"], cid.replace("_", " ")]
        # Also include title without parenthetical suffix, e.g., "Xenophobe (Xenophobia)" -> "xenophobe".
        paren_stripped = re.sub(r"\s*\([^)]*\)", "", node["title"]).strip()
        if paren_stripped:
            candidates.append(paren_stripped)
        for cand in candidates:
            key = _norm(cand)
            if not key or len(key) < 3:
                continue
            exact.setdefault(key, cid)
    phrases = sorted(exact.items(), key=lambda pair: (-len(pair[0]), pair[0]))
    return exact, phrases


def is_definitional_query(question: str) -> bool:
    """Return True when the user is explicitly asking to define/explain a Stellaris term or alert."""
    text = _SLASH_ASK_RE.sub("", str(question or "")).strip()
    if not text:
        return False
    if _SAVE_POSSESSIVE_RE.search(text):
        return False
    return bool(_DEFINITIONAL_START_RE.search(text) or re.search(r"\bgaining\s+traction\b", text, re.I))


def _strip_query_wrappers(question: str, planet_names: list[str] | None = None) -> tuple[str, bool]:
    text = _SLASH_ASK_RE.sub("", str(question or "")).strip().strip("?!. ")
    planet_stripped = False
    # Remove trailing "on <Planet Name>" if a known colony name is present.
    if planet_names:
        for pname in sorted(planet_names, key=len, reverse=True):
            if pname and len(pname) >= 3:
                replaced = re.sub(r"\s+(?:on|in|at)\s+" + re.escape(pname) + r"\b", "", text, flags=re.I)
                if replaced != text:
                    text = replaced
                    planet_stripped = True
    for _ in range(3):
        updated = _STRIP_PREFIX_RE.sub("", text).strip()
        updated = _ARTICLE_PREFIX_RE.sub("", updated).strip()
        updated = _STRIP_SUFFIX_RE.sub("", updated).strip()
        if updated == text:
            break
        text = updated
    return _norm(text), planet_stripped


def strip_query_wrappers(question: str, snapshot: dict | None = None) -> str:
    planet_names = [
        str(p.get("name") or "")
        for p in ((snapshot or {}).get("planets") or [])
        if isinstance(p, dict) and p.get("name")
    ]
    cleaned, _ = _strip_query_wrappers(question, planet_names)
    return cleaned


def lookup_concept(question: str, snapshot: dict | None = None, *, path: Path = WIKI_GRAPH_FILE) -> dict | None:
    """Resolve a user question or bare term to a Wiki Knowledge Graph concept node."""
    graph = load_wiki_graph(path)
    if not graph["concepts"]:
        return None
    exact, phrases = _alias_index(path)
    planet_names = [
        str(p.get("name") or "")
        for p in ((snapshot or {}).get("planets") or [])
        if isinstance(p, dict) and p.get("name")
    ]
    stripped_raw = _SLASH_ASK_RE.sub("", str(question or "")).strip()
    cleaned, planet_stripped = _strip_query_wrappers(stripped_raw, planet_names)
    raw_norm = _norm(stripped_raw)
    if not cleaned and not raw_norm:
        return None

    # When a known colony name was stripped (e.g. "what is happening on Sanctuary"),
    # do NOT fall back to raw_norm or the colony name itself could hijack to a Wiki term.
    probes = (cleaned,) if planet_stripped else (cleaned, raw_norm)

    # 1. Exact normalized match on stripped query or raw query.
    for probe in probes:
        if probe and probe in exact:
            return graph["by_id"][exact[probe]]

    # 2. Longest phrase boundary match inside probes.
    for probe in probes:
        if not probe:
            continue
        padded = f" {probe} "
        for alias, cid in phrases:
            if len(alias) < 4 and alias != probe:
                continue
            if f" {alias} " in padded:
                return graph["by_id"][cid]

    # 3. Bounded typo tolerance on short cleaned queries (e.g. "xenofobia", "archeological site").
    if cleaned and 5 <= len(cleaned) <= 28:
        max_edits = 1 if len(cleaned) <= 7 else 2
        best_cid = None
        best_dist = max_edits + 1
        best_ratio = 0.0
        for alias, cid in phrases:
            if abs(len(cleaned) - len(alias)) > max_edits:
                continue
            if cleaned[0] != alias[0] and not (len(cleaned) >= 2 and len(alias) >= 2 and cleaned[0] == alias[1] and cleaned[1] == alias[0]):
                continue
            dist = _damerau_distance(cleaned, alias, max_edits)
            if dist > max_edits:
                continue
            ratio = SequenceMatcher(None, cleaned, alias).ratio()
            if ratio < 0.80:
                continue
            if dist < best_dist or (dist == best_dist and ratio > best_ratio):
                best_dist = dist
                best_ratio = ratio
                best_cid = cid
        if best_cid:
            return graph["by_id"][best_cid]

    return None


def _pretty_ethic(raw: str) -> str:
    return str(raw or "").removeprefix("ethic_").replace("_", " ").title()


def _base_ethic(raw: str) -> str:
    return str(raw or "").removeprefix("ethic_").removeprefix("fanatic_").casefold()


def _mentioned_planet(question: str, snapshot: dict | None) -> dict | None:
    if not question or not isinstance(snapshot, dict):
        return None
    norm_q = f" {_norm(question)} "
    matches = []
    for planet in (snapshot.get("planets") or []):
        if not isinstance(planet, dict) or not planet.get("name"):
            continue
        pname = _norm(planet["name"])
        if pname and f" {pname} " in norm_q:
            matches.append((len(pname), planet))
    if not matches:
        return None
    matches.sort(key=lambda item: -item[0])
    return matches[0][1]


def build_save_context(concept: dict, snapshot: dict | None, question: str = "") -> str | None:
    """Build spoiler-safe player-specific context connecting a Wiki concept to the loaded save."""
    if not isinstance(snapshot, dict) or not isinstance(concept, dict):
        return None
    cid = concept.get("id", "")
    player = snapshot.get("player") or {}
    profile = player.get("profile") or {}
    planets = [p for p in (snapshot.get("planets") or []) if isinstance(p, dict)]
    dlc_summary = (snapshot.get("campaign") or {}).get("dlc_summary") or {}
    active_ids = set(dlc_summary.get("active_ids") or [])
    dlc_known = bool(dlc_summary.get("known"))
    empire_name = str(snapshot.get("empire") or "Your empire")

    parts: list[str] = []

    # Ethics & Ethics Attraction context (strictly from player.profile.ethics).
    if cid in _ETHIC_CONCEPT_IDS or cid in ("ethics", "ethics_attraction", "factions"):
        raw_ethics = [str(e) for e in (profile.get("ethics") or []) if isinstance(e, str)]
        pretty = [_pretty_ethic(e) for e in raw_ethics]
        bases = {_base_ethic(e) for e in raw_ethics}
        if pretty:
            eth_str = ", ".join(pretty)
            if cid in _OPPOSING_ETHICS:
                opp = _OPPOSING_ETHICS[cid]
                if cid in bases:
                    parts.append(f"{empire_name} already governs with {eth_str}, so {concept['title']} aligns with your state doctrine.")
                elif opp in bases:
                    parts.append(
                        f"{empire_name} governs with {eth_str} — rising {concept['title']} opposes your governing {opp.title()} ethic "
                        f"and can lower faction approval and colony Stability."
                    )
                else:
                    parts.append(f"{empire_name} governs with {eth_str}; monitor Factions (F3) if {concept['title']} pops grow.")
            elif cid == "gestalt_consciousness":
                if profile.get("is_gestalt"):
                    parts.append(f"{empire_name} is a Gestalt Consciousness (no standard political Factions or Consumer Goods).")
                else:
                    parts.append(f"{empire_name} is Individualist ({eth_str}), so you manage Happiness, Consumer Goods, and Factions.")
            else:
                parts.append(f"{empire_name}'s governing ethics are {eth_str}.")
        planet = _mentioned_planet(question, snapshot)
        if planet:
            stab = planet.get("stability")
            crime = planet.get("crime")
            amen = planet.get("free_amenities")
            bits = []
            if isinstance(stab, (int, float)):
                bits.append(f"Stability {stab:.0f}%")
            if isinstance(crime, (int, float)):
                bits.append(f"Crime {crime:.0f}%")
            if isinstance(amen, (int, float)):
                bits.append(f"Free Amenities {amen:+.1f}")
            if bits:
                parts.append(f"On {planet['name']}: {', '.join(bits)}.")

    # Ideology / Willpower context.
    elif cid == "ideology":
        ig = snapshot.get("ideology_guide") or {}
        if ig.get("enabled"):
            if ig.get("founded"):
                strength = ig.get("strength")
                s_txt = f" (Strength {strength:.0f})" if isinstance(strength, (int, float)) else ""
                parts.append(f"Willpower DLC is active and your {ig.get('term') or 'Ideology'} is founded{s_txt}. Open the Ideology tab for Tenets & Galactic Halls.")
            else:
                parts.append("Willpower DLC is active, and your Ideology is not founded yet. Open the Ideology tab to plan your ethic doctrine.")
        elif dlc_known:
            parts.append("Willpower DLC is not active in this save; Ideologies and Galactic Halls require Stellaris: Willpower (4.6).")

    # Core colony KPI context.
    elif cid in ("stability", "amenities", "crime", "planetary_management"):
        target_planet = _mentioned_planet(question, snapshot)
        if target_planet:
            stab = target_planet.get("stability")
            amen = target_planet.get("free_amenities")
            crime = target_planet.get("crime")
            parts.append(
                f"{target_planet['name']} is currently at Stability {stab:.0f}%, Free Amenities {amen:+.1f}, Crime {crime:.0f}%."
                if all(isinstance(v, (int, float)) for v in (stab, amen, crime))
                else f"Inspect {target_planet['name']} on the Colonies tab for live recommendations."
            )
        elif planets:
            if cid == "stability":
                low = [p for p in planets if isinstance(p.get("stability"), (int, float)) and p["stability"] < 50]
                if low:
                    worst = min(low, key=lambda p: p["stability"])
                    parts.append(f"{len(low)} colony/colonies below 50% Stability (lowest: {worst['name']} at {worst['stability']:.0f}%).")
                else:
                    parts.append(f"All {len(planets)} colonies are at ≥50% Stability.")
            elif cid == "amenities":
                neg = [p for p in planets if isinstance(p.get("free_amenities"), (int, float)) and p["free_amenities"] < 0]
                if neg:
                    worst = min(neg, key=lambda p: p["free_amenities"])
                    parts.append(f"{len(neg)} colony/colonies have negative Amenities (worst: {worst['name']} at {worst['free_amenities']:+.1f}).")
            elif cid == "crime":
                high = [p for p in planets if isinstance(p.get("crime"), (int, float)) and p["crime"] >= 30]
                if high:
                    worst = max(high, key=lambda p: p["crime"])
                    parts.append(f"{len(high)} colony/colonies at ≥30% Crime (highest: {worst['name']} at {worst['crime']:.0f}%).")

    elif cid == "empire_size":
        size = player.get("empire_size")
        if isinstance(size, (int, float)):
            if size > 100:
                parts.append(f"{empire_name} is at Empire Size {int(size)} (above the 100 threshold; keep scaling Tech & Unity worlds).")
            else:
                parts.append(f"{empire_name} is at Empire Size {int(size)} (no sprawl penalty yet).")

    elif cid in ("arkship", "waystation"):
        if profile.get("is_nomad"):
            parts.append(f"{empire_name} is running a Nomad Arkship campaign.")
        else:
            parts.append(f"{empire_name} is a settled empire (Arkships and Waystations apply to Nomad campaigns).")

    elif cid == "warfare":
        # Strictly player-visible wars only (against_player == True).
        active_wars = [
            c.get("name") for c in (snapshot.get("contacts") or [])
            if isinstance(c, dict) and any(isinstance(w, dict) and w.get("against_player") for w in (c.get("wars") or []))
        ]
        if active_wars:
            parts.append(f"You are currently at war with: {', '.join(str(n) for n in active_wars[:3] if n)}.")

    # DLC transparency check (only if not already mentioned).
    req_dlc = concept.get("dlc") or []
    if req_dlc and dlc_known and not any(d in active_ids for d in req_dlc) and cid != "ideology":
        dlc_names = ", ".join(d.replace("_", " ").title() for d in req_dlc)
        parts.append(f"Note: {dlc_names} is not listed as active in this save.")

    return " ".join(parts) if parts else None


def answer_wiki_concept(question: str, snapshot: dict | None = None, *, game_dir: str = "") -> dict | None:
    """Resolve a Stellaris concept from the Wiki Knowledge Graph and format a save-aware answer card."""
    concept = lookup_concept(question, snapshot)
    if not concept:
        return None
    graph = load_wiki_graph()
    by_id = graph["by_id"]

    bullets: list[tuple[str, str]] = [("Summary", concept["summary"])]
    for idx, mech in enumerate(concept.get("mechanics") or []):
        if idx >= 2:
            break
        bullets.append(("Mechanics" if idx == 0 else "Details", mech))

    save_ctx = build_save_context(concept, snapshot, question)
    if save_ctx:
        bullets.append(("Your save", save_ctx))

    # Top connected concepts (outgoing + incoming up to 4).
    neighbor_bits: list[str] = []
    seen_nb: set[str] = set()
    for edge in concept.get("edges") or []:
        target = by_id.get(edge["to"])
        if target and target["id"] not in seen_nb:
            seen_nb.add(target["id"])
            etype = edge["type"].replace("_", " ")
            neighbor_bits.append(f"{target['title']} ({etype})")
        if len(neighbor_bits) >= 4:
            break
    if neighbor_bits:
        bullets.append(("Connected concepts", " · ".join(neighbor_bits)))

    menu_id = concept.get("in_game_menu")
    action_text = concept.get("in_game_action") or ""
    if menu_id:
        resolved = resolve_menu_path(menu_id, game_dir=game_dir)
        path_str = resolved.get("ui_path")
        hk = resolved.get("hotkey")
        if path_str:
            hk_part = f" [{hk}]" if hk else ""
            bullets.append(("In-game", f"{path_str}{hk_part}. {action_text}".strip()))
        elif action_text:
            bullets.append(("In-game", action_text))
    elif action_text:
        bullets.append(("In-game", action_text))

    bullets.append(("Wiki source", concept["wiki_url"]))

    cat_label = next((c["label"] for c in graph["categories"] if c["id"] == concept["category"]), concept["category"].title())
    answer = format_card(
        f"{concept['title']} — {cat_label}",
        bullets,
        "Click 'Explore in Knowledge Graph' below to trace how this concept connects to other Stellaris systems.",
    )
    return {
        "concept_id": concept["id"],
        "title": concept["title"],
        "category": concept["category"],
        "wiki_url": concept["wiki_url"],
        "answer": answer,
    }


def get_wiki_graph_payload(snapshot: dict | None = None, *, game_dir: str = "") -> dict:
    """Return the validated Knowledge Graph catalog with resolved UI menu paths for the Codex UI."""
    graph = load_wiki_graph()
    concepts_out: list[dict] = []
    for node in graph["concepts"]:
        item = dict(node)
        menu_id = node.get("in_game_menu")
        if menu_id:
            resolved = resolve_menu_path(menu_id, game_dir=game_dir)
            item["ui_path"] = resolved.get("ui_path")
            item["hotkey"] = resolved.get("hotkey")
        else:
            item["ui_path"] = None
            item["hotkey"] = None
        concepts_out.append(item)

    return {
        "schema": graph["schema"],
        "baseline_release": graph["baseline_release"],
        "source_base": graph["source_base"],
        "categories": graph["categories"],
        "edge_types": graph["edge_types"],
        "concepts": concepts_out,
    }
