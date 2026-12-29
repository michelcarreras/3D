"""Outils partagés : chemins du dossier de travail, lecture et écriture, messages."""
import json
import os
from pathlib import Path

import cv2
import numpy as np


class Travail:
    """Arborescence d'un essai. Les modules ne communiquent que par ces fichiers."""

    def __init__(self, dossier):
        self.racine = Path(dossier)
        self.images = self.racine / "images"              # images.py
        self.base = self.racine / "colmap.db"             # placement.py
        self.modeles = self.racine / "modeles"            # placement.py
        self.redresse = self.racine / "redresse"          # placement.py : images + sparse sans distorsion
        self.profondeur = self.racine / "profondeur"      # profondeur.py (avec IA seulement)
        self.scene = self.racine / "scene.json"           # formes.py
        self.textures = self.racine / "textures"          # textures.py
        self.etat = self.racine / "etat.json"             # principal.py

    def avertir(self, message):
        """Conseil à montrer à l'utilisateur, dans la fenêtre et dans le rapport."""
        etat = lire_json(self.etat) if self.etat.exists() else {}
        liste = etat.get("avertissements", [])
        if message not in liste:
            self.note(avertissements=[*liste, message])

    def note(self, **valeurs):
        """Ajoute des mesures au rapport."""
        etat = lire_json(self.etat) if self.etat.exists() else {}
        etat.update(valeurs)
        ecrire_json(self.etat, etat)


def evenement(type_, **valeurs):
    """Message pour l'interface : une ligne « @@ {json} » sur la sortie. Voir fiches/modules.md."""
    if os.environ.get("E3D_SUIVI"):
        print("@@ " + json.dumps({"type": type_, **valeurs}, ensure_ascii=False), flush=True)


def avancement(fait, total, detail=""):
    """Part accomplie de l'étape en cours."""
    evenement("avancement", fraction=round(min(1.0, fait / max(total, 1)), 4), detail=detail)


def copier_dossier(source, cible):
    """Copie les fichiers d'un dossier, sous-dossiers compris."""
    for fichier in Path(source).rglob("*"):
        if fichier.is_file():
            destination = Path(cible) / fichier.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(fichier.read_bytes())


def lire_json(chemin):
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def ecrire_json(chemin, donnees):
    # Écrit à côté puis renommé : une interruption ne laisse jamais un fichier à moitié écrit.
    partiel = Path(f"{chemin}.partiel")
    partiel.write_text(json.dumps(donnees, ensure_ascii=False, indent=1), encoding="utf-8")
    partiel.replace(chemin)


# cv2.imread et cv2.imwrite échouent sous Windows dès que le chemin contient un accent.
def lire_image(chemin):
    octets = np.fromfile(str(chemin), np.uint8)
    return cv2.imdecode(octets, cv2.IMREAD_COLOR) if octets.size else None


def ecrire_image(chemin, image, qualite=92):
    ok, octets = cv2.imencode(Path(chemin).suffix, image, [cv2.IMWRITE_JPEG_QUALITY, qualite])
    if not ok:
        raise RuntimeError(f"Impossible d'encoder {chemin}")
    octets.tofile(str(chemin))


class EchecEtape(Exception):
    """Échec attendu, avec un message destiné à l'utilisateur."""
