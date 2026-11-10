@echo off
echo === Building scoringhero_windows-lite.exe (py13) ===
call build-win-py13.bat
if errorlevel 1 (
    echo Build failed: build-win-py13.bat
    exit /b 1
)

echo === Building scoringhero_windows.exe (gssc, Full build) ===
call build-win-gssc.bat
if errorlevel 1 (
    echo Build failed: build-win-gssc.bat
    exit /b 1
)

echo === All builds completed successfully ===
