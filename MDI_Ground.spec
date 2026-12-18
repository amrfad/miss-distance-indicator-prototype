# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

_SPEC_DIR = Path(SPECPATH).resolve()
_NON_GPL_DIR = Path(
    os.environ.get(
        "SDR_NON_GPL_PATH",
        str((_SPEC_DIR.parent.parent / "sdr" / "sdr-mdi-non-gpl").resolve()),
    )
)

_PATHEX = [str(_SPEC_DIR)]
if _NON_GPL_DIR.is_dir():
    _PATHEX.append(str(_NON_GPL_DIR))

_BINARIES = []
_LIQUID_CANDIDATES = [
    os.environ.get("LIQUID_DLL_PATH", ""),
    str(_NON_GPL_DIR / "dsp" / "native" / "win-x64" / "libliquid.dll"),
    str(_NON_GPL_DIR / "libliquid.dll"),
    str(_NON_GPL_DIR / "dsp" / "libliquid.dll"),
]
for _cand in _LIQUID_CANDIDATES:
    if _cand and Path(_cand).is_file():
        _BINARIES.append((str(Path(_cand).resolve()), "dsp/native/win-x64"))
        break

_LIQUID_FAST_CANDIDATES = [
    os.environ.get("LIQUID_FAST_DLL_PATH", ""),
    str(_NON_GPL_DIR / "dsp" / "native" / "win-x64" / "liquid_fast.dll"),
    str(_NON_GPL_DIR / "dsp" / "liquid_fast.dll"),
]
for _cand in _LIQUID_FAST_CANDIDATES:
    if _cand and Path(_cand).is_file():
        _BINARIES.append((str(Path(_cand).resolve()), "dsp/native/win-x64"))
        break

a = Analysis(
    ['darat/main.py'],
    pathex=_PATHEX,
    binaries=_BINARIES,
    datas=[('darat/ui/styles', 'darat/ui/styles'), ('darat/assets/plane.ply', 'darat/assets')],
    hiddenimports=[
        'uvicorn', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto',
        'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan', 'uvicorn.lifespan.on',
        'fastapi', 'pydantic', 'starlette', 'anyio', 'h11',
        'darat.localization.builtin_ssl.bucher_misra',
        'darat.localization.builtin_ssl.chan_ho',
        'darat.localization.builtin_ssl.pivot',
        'darat.localization.builtin_ssl.consensus',
        'darat.localization.builtin_ssl.density_consensus',
        # Non-GPL SDR engine (embedded 2-process mode)
        'binary_codec',
        'uhd_client',
        'dsp.css_modem',
        'dsp.gmsk_modem',
        'radio.broadcast',
        'radio.command',
        'radio.config',
        'radio.full_duplex',
        'radio.gmsk_framing',
        'radio.metrics',
        'ground_unit.controller',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['uhd', 'gnuradio', 'lora_sdr', 'PyQt5'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MDI_Ground',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MDI_Ground',
)
