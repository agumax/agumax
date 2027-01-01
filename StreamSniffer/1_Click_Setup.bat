@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ==================================================
echo   StreamSniffer Pro - 1-Click Setup (Chrome & Coc Coc)
echo ==================================================
echo.

set "EXT_ID=bbghfaeoiggmmlalpmabgamlnnieocld"
set "EXT_DIR=%~dp0"
if "%EXT_DIR:~-1%"=="\" set "EXT_DIR=%EXT_DIR:~0,-1%"
set "BAT_PATH=%EXT_DIR%\run_host.bat"
set "BAT_PATH_JSON=%BAT_PATH:\=\\%"
set "MANIFEST_OUT=%EXT_DIR%\com.agumax.streamsniffer.json"

(
echo {
echo   "name": "com.agumax.streamsniffer",
echo   "description": "StreamSniffer Pro Native Messaging Host",
echo   "path": "%BAT_PATH_JSON%",
echo   "type": "stdio",
echo   "allowed_origins": [
echo     "chrome-extension://%EXT_ID%/"
echo   ]
echo }
) > "%MANIFEST_OUT%"

:: 1. Dang ky Native Messaging Host cho Chrome, Coc Coc va Edge
reg add "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agumax.streamsniffer" /ve /t REG_SZ /d "%MANIFEST_OUT%" /f >nul
reg add "HKCU\Software\CocCoc\Browser\NativeMessagingHosts\com.agumax.streamsniffer" /ve /t REG_SZ /d "%MANIFEST_OUT%" /f >nul
reg add "HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.agumax.streamsniffer" /ve /t REG_SZ /d "%MANIFEST_OUT%" /f >nul

echo [1/4] Da dang ky Native Host cho Chrome, Coc Coc & Edge (ID: %EXT_ID%)

:: 2. Kiem tra Python & FFmpeg
where python >nul 2>&1
if %errorlevel%==0 (
    echo [2/4] Python: OK
) else (
    echo [2/4] CANH BAO: Chua thay Python tren PATH! Hay cai Python 3 (chon Add to PATH).
)

where ffmpeg >nul 2>&1
if %errorlevel%==0 (
    echo [3/4] FFmpeg: OK
) else (
    echo [3/4] LUU Y: Chua thay FFmpeg tren PATH (co FFmpeg se ghep .mp4 chuan).
)

:: 3. Copy duong dan thu muc StreamSniffer vao Clipboard
echo | set /p="%EXT_DIR%" | clip
echo [4/4] Da copy duong dan thu muc vao Clipboard: %EXT_DIR%
echo.

:: 4. Tim Chrome va Coc Coc de mo san voi --load-extension (va mo trang extensions)
set "CHROME_EXE="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%LocalAppData%\Google\Chrome\Application\chrome.exe"

set "COCCOC_EXE="
if exist "%LocalAppData%\CocCoc\Browser\Application\browser.exe" set "COCCOC_EXE=%LocalAppData%\CocCoc\Browser\Application\browser.exe"
if exist "%ProgramFiles%\CocCoc\Browser\Application\browser.exe" set "COCCOC_EXE=%ProgramFiles%\CocCoc\Browser\Application\browser.exe"
if exist "%ProgramFiles(x86)%\CocCoc\Browser\Application\browser.exe" set "COCCOC_EXE=%ProgramFiles(x86)%\CocCoc\Browser\Application\browser.exe"

echo Luu y bao mat cua Chromium: Chrome/Coc Coc khong cho phep script ben ngoai tu bam nut
echo "Developer mode" hay cai extension vinh vien vao profile dang chay.
echo Script se khoi chay trinh duyet voi --load-extension va mo san trang Extensions.
echo.

if defined CHROME_EXE (
    echo - Dang mo Chrome voi StreamSniffer...
    start "" "%CHROME_EXE%" --load-extension="%EXT_DIR%" "chrome://extensions"
) else (
    echo - Khong tim thay Chrome.exe tu dong.
)

if defined COCCOC_EXE (
    echo - Dang mo Coc Coc voi StreamSniffer...
    start "" "%COCCOC_EXE%" --load-extension="%EXT_DIR%" "coccoc://extensions"
) else (
    echo - Khong tim thay Coc Coc browser.exe tu dong.
)

echo.
echo [MEO] Neu trinh duyet dang mo san nen --load-extension chua nap:
echo   1. Bat "Developer mode" (Che do nha phat trien) o goc phai.
echo   2. Bam "Load unpacked" -> nhan Ctrl+V (da copy san duong dan) -> Enter!
echo.
pause
