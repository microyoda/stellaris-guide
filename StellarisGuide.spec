# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('static', 'static'), ('stellaris_guide/playbooks.json', 'stellaris_guide'), ('stellaris_guide/guide_knowledge.json', 'stellaris_guide'), ('stellaris_guide/game_rules.json', 'stellaris_guide'), ('stellaris_guide/ui_menus.json', 'stellaris_guide'), ('stellaris_guide/tech_paths.json', 'stellaris_guide'), ('stellaris_guide/willpower_ideology.json', 'stellaris_guide'), ('stellaris_guide/wiki_knowledge_graph.json', 'stellaris_guide'), ('stellaris_guide/relic_guide.json', 'stellaris_guide'), ('stellaris_guide/tech_graph.json', 'stellaris_guide')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='StellarisGuide',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['static/assets/stellaris-guide.ico'],
)
