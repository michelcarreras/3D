"""Module Détail (version d'essai) : relief complet du lieu avec OpenMVS, pour mesurer durée et qualité."""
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


def calculer(travail, moteurs):
    outils = installer(moteurs)
    dossier = travail.racine / "relief"
    # Chaque moteur terminé laisse un témoin : après une interruption, on repart du suivant.
    if not (dossier / "InterfaceCOLMAP.fini").exists():
        if dossier.exists():
            shutil.rmtree(dossier)
        for nom in ("sparse", "images"):
            copier_dossier(travail.redresse / nom, dossier / nom)

    def outil(nom, *options, attendu):
        print(f"{nom}...", flush=True)
        rang, libelle = {"InterfaceCOLMAP": (0, "préparation"), "DensifyPointCloud": (0.05, "distances (la plus longue)"),
                         "ReconstructMesh": (0.7, "surface"), "TextureMesh": (0.8, "pose des images")}[nom]
        avancement(rang, 1, libelle)
        if (dossier / f"{nom}.fini").exists():
            print("  déjà fait.")
            return
        if nom == "DensifyPointCloud":
            for reste in dossier.glob("*.dmap"):  # cartes d'un calcul coupé, peut-être à moitié écrites
                reste.unlink()
        r = subprocess.run([str(outils / f"{nom}.exe"), "-w", str(dossier), *options],
                           cwd=dossier, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        print(r.stdout)
        if r.returncode in (3221225781, -1073741515):  # DLL introuvable
            raise EchecEtape("Il manque le composant Microsoft « Visual C++ Redistributable ». Installe "
                             "https://aka.ms/vs/17/release/vc_redist.x64.exe puis relance.")
        if not (dossier / attendu).exists():
            raise EchecEtape(f"{nom} n'a rien produit (code {r.returncode}). Détails dans journal.txt.")
        if r.returncode == 0:
            (dossier / f"{nom}.fini").touch()

    outil("InterfaceCOLMAP", "-i", ".", "-o", "scene.mvs", "--image-folder", "images/", attendu="scene.mvs")
    # Images réduites de moitié et une seule passe de cohérence : les réglages complets prennent des heures.
    outil("DensifyPointCloud", "-i", "scene.mvs", "-o", "dense.mvs", "--resolution-level", "1",
          "--min-resolution", "320", "--max-resolution", "800", "--geometric-iters", "1", "--number-views", "4", attendu="dense.ply")
    outil("ReconstructMesh", "-i", "dense.mvs", "-p", "dense.ply", "-o", "maillage.mvs",
          "--free-space-support", "1", attendu="maillage.ply")
    faces = 0
    with open(dossier / "maillage.ply", "rb") as f:
        for ligne in f:
            if ligne.startswith(b"element face"):
                faces = int(ligne.split()[-1])
            if ligne.startswith(b"end_header"):
                break
    cible = min(1.0, 250_000 / max(faces, 1))  # assez léger pour un téléphone
    outil("TextureMesh", "-i", "dense.mvs", "-m", "maillage.ply", "-o", "texture.mvs", "--export-type", "glb",
          "--decimate", f"{cible:.3f}", "--max-texture-size", "4096", "--empty-color", "8421504",
          # L'harmonisation des raccords noircit de grandes plaques dans OpenMVS 2.4.0 (vu à l'essai).
          "--global-seam-leveling", "0", "--local-seam-leveling", "0",
          attendu="texture.glb")

    scene = lire_json(travail.scene)
    t = scene["transfo"]
    M, origine, s = np.array(t["M"]), np.array(t["origine"]), t["echelle"]
    matrice = np.eye(4)
    matrice[:3, :3] = s * M
    matrice[:3, 3] = -s * origine
    murs = [x for x in scene["surfaces"] if x["type"] == "mur"]
    # Les murs trouvés servent seulement aux collisions.
    donnees = dict(surfaces=[], collisions=[[m["o"][0], m["o"][2], m["o"][0] + m["u"][0], m["o"][2] + m["u"][2]]
                                             for m in murs],
                   depart=scene["depart"], glb=b64(dossier / "texture.glb"),
                   images=textures_du_glb(dossier / "texture.glb"), matrice=matrice.ravel().tolist())
    sortie = travail.racine / "balade-relief.html"
    page(donnees, sortie)
    travail.note(relief_faces=f"{faces} calculés, {int(faces * cible)} gardés",
                 relief_mo=round(sortie.stat().st_size / 1e6, 1))
    print(f"Balade avec relief : {sortie}")
