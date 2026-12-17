#!/usr/bin/env bash
# Installs Edison on Linux: checks the system, creates the virtual environment, installs the libraries.
# Usage: bash installer.sh
set -e
cd "$(dirname "${BASH_SOURCE[0]}")"

stop() {
    echo "Erreur : $1" >&2
    exit 1
}

command -v python3 > /dev/null || stop "Python est introuvable. Installez Python 3.12 ou plus récent."
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' \
    || stop "Python 3.12 ou plus récent est nécessaire (version trouvée : $(python3 -V | cut -d' ' -f2))."

# System packages: sound library and virtual environment module
missing=()
python3 -c 'import ctypes.util, sys; sys.exit(not ctypes.util.find_library("portaudio"))' || missing+=(libportaudio2)
python3 -c 'import ensurepip, venv' 2> /dev/null || missing+=(python3-venv)
if [ ${#missing[@]} -gt 0 ]; then
    command -v apt-get > /dev/null || stop "installez d'abord PortAudio et le module venv de Python avec votre gestionnaire de paquets."
    echo "Paquets système à installer : ${missing[*]} (votre mot de passe peut être demandé)"
    sudo apt-get install -y "${missing[@]}" || stop "les paquets système n'ont pas pu être installés."
fi

echo "Création de l'environnement..."
python3 -m venv venv || stop "l'environnement n'a pas pu être créé."

echo "Installation des bibliothèques (quelques minutes)..."
venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt \
    || stop "les bibliothèques n'ont pas pu être installées. Vérifiez votre connexion Internet."

echo
echo "Edison est installé. Pour le lancer : bash lancer.sh"
