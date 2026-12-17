<div align="center">

<img src="edison/assets/logo.png" alt="Logo d'Edison" width="120">

# Edison

**Le montage vidéo simple, en français.**

Importez, coupez, superposez, ajoutez des effets, enregistrez votre voix et exportez.

<img src="docs/images/badge-python.svg" alt="Python 3.12+">
<img src="docs/images/badge-pyside6.svg" alt="PySide6">
<img src="docs/images/badge-ffmpeg.svg" alt="FFmpeg">

[Fonctionnalités](#fonctionnalités) • [Installation](#installation) • [Utilisation](#utilisation) •
[Architecture](#architecture) • [Ajouter un effet](#ajouter-un-effet)

<img src="docs/images/editeur.png" alt="L'éditeur : médias, zone de rendu et trame" width="900">

</div>

## Fonctionnalités

- **Trame multipiste** : pistes de texte, vidéo, audio et effets, que l'on peut masquer ou rendre muettes
- **Montage** : couper, rogner, fusionner, dupliquer, ralentir ou accélérer de 0,25x à 4x, avec annulation
- **Images et textes** à déplacer, redimensionner et pivoter directement dans la zone de rendu
- **13 effets** vidéo et audio ; les réglages des effets vidéo peuvent être animés par keyframes
- **Transitions** : fondu enchaîné et fondu au noir, pour l'image et le son
- **Enregistrement** : voix-off pendant la lecture du montage, webcam et écran
- **Sauvegarde automatique** chaque minute, avec récupération après un plantage
- **Export** en MP4, MKV, WebM, MP3 ou WAV, fidèle à l'aperçu

| Accueil | Effets |
|:---:|:---:|
| <img src="docs/images/accueil.png" alt="Page d'accueil avec les projets récents"> | <img src="docs/images/effets.png" alt="Choix d'un effet vidéo"> |

## Installation

Il faut **Python 3.12 ou plus récent**. FFmpeg est fourni par les paquets Python : rien d'autre à installer pour lui.

| | Linux | Windows |
|---|---|---|
| **1. Installer** (une seule fois) | `bash installer.sh` | Double-clic sur `installer.bat` |
| **2. Lancer** | Menu des applications, ou `bash lancer.sh` | Raccourci « Edison » du bureau, ou `lancer.bat` |

Le script d'installation vérifie la version de Python, crée l'environnement virtuel `venv` et y installe les
bibliothèques.

<details>
<summary><b>Installer à la main</b></summary>

**Linux**

```bash
sudo apt install libportaudio2 python3-venv   # Debian / Ubuntu : son et environnement virtuel
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
venv/bin/python -m edison
```

**Windows**

```powershell
py -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python -m edison
```

</details>

> [!NOTE]
> Les projets (`.edison`) sont enregistrés dans `Documents/Edison`, les prises de son et de vue dans son
> sous-dossier `Enregistrements`, et les copies de secours dans `.secours`.

## Utilisation

**En bref :** créez un projet, importez des fichiers avec la case « + », glissez-les sur la trame, montez, puis ouvrez
l'onglet « Export ».

### Raccourcis

| Touche | Action | Touche | Action |
|---|---|---|---|
| `Espace` | Lecture / pause | `Ctrl` + `K` | Couper au curseur |
| `←` / `→` | Image précédente / suivante | `Ctrl` + `M` | Fusionner |
| `Ctrl` + `Z` | Annuler | `Ctrl` + `J` | Transition |
| `Ctrl` + `Y` | Rétablir | `Ctrl` + `T` | Texte |
| `Suppr` | Supprimer | `Ctrl` + `E` | Effet |
| `Ctrl` + clic | Sélection multiple | `Ctrl` + molette | Zoomer dans la trame |

### Guide détaillé

<details>
<summary><b>Médias et projets</b></summary>

| Action | Comment |
|---|---|
| Importer | Case « + » de l'onglet Import, ou glisser des fichiers depuis l'explorateur |
| Ajouter à la trame | Glisser la vignette sur une piste, ou double-cliquer dessus |
| Retirer un média | Le sélectionner puis `Suppr` (s'il n'est pas utilisé dans la trame) |
| Supprimer un projet | Corbeille au survol de sa carte, ou Fichier > Supprimer le projet (il va dans la corbeille) |

Formats acceptés : MP4, MKV, MOV, AVI, WebM ; MP3, WAV, OGG, FLAC, M4A ; PNG, JPEG, BMP, WebP.

</details>

<details>
<summary><b>Montage dans la trame</b></summary>

| Action | Comment |
|---|---|
| Déplacer un clip | Glisser-déposer, sur la même piste ou une autre du même type |
| Rogner | Tirer le bord gauche ou droit du clip |
| Fusionner | Cliquer sur la jonction entre deux morceaux coupés, puis « Fusionner » |
| Ajouter une transition | Double-cliquer sur la jonction entre deux clips collés |
| Retirer une transition | Cliquer sur son icône puis `Suppr`, ou clic droit > « Retirer la transition » |
| Ralentir / accélérer | Clic droit sur le clip > « Vitesse… » (la voix garde sa hauteur) |
| Volume, fondus, séparer l'audio, dupliquer | Clic droit sur le clip |
| Masquer une piste ou couper son son | Œil ou haut-parleur à droite du nom de la piste |

Les losanges jaunes en bas des clips vidéo sont les images clés du fichier.

</details>

<details>
<summary><b>Images et textes</b></summary>

| Action | Comment |
|---|---|
| Superposer une image | La déposer sur une vidéo : elle va sur une piste au-dessus. La transparence est gardée |
| Ajouter un texte | Bouton « Texte » ; double-clic sur son clip pour le modifier |
| Déplacer | Glisser dans la zone de rendu (aimanté au centre et aux bords) |
| Redimensionner | Tirer un coin, ou molette |
| Pivoter | Tirer la poignée ronde (aimantée tous les 45°), ou clic droit sur le clip > « Rotation » |
| Remettre en place | Double-clic dans la zone de rendu |

</details>

<details>
<summary><b>Effets et keyframes</b></summary>

| Action | Comment |
|---|---|
| Appliquer à un clip | Le sélectionner, puis bouton « Effet » |
| Appliquer à toute l'image | Bouton « Effet » sans sélection : l'effet va sur la piste d'effets |
| Modifier ou retirer | Clic droit sur le clip > « Effets appliqués » |
| Animer un réglage vidéo | Le losange à côté du réglage ajoute une keyframe au curseur ; déplacer le curseur, changer la valeur, recommencer |

Les keyframes des effets sont les losanges blancs sur les clips.

</details>

<details>
<summary><b>Enregistrement</b></summary>

| Action | Comment |
|---|---|
| Voix-off | Bouton « REC audio » : le montage se lit pendant l'enregistrement, et la voix est placée au curseur |
| Webcam ou écran | Bouton « REC vidéo », avec ou sans micro. Pour l'écran, Edison se réduit et une petite fenêtre « Arrêter » reste visible |

Décochez « Placer l'enregistrement dans la trame » pour garder la voix seulement dans les médias.

</details>

## Documents

| Document | Contenu |
|---|---|
| [Cahier des charges](docs/cahier-des-charges.pdf) | Besoins, périmètre, maquettes et planning |
| [Guide d'installation](docs/guide-installation.pdf) | Installer, lancer, mettre à jour, résoudre un problème |
| [Guide d'utilisation](docs/guide-utilisation.pdf) | Utiliser Edison, avec des captures |
| [Guide du développeur](docs/guide-developpeur.pdf) | Choix techniques, architecture, fonctionnement, faire évoluer Edison |
| [Rendus de la semaine](docs/rendus) | Suivi du projet, semaine par semaine |

## Architecture

```
edison/
├── model/        Projet, pistes, clips et opérations d'édition (sans Qt)
├── effects/      Effets, sous forme de plugins
├── media/        Lecture et écriture des fichiers : décodage, miniatures, son
├── render/       Image et son du montage, transitions, textes, export
├── controller/   Sélection, annulation, lecteur temps réel, webcam et écran
├── ui/           Fenêtres et panneaux Qt, trame, zone de rendu
└── assets/       Logo, mascotte et polices
```

- **Le modèle ne dépend pas de Qt.** Les vues écoutent les signaux du contrôleur.
- **Tout s'annule.** Chaque modification de la trame est une fonction de `model/editing.py`, enveloppée dans une
  commande `QUndoStack`.
- **Ce qui est vu est ce qui est exporté.** `render_frame` et `mix_audio` servent à l'aperçu et à l'export.
- **L'interface reste fluide.** Rendu, son, imports et export tournent dans d'autres threads.

### Bibliothèques

| Bibliothèque | Rôle |
|---|---|
| [PySide6](https://doc.qt.io/qtforpython-6/) | Interface |
| [PyAV](https://pyav.org/) et FFmpeg | Décodage, export, filtres (flou, noir et blanc, saturation, couleurs) |
| [OpenCV](https://opencv.org/) et NumPy | Composition des images, paillettes, étoile filante, boing boing, trou noir |
| [Pillow](https://python-pillow.org/) | Textes |
| [pedalboard](https://spotify.github.io/pedalboard/) | Réverbération, écho, hauteur, vitesse du son |
| [sounddevice](https://python-sounddevice.readthedocs.io/) | Lecture du son et micro |

## Ajouter un effet

Une classe décorée par `@register` dans `edison/effects/video.py` (ou `audio.py`) : le panneau
génère les réglages à partir des `Param`, et `tests/test_effects.py` teste chaque effet automatiquement.
Quand une bibliothèque fournit l'effet, il suffit de donner ses options :

```python
@register
class Vignette(FFmpegEffect):              # filtre FFmpeg : liste avec sorted(av.filter.filters_available)
    type_id = "vignette"                   # enregistré dans les projets : ne plus le changer
    label = "Vignette"
    description = "Assombrit les bords de l'image."
    params = (Param("angle", "Intensité", 30, 5, 80, suffix=" °"),)

    def filters(self, values, width, height):
        return [("vignette", f"angle={values['angle']}*PI/180")]
```

Sinon, hériter de `VideoEffect` / `AudioEffect` et écrire le calcul dans `apply` / `process`.
Un réglage numérique peut être animé par keyframes sans rien ajouter ; `animated=False` l'interdit quand sa
variation ferait sauter l'image (nombre de paillettes, vitesse d'un mouvement...).
Les tailles doivent être relatives à la largeur de l'image, pour que l'aperçu (image réduite)
et l'export (pleine taille) donnent le même résultat.

## Tests

```bash
venv/bin/python -m pytest        # Windows : venv\Scripts\python -m pytest
```

Les tests n'utilisent ni micro, ni webcam, ni écran réels. Leurs médias (`tests/assets/`) sont courts et légers.

## Équipe

Lucien CARRÉ • Tristan BOUREAU • Elouan DUCHAMPT

Projet réalisé pour les ressources R5.A.05 et R5.A.06 du BUT Informatique, IUT de Vannes.

<sub>Polices des textes sous licence OFL (jointe dans `edison/assets/fonts`). Images des captures : *Big Buck Bunny* et
*Sintel*, © Blender Foundation (CC BY 3.0), et jell.yfish.us.</sub>
