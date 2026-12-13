@echo off
set UV_PROJECT_ENVIRONMENT=.venv_gssc
uv sync --python 3.13 --extra build-win --extra gssc --extra nidra

rem Unpack the onefile payload once per build instead of on every launch: the
rem cache dir carries a build stamp, so a new build never reuses old files.
for /f %%i in ('powershell -NoProfile -Command "(Get-Date).ToString('yyyyMMddHHmm')"') do set SHBUILD=%%i

uv run --python 3.13 python -m nuitka ^
    --onefile ^
    --assume-yes-for-downloads ^
    --onefile-cache-mode=cached ^
    --onefile-tempdir-spec={CACHE_DIR}/ScoringHero/%SHBUILD% ^
    --windows-icon-from-ico=icon.ico ^
    --enable-plugin=pyside6 ^
    --include-module=decorator ^
    --include-module=PySide6.QtOpenGL ^
    --include-module=PySide6.QtOpenGLWidgets ^
    --include-module=widgets.filterWindow ^
    --include-module=widgets.gsscWindow ^
    --include-module=widgets.nidraWindow ^
    --include-module=widgets.summaryImageWindow ^
    --include-module=numpy.core.multiarray ^
    --include-package=gssc ^
    --include-data-files=.venv_gssc/Lib/site-packages/gssc/nets/sig_net_v1.pt=gssc/nets/sig_net_v1.pt ^
    --include-data-files=.venv_gssc/Lib/site-packages/gssc/nets/gru_net_v1.pt=gssc/nets/gru_net_v1.pt ^
    --include-package=mne ^
    --include-package=onnxruntime ^
    --include-package-data=onnxruntime ^
    --include-package=torch ^
    --module-parameter=torch-disable-jit=yes ^
    --nofollow-import-to=sympy ^
    --nofollow-import-to=torch.testing._internal.[!l]* ^
    --nofollow-import-to=torch.testing._internal.logging_utils ^
    --nofollow-import-to=*.tests ^
    --nofollow-import-to=*.conftest ^
    --nofollow-import-to=pytest ^
    --include-data-files=./help/images/selection_box.png=help/images/selection_box.png ^
    --include-data-files=./style/modern_theme.qss=style/modern_theme.qss ^
    --include-data-dir=./assets=assets ^
    --include-data-files=./icon.ico=icon.ico ^
    --include-module=PySide6.QtSvg ^
    --include-qt-plugins=imageformats,iconengines ^
    --include-data-files=./spectral.txt=spectral.txt ^
    --output-filename=scoringhero_windows.exe ^
    --output-dir=dist ^
    scoringhero.py
