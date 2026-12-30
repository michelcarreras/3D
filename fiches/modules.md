# Modules du kit d'essai

Lire cette fiche au lieu du code. Les modules ne communiquent que par les fichiers du dossier d'essai
(`resultats/essai-AAAAMMJJ-HHMMSS/`, classe `Travail` dans `kit/app/commun.py`).

| Module | Fichier | Entrée | Sortie |
|---|---|---|---|
| Enchaînement, rapport | principal.py | vidéo ou photos | rapport.txt, journal.txt, etat.json |
| Images | images.py | sources.json | images/*.jpg (120 à 150, 1600 px) |
| Placement | placement.py | images/ | redresse/ (images sans distorsion + sparse COLMAP) |
| Profondeur (avec IA) | profondeur.py | redresse/ | profondeur/*.npy, profondeur/nuage.npz |
| Formes | formes.py, scene.py | redresse/, nuage.npz s'il existe | scene.json |
| Textures | textures.py | scene.json, redresse/ | textures/*.jpg |
| Balade | balade.py, balade_modele.html, web/balade.js | scene.json, textures/ | balade.html (autonome) |
| Fenêtre | interface/ | fichiers déposés | lance principal.py, affiche |
| Volume | volume.py | profondeur/, redresse/, scene.json | volume/maillage.ply, repere.json, objet.stl |
| Habillage | habillage.py | volume/, redresse/ | balade-volume.html (OpenMVS TextureMesh) |

## Interface (kit/app/interface/)
Indépendante du calcul : elle n'importe aucun module de calcul. `fenetre.py` (serveur local 127.0.0.1, jeton dans
l'adresse, affiché par Edge `--app`), `index.html`, `page.js`, `page.css`. LANCER.bat la démarre avec pythonw.
Pour changer l'interface, lire seulement ce paragraphe et ce dossier ; pour le calcul, ignorer ce dossier.

Contrat avec le calcul :
- elle lance `principal.py --mode 1|2|3 fichiers...`, `principal.py --objet [--hauteur cm] fichiers...` ou `principal.py --reprendre <essai>` (reprise.json note ce qui est fait) avec `E3D_SUIVI=1` ;
- elle lit sur la sortie les lignes `@@ {json}` : `plan` (etapes : nom, mode, titre, poids), `essai` (dossier),
  `etape` (nom, mode, etat debut|fin|echec, duree, message), `avancement` (fraction, detail), `vie` (le moteur vient d'écrire quelque chose), `resultat` ;
- elle lit dans `resultats/<essai>/` : etat.json (mesures, avertissements), images/, redresse/images/,
  balade.html, balade-volume.html, rapport.txt (et balade-relief.html des anciens essais).
Essayer : `python kit/app/interface/fenetre.py --sans-fenetre` affiche l'adresse à ouvrir.

## Placement
GLOMAP d'abord (calibrate_view_graph sur une copie de la base, puis global_mapping allégé), dans son propre
processus pour survivre à un plantage. Sous 80 % d'images situées, l'incrémental prend le relais et le meilleur des
deux est gardé, puis rattrapage des images perdues. Reprise : globale.json dit que la méthode globale est faite,
instantanes/ que le secours avait commencé. Le rapport donne la méthode et la durée de chaque sous-étape.
Mesures en synthèse (30/12) : global 1,7 à 2,6 fois plus rapide que l'incrémental, aussi précis ; murs unis : les
deux échouent de la même façon.

## Les deux modes
La fenêtre ne propose plus le choix : elle lance toujours `--mode 2` (ou `--objet`). Les modes 1 et 3 restent
en ligne de commande, pour comparer. Les murs à plat ne s'affichent que si le volume échoue.

La présence de `profondeur/` suffit : formes.py utilise alors le nuage dense (mais garde les points mesurés pour
les limites du lieu et pour replacer les murs unis), textures.py écarte les vues où un objet masque la surface.
Dossiers `essai-<date>-sans-ia` et `essai-<date>-avec-ia-locale` ; `principal.py --mode 1|2|3`.
Sur les pièces de synthèse : écart de profondeur 2 %, mais sur un mur blanc la bande de points est épaisse (0,6 m),
et un meuble vu de très près peut passer pour le sol.

## scene.json
Repère : y vers le haut, sol à y = 0, mètres supposés (téléphone à 1,45 m). `transfo` : M, origine, echelle,
avec X_scène = echelle * (M X_colmap - origine). `surfaces` : rectangles (o coin haut gauche, u, v, n vers
l'intérieur, devine). `depart` : x, z, cap. `points`, `couleurs` : nuage clairsemé.

## Pièges
- Pas de cv2.imread/imwrite : ils échouent sur les chemins accentués sous Windows (commun.lire_image).
- Chaque étape est un sous-processus : un plantage natif de COLMAP n'empêche pas le rapport.
- web/balade.js est empaqueté dans kit/app/balade.js (`cd web && npm install && npm run build`).
- Les binaires OpenMVS 2.4.0 sont sans OpenCL et demandent le Visual C++ Redistributable.
- TextureMesh 2.4.0 : avec l'harmonisation des raccords, de grandes plaques noires ; les deux options sont à 0.
- TextureMesh écrit les textures du GLB dans des PNG à côté : habillage.py les intègre à la page.
- TextureMesh ignore les triangles qui tournent le dos aux caméras. PyMCubes les oriente vers l'intérieur :
  volume.py les retourne.
- profondeur.corriger (grille lisse calée sur les points) est ce qui rend la fusion nette. Sans elle, murs
  dédoublés et poutres effacées (étude : /mnt/project-files/recherche-volumes/).
- DensifyPointCloud (relief complet) a été retiré : des heures sur le PC visé.

## Retour du premier essai réel (29/12/2026, Windows 11 ARM, Snapdragon X, x64 émulé)
Petite pièce, vidéo verticale, floue par endroits, murs unis : 47 images situées sur 125. D'où le second essai
plus poussé, remplacé depuis par un rattrapage des seules images perdues (le second essai prenait trop
longtemps), et les avertissements. Pas de roue pycolmap pour Windows ARM.

## Essayer
`pip install -r kit/app/requirements.txt`, puis `python tests/piece_synthese.py piece.mp4 [--nu]` et
`python kit/app/principal.py piece.mp4`. Pièce attendue : 5 m x 4 m x 2,5 m, 4 murs trouvés (3 avec --nu).

Après toute modification de `kit/` : commit, `telechargement/faire-zip.sh`, puis commit de l'archive.
La page `site/index.html` pointe sur cette archive dans la branche.
