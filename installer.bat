@echo off
rem Installs Edison on Windows: checks Python, creates the virtual environment, installs the libraries.
chcp 65001 > nul
cd /d "%~dp0"

set "PY=py -3"
%PY% -c "" > nul 2>&1 || set "PY=python"
%PY% -c "" > nul 2>&1 || (
    echo Erreur : Python est introuvable. Installez Python 3.12 ou plus récent depuis python.org.
    pause
    exit /b 1
)
%PY% -c "import sys; sys.exit(sys.version_info < (3, 12))" || (
    echo Erreur : Python 3.12 ou plus récent est nécessaire.
    pause
    exit /b 1
)

echo Création de l'environnement...
%PY% -m venv venv || (
    echo Erreur : l'environnement n'a pas pu être créé.
    pause
    exit /b 1
)

echo Installation des bibliothèques, quelques minutes...
venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt || (
    echo Erreur : les bibliothèques n'ont pas pu être installées. Vérifiez votre connexion Internet.
    pause
    exit /b 1
)

rem Desktop and Start menu shortcuts: they also give its logo to Edison in the task bar
venv\Scripts\python.exe -m edison.shortcut || echo Les raccourcis n'ont pas pu être créés, mais Edison fonctionne avec lancer.bat

echo.
echo Edison est installé. Pour le lancer : raccourci Edison du bureau, ou lancer.bat
pause
