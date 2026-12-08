@echo off
cd /d "%~dp0"
where git >nul 2>nul || (echo Git is not installed. Install it from https://git-scm.com/download/win and then double-click this file again. & pause & exit /b)
if not exist pipeline\story.py (echo WRONG FOLDER. Put this file inside the folder that contains the folders pipeline, tools and docs. & pause & exit /b)
set /p NAME=Type your name and press Enter: 
set /p EMAIL=Type your email and press Enter: 
git init
git config user.name "%NAME%"
git config user.email "%EMAIL%"
git add -A
git commit -m "Wonder Tots project"
git branch -M main
git remote remove origin 2>nul
git remote add origin https://github.com/shumailrai1-cmyk/wonder-tots.git
git push -u origin main --force
echo.
echo If you see no red error above, it worked. Close this window and refresh GitHub.
pause
