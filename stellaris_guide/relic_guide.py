"""Curated Stellaris 4.6 Relic, Excavation, Anomaly & Special Project Opportunity Advisor.

Matches spoiler-safe player-owned Relics and active player-owned Archaeological Sites
from `snapshot["discoveries"]` against the curated `relic_guide.json` catalog.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from .dlcs import has_dlc
from .guide_topics import format_card
from .wiki_knowledge import is_valid_wiki_url

RELIC_GUIDE_FILE = Path(__file__).with_name("relic_guide.json")


@lru_cache(maxsize=2)
def load_relic_guide(path: Path = RELIC_GUIDE_FILE) -> list[dict]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return []
    items = raw.get("relics") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    clean: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id") or not item.get("name"):
            continue
        url = item.get("wiki_url") if is_valid_wiki_url(item.get("wiki_url")) else "https://stellaris.paradoxwikis.com/Relics"
        clean.append({
            "id": str(item["id"]),
            "name": str(item["name"]),
            "aliases": [str(a).casefold() for a in (item.get("aliases") or []) if isinstance(a, str) and a.strip()],
            "tier": str(item.get("tier") or "A"),
            "category": str(item.get("category") or "Discovery"),
            "source_kind": str(item.get("source_kind") or "Discovery"),
            "site_types": [str(s) for s in (item.get("site_types") or []) if isinstance(s, str)],
            "trigger": str(item.get("trigger") or ""),
            "passive": str(item.get("passive") or ""),
            "triumph": str(item.get("triumph") or ""),
            "warning": str(item["warning"]) if isinstance(item.get("warning"), str) and item["warning"] else None,
            "dlc": [str(d) for d in (item.get("dlc") or []) if isinstance(d, str)],
            "wiki_url": url,
        })
    return clean


def answer_relic_opportunities(snapshot: dict, question: str = "") -> str:
    """Return save-aware Relic, Excavation & Anomaly guidance including warnings on active player sites."""
    catalog = load_relic_guide()
    by_id = {r["id"]: r for r in catalog}
    q_low = str(question or "").casefold()

    # Check if the player asked about a specific relic, alias, or dig site.
    for item in catalog:
        if (item["name"].casefold() in q_low
                or any(alias in q_low for alias in item.get("aliases") or ())
                or any(st.replace("site_", "").replace("_", " ") in q_low for st in item["site_types"])):
            bullets = [
                ("How to get it", f"{item['source_kind']} — {item['trigger']}"),
                ("Passive bonus", item["passive"]),
                ("Active Triumph", item["triumph"]),
            ]
            if item["warning"]:
                bullets.append(("Caution", item["warning"]))
            bullets.append(("Wiki source", item["wiki_url"]))
            return format_card(
                f"{item['name']} (Tier {item['tier']} · {item['category']})",
                bullets,
                "Track active Archaeological Sites and Relics in Left Sidebar → Discoveries.",
            )

    disc = (snapshot or {}).get("discoveries") or {}
    owned_ids = [str(r) for r in (disc.get("owned_relics") or [])]
    active_sites = [s for s in (disc.get("active_sites") or []) if isinstance(s, dict)]

    bullets: list[tuple[str, str]] = []
    if owned_ids:
        labels = [by_id[rid]["name"] if rid in by_id else rid.removeprefix("r_").replace("_", " ").title() for rid in owned_ids]
        bullets.append(("Your owned Relics", ", ".join(labels) + ". Check Discoveries → Relics to trigger a Triumph on cooldown."))
    else:
        bullets.append(("Your owned Relics", "None recorded yet — each Relic grants a permanent Passive plus a 10-year Triumph activation (Unity cost), while Minor Artifacts fuel Archaeo-Tech and Grand Archive exhibits."))

    if active_sites:
        site_notes: list[str] = []
        for site in active_sites[:3]:
            stype = str(site.get("type") or "").lower()
            matched = next((r for r in catalog if stype in r["site_types"]), None)
            note = f"{site.get('name') or stype} at {site.get('location') or 'owned space'} (Stage {site.get('stage', 0)})"
            if matched:
                note += f" → yields **{matched['name']}** ({matched['triumph'][:80]}…)"
                if matched["warning"]:
                    note += f" — {matched['warning']}"
            site_notes.append(note)
        bullets.append(("Active sites in your borders", " | ".join(site_notes)))

    # Filter top chaseable relics compatible with active DLCs and not yet owned.
    eligible = [
        r for r in catalog
        if r["id"] not in owned_ids
        and all(has_dlc(snapshot, d) is not False for d in r["dlc"])
    ]
    top_picks = [r for r in eligible if r["tier"] == "S"][:4] or eligible[:4]
    if top_picks:
        bullets.append((
            "Top Relic targets to watch for",
            " · ".join(f"**{r['name']}** ({r['source_kind']}: {r['triumph'].split('—')[0].strip()})" for r in top_picks),
        ))
    bullets.append((
        "Safety tip",
        "Always check **Kleptomaniac Rats** (*The Rubricator*) before finishing its last chapter — it spawns **Shard** (~30k–40k Dragon) over your Relic World!",
    ))
    bullets.append(("Wiki source", "https://stellaris.paradoxwikis.com/Relics"))
    return format_card(
        "High-Value Relics, Excavations & Anomalies",
        bullets,
        "Ask about any specific relic or site (e.g. 'Rubricator', 'Zarqlan', 'Cybrex War Forge', 'Last Baol') for exact triggers and warnings.",
    )
