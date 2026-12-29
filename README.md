# Vidéo vers balade 3D

Filmer une pièce, puis s'y promener dans le navigateur. Calcul local, au choix : géométrie seule, ou aidée d'un petit
modèle de profondeur installé sur le PC.

Ce dépôt contient pour l'instant un **kit d'essai** pour Windows, pas le logiciel fini. Il sert à voir si le sol
et les murs sortent seuls d'une vidéo, et en combien de temps, sur un PC ordinaire.

Mode d'emploi : [kit/LISEZ-MOI.txt](kit/LISEZ-MOI.txt). Organisation du code : [fiches/modules.md](fiches/modules.md).

## Briques
[COLMAP](https://colmap.github.io) (pycolmap, BSD), [OpenCV](https://opencv.org) (Apache 2.0),
[OpenMVS](https://github.com/cdcseacave/openMVS) (AGPL-3.0, téléchargé à la demande),
[three.js](https://threejs.org) (MIT, inclus dans `kit/app/balade.js`). En option,
[Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2) (Apache 2.0) par
[ONNX Runtime](https://onnxruntime.ai) (MIT), exporté par
[fabio-sim](https://github.com/fabio-sim/Depth-Anything-ONNX).

## Licence
AGPL-3.0, voir [LICENSE](LICENSE).
