# Edison

Logiciel de montage vidéo simple, réalisé en Python (PySide6) dans le cadre des ressources
R5.A.05 et R5.A.06 du BUT Informatique (IUT de Vannes).

## Installation

Python 3.12 ou plus récent est nécessaire.

```bash
pip install -r requirements.txt
```

FFmpeg n'a pas besoin d'être installé : le paquet `imageio-ffmpeg` fournit l'exécutable,
et `av` (PyAV) embarque les bibliothèques de décodage.

## Lancement

Depuis le dossier du dépôt :

```bash
python -m edison
```

Les projets sont enregistrés par défaut dans `Documents/Edison` (fichiers `.edison`). Les modifications non
enregistrées sont copiées chaque minute dans `Documents/Edison/.secours` ; après un plantage, Edison propose de les
récupérer à l'ouverture du projet.

## Tests

```bash
python -m pytest
```

Les médias de test (`tests/assets/`) sont courts et légers.

## Utilisation rapide

| Action | Comment |
|---|---|
| Importer des médias | Vidéos, sons ou images : case « + » de l'onglet Import, ou glisser des fichiers depuis l'explorateur (une image dure 5 s, rognable librement) |
| Retirer un média | Le sélectionner dans l'onglet Import, puis Suppr (possible s'il n'est pas utilisé dans la trame) |
| Ajouter un média à la trame | Glisser sa vignette sur une piste, ou double-cliquer dessus |
| Superposer une image | La déposer sur une vidéo dans la trame : elle va sur une piste au-dessus. Les zones transparentes (PNG, WebP) laissent voir ce qui est dessous |
| Ajouter un texte | Bouton « Texte » (Ctrl+T) : il est placé au curseur, sur une piste de texte au premier plan. Double-clic sur le clip dans la trame pour le modifier |
| Enregistrer une voix-off | Bouton « REC audio » en haut à droite. Le montage se lit pendant l'enregistrement et la voix s'affiche dans la trame, au curseur ; « Ajouter » la garde. Décochez « Placer l'enregistrement dans la trame » pour la garder seulement dans les médias. Fichiers gardés dans `Documents/Edison/Enregistrements` |
| Filmer la webcam ou l'écran | Bouton « REC vidéo » en haut à droite, avec ou sans micro. Pour l'écran, Edison se réduit et une petite fenêtre « Arrêter » reste visible |
| Déplacer / redimensionner une image ou un texte | Dans la zone de rendu : cliquer dessus puis glisser (l'élément s'aimante au centre et aux bords) ; tirer un coin ou utiliser la molette pour la taille ; double-clic pour remettre en place |
| Pivoter une image, une vidéo ou un texte | Tirer la poignée ronde dans la zone de rendu (elle s'aimante tous les 45°), ou clic droit sur le clip > « Rotation » pour un quart de tour |
| Déplacer un clip | Glisser-déposer (même piste ou autre piste du même type) |
| Rogner un clip | Tirer sur son bord gauche ou droit |
| Sélection multiple | Ctrl + clic |
| Couper au curseur | Bouton « Couper » (Ctrl+K) |
| Fusionner | Cliquer sur la jonction entre deux clips collés, puis « Fusionner » (Ctrl+M) |
| Ajouter une transition | Double-clic sur la jonction entre deux clips collés, ou bouton « Transition » (Ctrl+J) : fondu enchaîné ou fondu au noir, pour l'image et le son. Clic droit sur la jonction pour la retirer |
| Ralentir / accélérer | Clic droit sur une vidéo ou un son > « Vitesse… » (0,25x à 4x, la voix garde sa hauteur) |
| Masquer une piste / couper son son | Œil ou haut-parleur à droite du nom de la piste (aperçu et export) |
| Supprimer | Bouton « Supprimer » (Suppr) |
| Annuler / rétablir | Ctrl+Z / Ctrl+Y |
| Lecture / pause | Espace |
| Image précédente / suivante | ← / → |
| Animer un effet vidéo | Dans les réglages de l'effet, le losange à côté d'un réglage ajoute une keyframe au curseur ; déplacez le curseur dans la barre du clip, changez la valeur, et ainsi de suite. Losanges blancs sur le clip dans la trame |
| Images clés du fichier (keyframes) | Losanges jaunes en bas des clips vidéo, sous les miniatures |
| Zoom de la trame | Ctrl + molette (la molette seule fait défiler) |
| Effets | Bouton « Effet » (Ctrl+E) ou clic droit « Effet… » sur un clip ; sans sélection, l'effet est ajouté sur la piste d'effets et s'applique à toute l'image |
| Modifier / retirer un effet | Clic droit sur le clip > « Effets appliqués » (double-clic sur un bloc de la piste d'effets) |
| Menu clic droit | Sur un clip : séparer l'audio, effets, dupliquer, volume, fondus, supprimer |
| Supprimer un projet | Bouton corbeille au survol d'une carte de l'accueil, ou Fichier > Supprimer le projet (le fichier va dans la corbeille) |

## Architecture

```
edison/
├── model/          Modèle de données sans Qt (Project → Track → Clip → EffectInstance) et opérations d'édition
├── effects/        Effets en plugins : base.py (Effect, Param, registre, liens FFmpeg / pedalboard), video.py, audio.py
├── media/          Lecture des fichiers : analyse, décodage vidéo (PyAV), miniatures et images clés de la trame (storyboard.py), décodage audio (FFmpeg), enregistrement du micro (recorder.py) et écriture des vidéos filmées (video_writer.py)
├── render/         render_frame / mix_audio (utilisés par l'aperçu ET l'export), textes (text.py, Pillow), cache des sons transformés (effets, vitesse), transitions, export
├── controller/     Contrôleur du projet (sélection, undo/redo via QUndoStack), lecteur temps réel, webcam et écran (capture.py)
├── ui/             Vues Qt : accueil, onglets Import/Export, zone de rendu (layer_editor.py : déplacer les images), trame
└── assets/         Logo, mascotte et polices des textes (licence libre OFL, jointe)
```

- Le modèle ne dépend pas de Qt ; les vues écoutent les signaux du contrôleur.
- Chaque modification de la trame est une fonction pure de `model/editing.py`, enveloppée
  par le contrôleur dans une commande annulable (`QUndoStack`).
- Une seule fonction de rendu, `render_frame(project, t, ...)`, sert à l'aperçu et à l'export :
  ce qui est vu est ce qui est exporté.
- Le rendu de l'aperçu, le mixage audio, les imports et l'export tournent hors du thread de
  l'interface, sur une copie du projet.

## Effets

| Effet | Réalisé avec |
|---|---|
| Flou, noir et blanc, saturation, correction de couleur, couleurs négatives | Filtres FFmpeg inclus dans PyAV (`gblur`, `hue`, `lutrgb`, `negate`) |
| Paillettes, étoile filante, boing boing, trou noir | Calcul OpenCV (aucune bibliothèque ne les propose) |
| Réverbération, écho, hauteur | [pedalboard](https://spotify.github.io/pedalboard/) de Spotify |
| Vitesse du son sans changer sa hauteur | `pedalboard.time_stretch` |
| Fondu entrant / sortant | Enveloppe de volume du mixeur (stockée sur le clip) |

### Ajouter un effet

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
