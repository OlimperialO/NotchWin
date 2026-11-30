@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo === NotchWin.exe ve NotchWinKurulum.exe olusturuluyor, bu birkac dakika surebilir ===
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo Python bulunamadi. https://www.python.org adresinden kurun ve kurulumda
    echo "Add python.exe to PATH" kutusunu isaretleyin.
    pause
    exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo Paketler kurulamadi. Internet baglantinizi kontrol edin.
    pause
    exit /b 1
)

python -m PyInstaller --noconfirm --clean --onefile --noconsole --name NotchWin ^
    --collect-all winrt ^
    --collect-all comtypes ^
    --hidden-import pycaw ^
    notch.py
if errorlevel 1 (
    echo Derleme basarisiz oldu. Yukaridaki hata mesajini bana gonderebilirsiniz.
    pause
    exit /b 1
)

copy /y "dist\NotchWin.exe" "NotchWin.exe" >nul
echo.
echo === NotchWin.exe hazir. ===
echo.

rem ---- Kurulum sihirbazi (Inno Setup) ----
set "ISCC="
call :findiscc
if defined ISCC goto :build_installer

echo Kurulum sihirbazi icin Inno Setup araci kuruluyor...
winget install -e --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements
call :findiscc
if defined ISCC goto :build_installer

echo.
echo Inno Setup kurulamadi, bu yuzden kurulum sihirbazi olusturulmadi.
echo NotchWin.exe tek basina calisir. Sihirbaz isterseniz https://jrsoftware.org/isdl.php
echo adresinden Inno Setup 6'yi kurup bu dosyayi tekrar calistirin.
goto :done

:build_installer
"%ISCC%" /Q installer.iss
if errorlevel 1 (
    echo Kurulum sihirbazi olusturulamadi. Yukaridaki hata mesajini bana gonderebilirsiniz.
    pause
    exit /b 1
)
echo.
echo === NotchWinKurulum.exe hazir! Cift tiklayip kurabilir, baska bilgisayarlara da verebilirsiniz. ===

:done
echo.
echo Tepsi simgesinden "Windows ile baslat" ve diger ayarlari degistirebilirsiniz.
echo.
pause
exit /b 0

:findiscc
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
exit /b 0
