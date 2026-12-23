@echo off
rem Vigila la estanteria con la camara. Cierra esta ventana o pulsa Ctrl+C para parar.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
.venv\Scripts\python stock_toner.py --camara %*
pause
