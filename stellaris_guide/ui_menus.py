"""Partially-updatable Stellaris UI Menu & Shortcut Knowledge Graph.

Single source of truth for in-game menu breadcrumbs and hotkeys. Resolves:
1. Bundled baseline graph (`ui_menus.json`),
2. Local Stellaris install `common/defines/*.txt` (`TOPBAR_BUTTONS_PRIORITY` +
   `TOPBAR_BUTTONS_SHORTCUTS`) when `game_dir` is provided,
3. Optional partial per-menu overrides (for patch tweaks or custom sidebar order).
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from .saves import block

MENUS_FILE = Path(__file__).with_name("ui_menus.json")
QUOTED_TOKENS = re.compile(r'"([^"\n]{0,64})"')
HOTKEY_TOKEN = re.compile(r"^(?:F(?:[1-9]|1[0-2])|[A-Z0-9]|Shift\+[A-Z0-9]|Ctrl\+[A-Z0-9])$", re.I)
MAX_DEFINE_FILES = 40
MAX_DEFINE_BYTES = 2_000_000
MAX_TOTAL_DEFINE_BYTES = 8_000_000


@lru_cache(maxsize=2)
def load_bundled_menus(path: Path = MENUS_FILE) -> dict[str, dict]:
    """Load the bundled UI menu graph safely."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        menus = data.get("menus") if isinstance(data, dict) else None
        return dict(menus) if isinstance(menus, dict) else {}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}


def _has_symlink_segment(root: Path, parts: tuple[str, ...]) -> bool:
    cur = root
    is_junction = getattr(os.path, "isjunction", lambda _p: False)
    for part in parts:
        cur = cur / part
        if cur.is_symlink() or is_junction(cur):
            return True
    return False


def _parse_defines_shortcuts(text: str) -> dict[str, str]:
    """Parse TOPBAR_BUTTONS_PRIORITY and TOPBAR_BUTTONS_SHORTCUTS from defines text."""
    cleaned = re.sub(r"(?m)#.*$", "", text)
    shortcuts_block = block(cleaned, "TOPBAR_BUTTONS_SHORTCUTS")
    priority_block = block(cleaned, "TOPBAR_BUTTONS_PRIORITY")
    if not shortcuts_block:
        return {}
    sc_tokens = QUOTED_TOKENS.findall(shortcuts_block)
    if not sc_tokens:
        return {}
    mapping: dict[str, str] = {}
    # Support both pair syntax ("contacts" "F1") and positional list paired with TOPBAR_BUTTONS_PRIORITY.
    if (len(sc_tokens) >= 2 and sc_tokens[0]
            and not HOTKEY_TOKEN.fullmatch(sc_tokens[0]) and HOTKEY_TOKEN.fullmatch(sc_tokens[1])):
        for i in range(0, len(sc_tokens) - 1, 2):
            btn, key = sc_tokens[i].casefold(), sc_tokens[i + 1].upper()
            if btn and HOTKEY_TOKEN.fullmatch(key):
                mapping[btn] = key
        return mapping
    pr_tokens = QUOTED_TOKENS.findall(priority_block) if priority_block else []
    for btn, key in zip(pr_tokens, sc_tokens):
        if btn and key and HOTKEY_TOKEN.fullmatch(key):
            mapping[btn.casefold()] = key.upper()
    return mapping


@lru_cache(maxsize=2)
def installed_sidebar_shortcuts(game_dir: str) -> dict[str, str]:
    """Read bounded local common/defines/*.txt to extract exact installed sidebar hotkeys."""
    if not game_dir or not isinstance(game_dir, str):
        return {}
    try:
        root = Path(game_dir).resolve()
    except (OSError, TypeError):
        return {}
    if not root.is_dir() or _has_symlink_segment(root, ("common", "defines")):
        return {}
    directory = root / "common" / "defines"
    try:
        resolved_dir = directory.resolve()
    except OSError:
        return {}
    if not resolved_dir.is_relative_to(root) or not resolved_dir.is_dir():
        return {}
    files = sorted(resolved_dir.glob("*.txt"))
    if len(files) > MAX_DEFINE_FILES:
        return {}
    merged: dict[str, str] = {}
    total = 0
    for path in files:
        try:
            if path.is_symlink():
                return {}
            resolved = path.resolve()
            if not resolved.is_relative_to(resolved_dir) or not resolved.is_file():
                return {}
            with resolved.open("rb") as handle:
                raw = handle.read(MAX_DEFINE_BYTES + 1)
            if len(raw) > MAX_DEFINE_BYTES:
                return {}
            total += len(raw)
            if total > MAX_TOTAL_DEFINE_BYTES:
                return {}
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            continue
        except OSError:
            return {}
        try:
            parsed = _parse_defines_shortcuts(text)
        except ValueError:
            continue
        merged.update(parsed)
    return merged


