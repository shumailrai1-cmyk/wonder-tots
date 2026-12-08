@echo off
cd /d "%~dp0"
where git >nul 2>nul || (echo Git is not installed. & pause & exit /b)
if not exist pipeline\story.py (echo WRONG FOLDER. Put this file inside the folder that contains the folders pipeline, tools and docs. & pause & exit /b)
git init
git config user.name "Shumaila"
git config user.email "shumailrai1-cmyk@users.noreply.github.com"
git add -A
git commit -m "Wonder Tots project"
git branch -M main
git remote remove origin 2>nul
git remote add origin https://github.com/shumailrai1-cmyk/wonder-tots.git
echo.
echo ================================================================
echo When it asks Username: type  shumailrai1-cmyk  and press Enter
echo When it asks Password: PASTE YOUR TOKEN (right-click to paste).
echo Nothing shows while you paste. That is normal. Press Enter.
echo ================================================================
echo.
git -c credential.helper= push -u origin main --force
echo.
echo If you see no red error above, it worked. Close this window and refresh GitHub.
pause
