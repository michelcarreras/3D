"""Module Habillage : pose les photos sur le maillage du volume (TextureMesh d'OpenMVS) et fait la page."""
import base64
import hashlib
import json
import shutil
import struct
import subprocess
import urllib.request
import zipfile
from urllib.parse import unquote

import cv2
import numpy as np

from balade import b64, page
from commun import EchecEtape, avancement, copier_dossier, lire_image, lire_json

URL = "https://github.com/cdcseacave/openMVS/releases/download/v2.4.0/OpenMVS_Windows_x64.zip"
EMPREINTE = "0c31660c15c9ebc4c106873cf67564d9570d404aef7a6403451da1b6178b2167"


def installer(moteurs):
    dossier = moteurs / "openmvs"
    trouve = next(dossier.rglob("DensifyPointCloud.exe"), None)
    if trouve:
        return trouve.parent
    moteurs.mkdir(exist_ok=True)
    archive = moteurs / "openmvs.zip"
    print("Téléchargement d'OpenMVS (22 Mo, une seule fois)...")
    urllib.request.urlretrieve(URL, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != EMPREINTE:
        archive.unlink()
        raise EchecEtape("Le fichier téléchargé n'est pas celui attendu. Relance pour le télécharger de nouveau.")
    with zipfile.ZipFile(archive) as z:
        z.extractall(dossier)
    archive.unlink()
    return next(dossier.rglob("DensifyPointCloud.exe")).parent


def textures_du_glb(chemin):
    """TextureMesh laisse ses textures à côté du fichier GLB : on les recompresse pour les mettre dans la page."""
    donnees = chemin.read_bytes()
    taille = struct.unpack("<I", donnees[12:16])[0]
    entete = json.loads(donnees[20:20 + taille])
    images = {}
    for image in entete.get("images", []):
        if "uri" in image:
            ok, jpg = cv2.imencode(".jpg", lire_image(chemin.parent / unquote(image["uri"])),
                                   [cv2.IMWRITE_JPEG_QUALITY, 85])
            images[image["uri"]] = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
    return images


def fonds(travail):
    """Les murs trouvés et le sol, à plat, posés juste derrière le volume : ils bouchent ses trous."""
    surfaces = []
    for s in lire_json(travail.scene)["surfaces"]:
        if s["devine"] or s["type"] == "plafond":
            continue
        s["o"] = [o - 0.08 * n for o, n in zip(s["o"], s["n"])]
        s["texture"] = b64(travail.textures / f"{s['nom']}.jpg")
        surfaces.append(s)
    return surfaces


def calculer(travail, moteurs):
    outils = installer(moteurs)
    dossier = travail.racine / "volume"
    for nom in ("sparse", "images"):
        copier_dossier(travail.redresse / nom, dossier / nom)

    def outil(nom, *options, attendu):
        print(f"{nom}...", flush=True)
        r = subprocess.run([str(outils / f"{nom}.exe"), "-w", str(dossier), *options],
                           cwd=dossier, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        print(r.stdout)
        if r.returncode in (3221225781, -1073741515):  # DLL introuvable
            raise EchecEtape("Il manque le composant Microsoft « Visual C++ Redistributable ». Installe "
                             "https://aka.ms/vs/17/release/vc_redist.x64.exe puis relance.")
        if not (dossier / attendu).exists():
            raise EchecEtape(f"{nom} n'a rien produit (code {r.returncode}). Détails dans journal.txt.")

    avancement(0.05, 1, "préparation")
    outil("InterfaceCOLMAP", "-i", ".", "-o", "scene.mvs", "--image-folder", "images/", attendu="scene.mvs")
    avancement(0.15, 1, "pose des photos")
    outil("TextureMesh", "-i", "scene.mvs", "-m", "maillage.ply", "-o", "texture.mvs", "--export-type", "glb",
          "--max-texture-size", "4096", "--empty-color", "8421504",
          # L'harmonisation des raccords noircit de grandes plaques dans OpenMVS 2.4.0 (vu à l'essai).
          "--global-seam-leveling", "0", "--local-seam-leveling", "0",
          attendu="texture.glb")

    repere = lire_json(dossier / "repere.json")
    donnees = dict(surfaces=[], glb=b64(dossier / "texture.glb"), images=textures_du_glb(dossier / "texture.glb"),
                   titre=lire_json(travail.etat).get("mode", ""), **repere)
    if not lire_json(travail.etat).get("objet"):
        donnees["surfaces"] = fonds(travail)
    sortie = travail.racine / "balade-volume.html"
    page(donnees, sortie)
    travail.note(volume_mo=round(sortie.stat().st_size / 1e6, 1))
    print(f"Balade en volume : {sortie}")