def load_menu_graph(game_dir: str = "", overrides: dict[str, dict] | None = None) -> dict[str, dict]:
    """Build effective menu graph: bundled baseline + local defines + partial overrides."""
    base = load_bundled_menus()
    local_keys = installed_sidebar_shortcuts(game_dir) if game_dir else {}
    graph: dict[str, dict] = {}
    for menu_id, node in base.items():
        item = dict(node)
        sidebar_id = item.get("sidebar_id")
        if sidebar_id and isinstance(sidebar_id, str) and sidebar_id.casefold() in local_keys:
            item["hotkey"] = local_keys[sidebar_id.casefold()]
            item["hotkey_source"] = "local_defines"
            # If defines assigns this item its own top-level sidebar hotkey, promote it cleanly.
            if item.get("parent") not in (None, "left_sidebar"):
                item["parent"] = "left_sidebar"
                item["subtab_key"] = None
        elif item.get("default_hotkey"):
            item["hotkey"] = item["default_hotkey"]
            item["hotkey_source"] = "default"
        else:
            item["hotkey"] = None
            item["hotkey_source"] = "none"
        graph[menu_id] = item
    if isinstance(overrides, dict):
        for menu_id, patch in overrides.items():
            if not isinstance(menu_id, str) or not isinstance(patch, dict) or menu_id not in graph:
                continue
            target = graph[menu_id]
            if "label" in patch and isinstance(patch["label"], str) and 1 <= len(patch["label"]) <= 80:
                target["label"] = patch["label"]
            if "parent" in patch:
                parent_val = patch["parent"]
                if parent_val is None or (isinstance(parent_val, str) and parent_val in graph and parent_val != menu_id):
                    target["parent"] = parent_val
            if "subtab_key" in patch and (patch["subtab_key"] is None or (isinstance(patch["subtab_key"], str) and HOTKEY_TOKEN.fullmatch(patch["subtab_key"]))):
                target["subtab_key"] = patch["subtab_key"].upper() if patch["subtab_key"] else None
            if "hotkey" in patch:
                val = patch["hotkey"]
                if val is None or val == "":
                    target["hotkey"] = None
                    target["hotkey_source"] = "override"
                elif isinstance(val, str) and HOTKEY_TOKEN.fullmatch(val):
                    target["hotkey"] = val.upper()
                    target["hotkey_source"] = "override"
    return graph


def resolve_menu_path(menu_id: str, *, target: str = "", planet: str = "",
                      game_dir: str = "", overrides: dict[str, dict] | None = None) -> dict:
    """Traverse parent edges from a menu node to build exact breadcrumb + honest hotkey badge."""
    graph = load_menu_graph(game_dir=game_dir, overrides=overrides)
    if not isinstance(menu_id, str) or menu_id not in graph:
        return {"ui_path": target or None, "hotkey": None, "hotkey_source": "none"}
    chain: list[dict] = []
    seen: set[str] = set()
    cur_id: object = menu_id
    while isinstance(cur_id, str) and cur_id in graph and cur_id not in seen:
        seen.add(cur_id)
        node = graph[cur_id]
        chain.append(node)
        cur_id = node.get("parent")
    chain.reverse()
    planet_label = planet or "target colony"
    segments: list[str] = []
    primary_hotkey = None
    primary_source = "none"
    subtab_key = None
    hint = None
    for node in chain:
        label = str(node.get("label") or "").replace("{planet}", planet_label)
        if node.get("hotkey"):
            primary_hotkey = node["hotkey"]
            primary_source = node.get("hotkey_source", "default")
            subtab_key = None
        if node.get("subtab_key"):
            subtab_key = node["subtab_key"]
            label = f"{label} ({subtab_key})"
        if node.get("hint"):
            hint = str(node["hint"]).replace("{planet}", planet_label)
        if label:
            segments.append(label)
    if target:
        segments.append(target)
    ui_path = " → ".join(segments) if segments else None
    if primary_hotkey:
        suffix = f" + {subtab_key}" if subtab_key and subtab_key != primary_hotkey else ""
        if primary_source in ("local_defines", "override"):
            hotkey_badge = f"{primary_hotkey}{suffix}"
        else:
            hotkey_badge = f"Default {primary_hotkey}{suffix} (sidebar)"
    elif hint:
        hotkey_badge = hint
    else:
        hotkey_badge = None
    return {
        "ui_path": ui_path,
        "hotkey": hotkey_badge,
        "hotkey_source": primary_source,
    }


def compose_menu_paths(menu_refs: list[str], *, planet: str = "", game_dir: str = "",
                       overrides: dict[str, dict] | None = None) -> dict:
    """Resolve multiple menu references into one clean combined path + hotkey summary."""
    paths: list[str] = []
    hotkeys: list[str] = []
    for ref in menu_refs:
        menu_id, _, target = str(ref).partition(":")
        resolved = resolve_menu_path(menu_id.strip(), target=target.strip(),
                                     planet=planet, game_dir=game_dir, overrides=overrides)
        if resolved["ui_path"] and resolved["ui_path"] not in paths:
            paths.append(resolved["ui_path"])
        if resolved["hotkey"] and resolved["hotkey"] not in hotkeys:
            hotkeys.append(resolved["hotkey"])
    return {
        "ui_path": " · ".join(paths) if paths else None,
        "hotkey": " / ".join(hotkeys[:2]) if hotkeys else None,
    }


