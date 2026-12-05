@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Chaitu Vault.lnk'); $s.TargetPath='%~dp0start.bat'; $s.WorkingDirectory='%~dp0'; $s.Description='Chaitu Vault - Unlimited Images & Contacts'; $s.Save()"
echo Created "Chaitu Vault" shortcut on your Desktop!
timeout /t 2 >nul

