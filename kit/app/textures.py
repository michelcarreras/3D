"""Module Textures : plaque les images sur les rectangles de la scène."""
import numpy as np
import cv2

from commun import avancement, ecrire_image, lire_image, lire_json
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


def poids_vue(vue, transfo, P, normale, carte=None):
    """Qualité de cette vue pour chaque point : de face, proche, loin des bords. 0 si invisible.

    Retourne aussi les points masqués : ceux devant lesquels la carte de profondeur voit un objet."""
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
    masque = np.zeros(q.shape, bool)
    if carte is not None:
        x = np.clip(px * carte.shape[1] / w, 0, carte.shape[1] - 1).astype(int)
        y = np.clip(py * carte.shape[0] / h, 0, carte.shape[0] - 1).astype(int)
        masque = carte[y, x] < 0.85 * z  # z et la carte sont en unités COLMAP
    return q.astype(np.float32), px, py, masque


def texturer_surface(surface, vues, transfo, lire, profondeur):
    o, u, v, n = (np.array(surface[c]) for c in "ouvn")
    largeur = int(np.clip(np.linalg.norm(u) * TEXELS_PAR_METRE, 32, COTE_MAX))
    hauteur = int(np.clip(np.linalg.norm(v) * TEXELS_PAR_METRE, 32, COTE_MAX))

    # Choix des vues sur une grille grossière : peu de photos, pour limiter les raccords.
    petit = grille(surface, 48, 48)
    notes = []
    for vue in vues:
        q, _, _, masque = poids_vue(vue, transfo, petit, n, profondeur(vue["nom"]))
        notes.append(np.where(masque, 0.05 * q, q))
    notes = np.stack(notes)
    choisies, acquis = [], np.zeros((48, 48), np.float32)
    for _ in range(14 if profondeur(vues[0]["nom"]) is None else 24):
        gains = np.clip(notes - acquis, 0, None).sum((1, 2))
        i = int(gains.argmax())
        if gains[i] < 0.5:
            break
        choisies.append(i)
        acquis = np.maximum(acquis, notes[i])

    P = grille(surface, largeur, hauteur)
    somme = np.zeros((hauteur, largeur, 3), np.float32)
    total = np.zeros((hauteur, largeur), np.float32)
    somme_cachee, total_cache = somme.copy(), total.copy()  # vues où un objet masque la surface
    maximum = max(float(notes.max()), 1e-6)
    for i in choisies:
        q, px, py, masque = poids_vue(vues[i], transfo, P, n, profondeur(vues[i]["nom"]))
        couleur = cv2.remap(lire(vues[i]["nom"]), px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        poids = (q / maximum) ** 8
        libre = np.where(masque, 0, poids)
        somme += couleur * libre[..., None]
        total += libre
        cache = poids - libre
        somme_cachee += couleur * cache[..., None]
        total_cache += cache
    # Une vue masquée ne sert que là où aucune autre ne voit la surface.
    jamais = total <= 1e-30
    somme[jamais], total[jamais] = somme_cachee[jamais], total_cache[jamais]
    vu = total > 1e-30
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

    cartes = {}

    def profondeur(nom):
        if nom not in cartes:
            fichier = travail.profondeur / f"{nom}.npy"
            cartes[nom] = np.load(fichier) if fichier.exists() else None
        return cartes[nom]

    travail.textures.mkdir(exist_ok=True)
    couvertures = []
    for rang, surface in enumerate(scene["surfaces"]):
        avancement(rang, len(scene["surfaces"]), surface["nom"])
        image, couverture = texturer_surface(surface, vues, transfo, lire, profondeur)
        ecrire_image(travail.textures / f"{surface['nom']}.jpg", image, 85)
        if surface["type"] == "mur":
            couvertures.append(couverture)
        print(f"  {surface['nom']} : {couverture:.0%} couvert")
    travail.note(murs_couverts=f"{np.mean(couvertures):.0%}" if couvertures else "aucun")
