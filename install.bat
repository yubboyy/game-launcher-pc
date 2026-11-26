@echo off
REM Pasang ulang Game Launcher: instal library + buat shortcut Desktop & Start Menu.
cd /d "%~dp0"
echo Menginstal pygame-ce dan Pillow...
python -m pip install --no-user pygame-ce pillow
if not exist config.json copy config.example.json config.json >nul
if not exist gamepad.ico python make_icon.py
for /f "delims=" %%P in ('python -c "import sys,pathlib;print(pathlib.Path(sys.executable).with_name('pythonw.exe'))"') do set PYW=%%P
powershell -NoProfile -Command ^
 "$ws=New-Object -ComObject WScript.Shell;" ^
 "foreach($p in @([Environment]::GetFolderPath('Desktop')+'\Game Launcher.lnk', $env:APPDATA+'\Microsoft\Windows\Start Menu\Programs\Game Launcher.lnk')){" ^
 "$s=$ws.CreateShortcut($p);$s.TargetPath='%PYW%';$s.Arguments='\"%~dp0ps_launcher.py\"';" ^
 "$s.WorkingDirectory='%~dp0';$s.IconLocation='%~dp0gamepad.ico,0';$s.Save()}"
echo.
echo Selesai. Edit config.json (folder game), lalu buka "Game Launcher" dari Desktop.
pause
