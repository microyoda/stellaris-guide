"""Build the Option 1 100% client-side static web version into dist-web/.

Bundles the dashboard UI, pure-Python engine modules for Pyodide, and
precomputed instant demo snapshots so the site can be hosted on GitHub Pages
or Cloudflare Pages with zero server backend and zero save uploads.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stellaris_guide.web_bridge import generate_static_demo_bundle, web_wiki_graph

STATIC_DIR = ROOT / "static"
PKG_DIR = ROOT / "stellaris_guide"
OUT_DIR = ROOT / "dist-web"

WEB_PYTHON_FILES = (
    "__init__.py",
    "dlcs.py",
    "saves.py",
    "strategy.py",
    "playbooks.py",
    "playbooks.json",
    "guide_knowledge.py",
    "guide_knowledge.json",
    "traditions_data.py",
    "question_context.py",
    "guide_topics.py",
    "advice.py",
    "ui_menus.py",
    "ui_menus.json",
    "game_rules.py",
    "game_rules.json",
    "tech_paths.py",
    "tech_paths.json",
    "willpower_ideology.py",
    "willpower_ideology.json",
    "wiki_knowledge.py",
    "wiki_knowledge_graph.json",
    "relic_guide.py",
    "relic_guide.json",
    "tech_graph.json",
    "web_bridge.py",
)


def _compute_build_id() -> str:
    """Deterministic short content hash across bundled web assets and Python modules."""
    digest = hashlib.sha256()
    for path in sorted(STATIC_DIR.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(STATIC_DIR).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    for name in WEB_PYTHON_FILES:
        src = PKG_DIR / name
        if src.is_file():
            digest.update(name.encode("utf-8"))
            digest.update(src.read_bytes())
    return digest.hexdigest()[:10]


def _rewrite_index_for_web(html: str, build_id: str = "") -> str:
    """Make asset paths relative for subpath hosting (e.g. GitHub Pages) and inject web runtime."""
    rewritten = (
        html.replace('href="/', 'href="./')
            .replace('src="/', 'src="./')
            .replace(
                '<link rel="stylesheet" href="./fleet.css">',
                '<link rel="stylesheet" href="./fleet.css">\n  <link rel="stylesheet" href="./web.css">',
            )
            .replace(
                '<script src="./art.js"></script>',
                '<script src="./dds-art.js"></script>\n  <script src="./web-runtime.js"></script>\n  <script src="./art.js"></script>',
            )
    )
    if build_id:
        rewritten = rewritten.replace(
            "</head>",
            f'  <meta name="stellaris-web-build" content="{build_id}">\n</head>',
            1,
        )
        rewritten = re.sub(
            r'((?:href|src)="\./[^"?]+\.(?:js|css))"',
            rf'\1?v={build_id}"',
            rewritten,
        )
    return rewritten


def build_web(output_dir: Path = OUT_DIR) -> Path:
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    build_id = _compute_build_id()

    # Copy static assets.
    for item in STATIC_DIR.iterdir():
        target = output_dir / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        elif item.name == "index.html":
            target.write_text(_rewrite_index_for_web(item.read_text(encoding="utf-8"), build_id), encoding="utf-8")
        else:
            shutil.copy2(item, target)

    # Copy pure-Python core modules only (never Win32 capture/tray/route_window/server).
    py_out = output_dir / "py" / "stellaris_guide"
    py_out.mkdir(parents=True, exist_ok=True)
    for name in WEB_PYTHON_FILES:
        src = PKG_DIR / name
        if not src.is_file():
            raise FileNotFoundError(f"Missing required web Python file: {src}")
        shutil.copy2(src, py_out / name)

    # Precompute instant demo snapshots and resolved Wiki Knowledge Graph (with ui_path/hotkey).
    bundle = generate_static_demo_bundle()
    (output_dir / "demo-snapshots.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "wiki-graph.json").write_text(
        json.dumps(web_wiki_graph(), ensure_ascii=False),
        encoding="utf-8",
    )

    # Ensure GitHub Pages serves dotfiles/subfolders cleanly.
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")
    return output_dir


if __name__ == "__main__":
    dest = build_web()
    print(f"Built static web companion into: {dest}")