def _has_parent_cycle(menus: dict[str, dict]) -> bool:
    for start in menus:
        seen: set[str] = set()
        cur: object = start
        while isinstance(cur, str) and cur in menus:
            if cur in seen:
                return True
            seen.add(cur)
            cur = menus[cur].get("parent")
    return False


def apply_partial_patch(updates: dict[str, dict], path: Path = MENUS_FILE) -> dict:
    """Apply a validated, atomic partial node-level update to ui_menus.json."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("Updates must be a non-empty mapping.")
    target_path = Path(path)
    if target_path.is_symlink():
        raise ValueError("Refusing to write through a symlinked menu file.")
    data = json.loads(target_path.read_text(encoding="utf-8"))
    menus = data.setdefault("menus", {})
    allowed = {"label", "parent", "sidebar_id", "default_hotkey", "subtab_key", "hotkey_fixed", "hint"}
    changed = []
    for menu_id, patch in updates.items():
        if not isinstance(menu_id, str) or not isinstance(patch, dict) or menu_id not in menus:
            raise ValueError(f"Unknown menu node: {menu_id}")
        invalid = set(patch) - allowed
        if invalid:
            raise ValueError(f"Unsupported menu fields for {menu_id}: {sorted(invalid)}")
        for field, value in patch.items():
            if field in ("default_hotkey", "subtab_key"):
                if value is not None:
                    if not isinstance(value, str) or not HOTKEY_TOKEN.fullmatch(value):
                        raise ValueError(f"Invalid hotkey value for {menu_id}.{field}: {value}")
                    value = value.upper()
            elif field == "parent":
                if value is not None:
                    if not isinstance(value, str) or value not in menus or value == menu_id:
                        raise ValueError(f"Invalid parent for {menu_id}: {value}")
            elif field == "sidebar_id":
                if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", value)):
                    raise ValueError(f"Invalid sidebar_id for {menu_id}: {value}")
            elif field in ("label", "hint"):
                if value is not None and (not isinstance(value, str) or not 1 <= len(value) <= 80):
                    raise ValueError(f"Invalid {field} for {menu_id}")
            elif field == "hotkey_fixed":
                if not isinstance(value, bool):
                    raise ValueError(f"hotkey_fixed must be boolean for {menu_id}")
            menus[menu_id][field] = value
        changed.append(menu_id)
    if _has_parent_cycle(menus):
        raise ValueError("Menu patch introduces a parent cycle.")
    tmp_path = target_path.with_name(target_path.name + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, target_path)
    load_bundled_menus.cache_clear()
    return {"updated": changed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect, sync, or partially patch Stellaris UI menu shortcuts.")
    parser.add_argument("--game-dir", help="Path to local Stellaris install to read common/defines/*.txt")
    parser.add_argument("--set", action="append", default=[], help="Partial update: menu_id.field=value (e.g. edicts.default_hotkey=F7)")
    parser.add_argument("--diff", action="store_true", help="Show differences between local defines and bundled ui_menus.json")
    args = parser.parse_args(argv)
    if args.set:
        updates: dict[str, dict] = {}
        for expr in args.set:
            lhs, sep, rhs = expr.partition("=")
            menu_id, dot, field = lhs.partition(".")
            if not sep or not dot:
                print(f"Invalid --set expression: {expr}")
                return 1
            if field == "hotkey_fixed":
                lowered = rhs.strip().lower()
                if lowered not in ("true", "false"):
                    print(f"Invalid boolean for {lhs}: {rhs}")
                    return 1
                val: object = lowered == "true"
            else:
                val = None if rhs.lower() in ("null", "none", "") else rhs
            updates.setdefault(menu_id, {})[field] = val
        print(json.dumps(apply_partial_patch(updates), indent=2))
        return 0
    if args.game_dir:
        local = installed_sidebar_shortcuts(args.game_dir)
        bundled = load_bundled_menus()
        if args.diff:
            diffs = []
            for menu_id, node in bundled.items():
                sid = (node.get("sidebar_id") or "").casefold()
                if sid and sid in local and local[sid] != node.get("default_hotkey"):
                    diffs.append({"menu_id": menu_id, "sidebar_id": sid,
                                  "bundled": node.get("default_hotkey"), "installed": local[sid]})
            print(json.dumps({"installed_shortcuts": local, "diffs": diffs}, indent=2))
        else:
            print(json.dumps(local, indent=2))
        return 0
    print(json.dumps(load_menu_graph(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
