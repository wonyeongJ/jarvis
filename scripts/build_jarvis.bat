@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..") do set "PROJECT_ROOT=%%~fI"
set "SPEC_PATH=%PROJECT_ROOT%\packaging\jarvis.spec"
set "DIST_DIR=%PROJECT_ROOT%\dist"
set "DIST_APP_DIR=%DIST_DIR%\jarvis"
set "BUILD_DIR=%PROJECT_ROOT%\build"
set "DATA_BACKUP_DIR=%BUILD_DIR%\runtime_data_backup"
set "ZIP_PATH=%PROJECT_ROOT%\jarvis_package.zip"
set "EXE_PATH=%DIST_APP_DIR%\jarvis.exe"
set "MAKE_ZIP=0"
if /i "%~1"=="--zip" set "MAKE_ZIP=1"

pushd "%PROJECT_ROOT%"

echo ===============================
echo   Jarvis Fast Build Start
echo ===============================

echo.
echo [0/6] Activate venv...
call "%PROJECT_ROOT%\venv\Scripts\activate.bat"
if errorlevel 1 goto :fail_venv

echo.
echo [1/6] Stop running processes...
taskkill /f /im jarvis.exe >nul 2>nul
taskkill /f /im Everything.exe >nul 2>nul
timeout /t 2 /nobreak >nul

echo.
echo [2/6] Preserve runtime user data ^& clean dist...
if exist "%DATA_BACKUP_DIR%" rmdir /s /q "%DATA_BACKUP_DIR%"
if exist "%DIST_APP_DIR%\data" (
    for %%D in (chats schedules memory watchlist logs everything backups) do (
        if exist "%DIST_APP_DIR%\data\%%D" (
            xcopy "%DIST_APP_DIR%\data\%%D" "%DATA_BACKUP_DIR%\%%D\" /E /I /Y /Q >nul
        )
    )
)
if exist "%DIST_DIR%" rmdir /s /q "%DIST_DIR%"
if exist "%DIST_DIR%" goto :fail_dist_locked
if "%MAKE_ZIP%"=="1" (
    if exist "%ZIP_PATH%" del /q "%ZIP_PATH%"
    if exist "%ZIP_PATH%" goto :fail_zip_locked
)

echo.
echo [3/6] Check build dependencies...
python -c "import PyInstaller, primp, yfinance" >nul 2>nul
if errorlevel 1 (
    python -c "import PyInstaller" >nul 2>nul || (
        echo PyInstaller not found. Installing...
        pip install pyinstaller || goto :fail_pyinstaller
    )
    python -c "import primp" >nul 2>nul || (
        echo primp not found. Installing...
        pip install primp || goto :fail_primp
    )
    python -c "import yfinance" >nul 2>nul || (
        echo yfinance not found. Installing...
        pip install yfinance || goto :fail_yfinance
    )
) else (
    echo All build dependencies already installed.
)

echo.
echo [4/6] Build EXE...
pyinstaller "%SPEC_PATH%" --noconfirm --distpath "%DIST_DIR%" --workpath "%BUILD_DIR%"
if errorlevel 1 goto :fail_build
if not exist "%EXE_PATH%" goto :fail_missing_exe

echo.
echo [5/6] Restore user data ^& ensure runtime folders...
for %%D in (chats schedules memory watchlist logs everything backups hf_cache) do (
    if not exist "%DIST_APP_DIR%\data\%%D" mkdir "%DIST_APP_DIR%\data\%%D"
)
if exist "%DATA_BACKUP_DIR%" (
    for %%D in (chats schedules memory watchlist logs everything backups) do (
        if exist "%DATA_BACKUP_DIR%\%%D" (
            xcopy "%DATA_BACKUP_DIR%\%%D" "%DIST_APP_DIR%\data\%%D\" /E /I /Y /Q >nul
        )
    )
    rmdir /s /q "%DATA_BACKUP_DIR%"
)
if exist "%PROJECT_ROOT%\.env" copy /Y "%PROJECT_ROOT%\.env" "%DIST_APP_DIR%\.env" >nul

echo.
echo [6/6] Package ZIP (optional)...
if "%MAKE_ZIP%"=="1" (
    tar -a -c -f "%ZIP_PATH%" -C "%DIST_DIR%" jarvis
    if errorlevel 1 goto :fail_zip
    if not exist "%ZIP_PATH%" goto :fail_zip
) else (
    echo ZIP creation skipped (run "scripts\build_jarvis.bat --zip" when packaging for distribution^).
)

echo.
echo ===============================
echo   BUILD COMPLETE
echo   EXE: %EXE_PATH%
if "%MAKE_ZIP%"=="1" echo   ZIP: %ZIP_PATH%
echo ===============================
popd
exit /b 0

:fail_venv
echo *** Failed to activate venv ***
pause
popd
exit /b 1

:fail_pyinstaller
echo *** Failed to check/install PyInstaller ***
pause
popd
exit /b 1

:fail_primp
echo *** Failed to install primp ***
pause
popd
exit /b 1

:fail_dist_locked
echo *** Failed to remove dist folder. Another process is still using it. ***
pause
popd
exit /b 1

:fail_zip_locked
echo *** Failed to remove existing ZIP file. Close any program using jarvis_package.zip, then try again. ***
pause
popd
exit /b 1

:fail_build
echo *** Build failed ***
pause
popd
exit /b 1

:fail_missing_exe
echo *** Build finished without creating jarvis.exe ***
pause
popd
exit /b 1

:fail_zip
echo *** ZIP creation failed ***
pause
popd
exit /b 1

:fail_yfinance
echo *** Failed to install yfinance ***
pause
popd
exit /b 1
