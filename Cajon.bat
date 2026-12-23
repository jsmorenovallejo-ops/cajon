@echo off
rem Abre Cajón. La primera vez crea el entorno de Python e instala lo necesario.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Preparando Cajon por primera vez...
  python -m venv .venv || (echo No encuentro Python 3.11+. Instalalo desde python.org & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
)
start "" ".venv\Scripts\pythonw.exe" -m cajon %*
