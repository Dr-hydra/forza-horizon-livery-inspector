# -*- mode: python ; coding: utf-8 -*-
"""Build independent GUI and CLI applications."""

from pathlib import Path


repo_root = Path(SPECPATH).parent.resolve()
vinyl_root = repo_root / "fh_livery_inspector" / "assets" / "fh6_vinyl_resources" / "Vinyls"
if not vinyl_root.is_dir():
    raise SystemExit(f"Missing preview resources: {vinyl_root}")

visual_data = []
for family_root in sorted((path for path in vinyl_root.iterdir() if path.is_dir()), key=lambda path: path.name):
    for resource in sorted(family_root.iterdir(), key=lambda path: path.name):
        if resource.is_file() and resource.name.isdigit():
            visual_data.append(
                (
                    str(resource),
                    f"fh_livery_inspector/assets/fh6_vinyl_resources/Vinyls/{family_root.name}",
                )
            )


def application(entry_point, name, console):
    analysis = Analysis(
        [str(repo_root / entry_point)],
        pathex=[str(repo_root)],
        binaries=[],
        datas=visual_data,
        hiddenimports=[],
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=["numpy"],
        noarchive=False,
        optimize=1,
    )
    archive = PYZ(analysis.pure)
    return EXE(
        archive,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name=name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=console,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )


gui = application("fh_livery_inspector_gui.py", "FH-Livery-Inspector", False)
cli = application("fh_livery_inspector_cli.py", "FH-Livery-Inspector-CLI", True)
