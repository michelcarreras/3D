"""Module Textures : plaque les images sur les rectangles de la scène."""
import numpy as np
import cv2

from commun import ecrire_image, lire_image, lire_json
from scene import charger

TEXELS_PAR_METRE = 160
COTE_MAX = 1536


def projeter(vue, M, origine, echelle, P):
    """Points de la scène -> pixels de la vue et profondeur."""
    monde = (P / echelle + origine) @ M  # M est orthogonale : M^-1 = M^T
    cam = monde @ vue["R"].T + vue["t"]
    z = cam[..., 2]
    zz = np.where(z > 1e-6, z, 1e-6)
    K = vue["K"]
    px = K[0, 0] * cam[..., 0] / zz + K[0, 2]
    py = K[1, 1] * cam[..., 1] / zz + K[1, 2]
    return px.astype(np.float32), py.astype(np.float32), z


def grille(surface, largeur, hauteur):
    o, u, v = (np.array(surface[c]) for c in "ouv")
    s = (np.arange(largeur) + 0.5) / largeur
    t = (np.arange(hauteur) + 0.5) / hauteur
    return o + s[None, :, None] * u + t[:, None, None] * v


def poids_vue(vue, transfo, P, normale):
    """Qualité de cette vue pour chaque point : de face, proche, loin des bords. 0 si invisible."""
    M, origine, echelle = transfo
    px, py, z = projeter(vue, M, origine, echelle, P)
    centre = (M @ (-vue["R"].T @ vue["t"]) - origine) * echelle
    rayon = centre - P
    dist = np.linalg.norm(rayon, axis=-1) + 1e-9
    face = (rayon @ normale) / dist
    w, h = vue["largeur"], vue["hauteur"]
    bord = np.minimum(np.minimum(px, w - 1 - px) / (0.15 * w), np.minimum(py, h - 1 - py) / (0.15 * h))
    q = np.clip(face, 0, None) / (0.5 + dist) * np.clip(bord, 0, 1)
    q[(z <= 0) | (face < 0.15)] = 0
    return q.astype(np.float32), px, py


def texturer_surface(surface, vues, transfo, lire):
    o, u, v, n = (np.array(surface[c]) for c in "ouvn")
    largeur = int(np.clip(np.linalg.norm(u) * TEXELS_PAR_METRE, 32, COTE_MAX))
    hauteur = int(np.clip(np.linalg.norm(v) * TEXELS_PAR_METRE, 32, COTE_MAX))

    # Choix des vues sur une grille grossière : peu de photos, pour limiter les raccords.
    petit = grille(surface, 48, 48)
    notes = np.stack([poids_vue(vue, transfo, petit, n)[0] for vue in vues])
    choisies, acquis = [], np.zeros((48, 48), np.float32)
    for _ in range(14):
        gains = np.clip(notes - acquis, 0, None).sum((1, 2))
        i = int(gains.argmax())
        if gains[i] < 0.5:
            break
        choisies.append(i)
        acquis = np.maximum(acquis, notes[i])

    P = grille(surface, largeur, hauteur)
    somme = np.zeros((hauteur, largeur, 3), np.float32)
    total = np.zeros((hauteur, largeur), np.float32)
    maximum = max(float(notes.max()), 1e-6)
    for i in choisies:
        q, px, py = poids_vue(vues[i], transfo, P, n)
        couleur = cv2.remap(lire(vues[i]["nom"]), px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        poids = (q / maximum) ** 8
        somme += couleur * poids[..., None]
        total += poids
    vu = total > 1e-12
    image = np.full((hauteur, largeur, 3), 128, np.uint8)
    image[vu] = np.clip(somme[vu] / total[vu][:, None], 0, 255).astype(np.uint8)
    return image, float(vu.mean())


def texturer(travail):
    scene = lire_json(travail.scene)
    vues, _, _ = charger(travail)
    t = scene["transfo"]
    transfo = (np.array(t["M"]), np.array(t["origine"]), t["echelle"])
    cache = {}

    def lire(nom):
        if nom not in cache:
            cache[nom] = lire_image(travail.redresse / "images" / nom)
        return cache[nom]

    travail.textures.mkdir(exist_ok=True)
    couvertures = []
    for surface in scene["surfaces"]:
        image, couverture = texturer_surface(surface, vues, transfo, lire)
        ecrire_image(travail.textures / f"{surface['nom']}.jpg", image, 85)
        if surface["type"] == "mur":
            couvertures.append(couverture)
        print(f"  {surface['nom']} : {couverture:.0%} couvert")
    travail.note(murs_couverts=f"{np.mean(couvertures):.0%}" if couvertures else "aucun")
