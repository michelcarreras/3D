"""Module Volume : fond les cartes de distance de toutes les images en une surface unique (fusion TSDF).

Entrées : redresse/ (COLMAP), profondeur/<image>.npy, scene.json (lieu seulement).
Sorties : volume/maillage.ply (repère COLMAP), volume/repere.json (passage vers la scène affichée).

Deux cas. Un lieu : on ne garde que les surfaces vues par plusieurs images. Un objet filmé en tournant
autour : on sculpte un bloc, tout ce qu'on a vu vide est retiré, ce qui donne une forme fermée, imprimable.
"""
import cv2
import mcubes
import numpy as np
import pycolmap

from commun import EchecEtape, avancement, ecrire_json, lire_json
from formes import rotation_vers_y, verticale
from scene import charger

VOXELS_MAX = 9_000_000


def sans_bords(carte, seuil=0.04):
    """Aux ruptures de profondeur, l'IA invente des pixels entre l'avant et le fond : on les écarte."""
    z = np.nan_to_num(carte, nan=1e9)
    saut = np.zeros(z.shape, bool)
    for axe in (0, 1):
        d = np.abs(np.diff(z, axis=axe)) > seuil * np.minimum(z.take(range(1, z.shape[axe]), axe),
                                                              z.take(range(z.shape[axe] - 1), axe))
        avant, apres = [(0, 0), (0, 0)], [(0, 0), (0, 0)]
        avant[axe], apres[axe] = (0, 1), (1, 0)
        saut |= np.pad(d, avant) | np.pad(d, apres)
    propre = carte.copy()
    propre[saut] = -1  # ni surface, ni vide : on n'en tire rien
    return propre


def fusionner(cartes, grille_axes, pas, loin_est_vide):
    """Distance signée tronquée de chaque petit cube à la surface, moyennée sur toutes les images."""
    xs, ys, zs = (a.astype(np.float32) for a in grille_axes)
    forme = (len(xs), len(ys), len(zs))
    somme, poids = np.zeros(forme, np.float32), np.zeros(forme, np.float32)
    tronque = 4 * pas
    tranche = max(1, 1_000_000 // (forme[1] * forme[2]))
    for rang, (vue, carte, vers_grille) in enumerate(cartes):
        avancement(rang, len(cartes) / 0.85, f"volume : image {rang + 1} sur {len(cartes)}")
        # vers_grille : (A, b) tels que position caméra = A @ position grille + b
        A, b = (np.asarray(m, np.float32) for m in vers_grille)
        K = vue["K"].astype(np.float32)
        h, w = carte.shape
        fx, fy = K[0, 0] * w / vue["largeur"], K[1, 1] * h / vue["hauteur"]
        cx, cy = K[0, 2] * w / vue["largeur"], K[1, 2] * h / vue["hauteur"]
        for debut in range(0, forme[0], tranche):
            x = xs[debut:debut + tranche][:, None, None]
            y, z = ys[None, :, None], zs[None, None, :]
            prof = A[2, 0] * x + A[2, 1] * y + A[2, 2] * z + b[2]
            devant = prof > pas
            inverse = 1 / np.where(devant, prof, 1)
            px = (fx * (A[0, 0] * x + A[0, 1] * y + A[0, 2] * z + b[0]) * inverse + cx)
            py = (fy * (A[1, 0] * x + A[1, 1] * y + A[1, 2] * z + b[1]) * inverse + cy)
            dedans = devant & (px >= 0) & (px < w) & (py >= 0) & (py < h)
            ou = np.flatnonzero(dedans)
            if not len(ou):
                continue
            d = carte[py.ravel()[ou].astype(np.int32), px.ravel()[ou].astype(np.int32)]
            if loin_est_vide:
                d = np.where(np.isnan(d), np.inf, d)
            ecart = d - prof.ravel()[ou]
            utile = (d > 0) & (ecart > -tronque)
            ou = ou[utile] + debut * forme[1] * forme[2]
            somme.ravel()[ou] += np.minimum(1, ecart[utile] / tronque)
            poids.ravel()[ou] += 1
    return somme, poids


def lisser(champ):
    for axe in range(3):
        champ = (champ + 0.5 * (np.roll(champ, 1, axe) + np.roll(champ, -1, axe))) / 2
    return champ


def morceaux(faces, sommets):
    """Numéro de morceau de chaque sommet (sommets reliés par des triangles)."""
    n = np.arange(sommets)
    while True:
        m = n.copy()
        bas = n[faces].min(1)
        for k in range(3):
            np.minimum.at(m, faces[:, k], bas)
        while True:
            suite = m[m]
            if (suite == m).all():
                break
            m = suite
        if (m == n).all():
            return n
        n = m


def compacter(points, faces):
    garde = np.zeros(len(points), bool)
    garde[faces] = True
    nouveau = np.cumsum(garde) - 1
    return points[garde], nouveau[faces]


def surface(somme, poids, grille_axes, pas, ferme):
    """Surface à distance nulle. Fermée (objet) : ce qui n'a jamais été vu est plein."""
    champ = np.where(poids > 0, somme / np.maximum(poids, 1), -1.0 if ferme else 1.0).astype(np.float32)
    champ = lisser(champ)
    if ferme:
        for axe in range(3):
            np.moveaxis(champ, axe, 0)[[0, -1]] = 1.0
    points, faces = mcubes.marching_cubes(champ, 0)
    if not len(faces):
        raise EchecEtape("Aucune surface n'a pu être reconstruite.")
    # PyMCubes tourne les triangles vers le côté négatif ; on les veut face au vide, côté caméras.
    faces = faces.astype(np.int64)[:, ::-1]
    if not ferme:
        # On efface ce qui sépare du vu et du jamais vu : ce ne sont pas des parois.
        limite = np.array(somme.shape) - 1
        bas = np.minimum(np.floor(points).astype(int), limite)
        haut = np.minimum(np.ceil(points).astype(int), limite)
        sur = (poids[tuple(bas.T)] >= 3) & (poids[tuple(haut.T)] >= 3)
        faces = faces[sur[faces].all(1)]
        if not len(faces):
            raise EchecEtape("Trop peu de surfaces ont été vues par plusieurs images.")
    qui = morceaux(faces, len(points))[faces[:, 0]]
    tailles = np.bincount(qui, minlength=len(points))
    faces = faces[qui == tailles.argmax()] if ferme else faces[tailles[qui] >= 600]
    points, faces = compacter(points, faces)
    origine = np.array([a[0] for a in grille_axes])
    return origine + points * pas, faces


def alleger(points, faces, cible):
    if len(faces) <= cible:
        return points, faces
    import fast_simplification
    p, f = fast_simplification.simplify(points.astype(np.float32), faces.astype(np.int32), 1 - cible / len(faces))
    return p.astype(float), f.astype(np.int64)


def ecrire_ply(chemin, points, faces):
    entete = ("ply\nformat binary_little_endian 1.0\n"
              f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
              f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n")
    t = np.empty(len(faces), dtype=[("n", "u1"), ("i", "<i4", 3)])
    t["n"], t["i"] = 3, faces
    with open(chemin, "wb") as f:
        f.write(entete.encode("ascii"))
        f.write(points.astype("<f4").tobytes())
        f.write(t.tobytes())


def ecrire_stl(chemin, points, faces):
    a, b, c = (points[faces[:, i]] for i in range(3))
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    t = np.zeros(len(faces), dtype=[("v", "<f4", (4, 3)), ("attr", "<u2")])
    t["v"] = np.stack([n, a, b, c], 1)
    with open(chemin, "wb") as f:
        f.write(b"objet".ljust(80) + np.uint32(len(faces)).tobytes())
        f.write(t.tobytes())


def cartes_utiles(travail):
    vues, points, _ = charger(travail)
    liste = []
    for vue in vues:
        chemin = travail.profondeur / f"{vue['nom']}.npy"
        if chemin.exists():
            liste.append((vue, sans_bords(np.load(chemin))))
    if len(liste) > 150:  # au-delà, le calcul s'allonge sans rien apporter
        liste = [liste[i] for i in np.linspace(0, len(liste) - 1, 150).astype(int)]
    return vues, points, liste


def axes_de_grille(bas, haut, pas_min):
    pas = max(pas_min, float(np.prod(haut - bas) / VOXELS_MAX) ** (1 / 3))
    return [np.arange(b, h + pas, pas) for b, h in zip(bas, haut)], pas


def construire(travail):
    if lire_json(travail.etat).get("objet"):
        construire_objet(travail)
    else:
        construire_lieu(travail)


def construire_lieu(travail):
    vues, _, liste = cartes_utiles(travail)
    scene = lire_json(travail.scene)
    t = scene["transfo"]
    M, origine, s = np.array(t["M"]), np.array(t["origine"]), t["echelle"]
    # La grille est dans le repère de la scène : mètres, sol à zéro. X_scene = s (M X - origine).
    coins = []
    for x in scene["surfaces"]:
        o, u, v = (np.array(x[c]) for c in "ouv")
        coins += [o, o + u, o + v, o + u + v]
    coins = np.array(coins)
    bas, haut = coins.min(0) - 0.3, coins.max(0) + 0.3
    bas[1], haut[1] = -0.25, min(max(haut[1], 2.4) + 0.3, 4.5)
    axes, pas = axes_de_grille(bas, haut, 0.025)
    cartes = []
    for vue, carte in liste:
        A = vue["R"] @ M.T  # cam = R X + t = (R M^T / s) X_scene + R M^T origine + t
        cartes.append((vue, np.where(carte > 0, carte * s, carte), (A, A @ origine * s + vue["t"] * s)))
    somme, poids = fusionner(cartes, axes, pas, loin_est_vide=False)
    avancement(0.87, 1, "volume : surface")
    points, faces = surface(somme, poids, axes, pas, ferme=False)
    points, faces = alleger(points, faces, 300_000)
    dossier = travail.racine / "volume"
    dossier.mkdir(exist_ok=True)
    ecrire_ply(dossier / "maillage.ply", (points / s + origine) @ M, faces)
    matrice = np.eye(4)
    matrice[:3, :3], matrice[:3, 3] = s * M, -s * origine
    murs = [x for x in scene["surfaces"] if x["type"] == "mur"]
    ecrire_json(dossier / "repere.json", dict(
        matrice=matrice.ravel().tolist(), depart=scene["depart"],
        collisions=[[m["o"][0], m["o"][2], m["o"][0] + m["u"][0], m["o"][2] + m["u"][2]] for m in murs]))
    travail.note(volume=f"{len(faces)} triangles, finesse {pas * 100:.1f} cm")


def plan_support(points, haut, tolerance, rng):
    """Plan à peu près horizontal le plus bas parmi les plus fournis : la table, pas le dessus de l'objet."""
    reste, plans = points, []
    for _ in range(4):
        if len(reste) < 60:
            break
        trios = reste[rng.integers(0, len(reste), (5000, 3))]  # beaucoup d'essais : la table est minoritaire
        normales = np.cross(trios[:, 1] - trios[:, 0], trios[:, 2] - trios[:, 0])
        longueurs = np.linalg.norm(normales, axis=1)
        normales = normales[longueurs > 0] / longueurs[longueurs > 0, None]
        origines = trios[longueurs > 0, 0]
        plat = np.abs(normales @ haut) > 0.9
        normales, origines = normales[plat], origines[plat]
        if not len(normales):
            break
        decalages = np.einsum("ij,ij->i", normales, origines)
        echantillon = reste[rng.choice(len(reste), min(3000, len(reste)), replace=False)]
        comptes = np.concatenate([(np.abs(echantillon @ normales[i:i + 500].T - decalages[i:i + 500]) < tolerance).sum(0)
                                  for i in range(0, len(normales), 500)])
        k = int(np.argmax(comptes))
        dedans = np.abs(reste @ normales[k] - decalages[k]) < tolerance
        groupe = reste[dedans]
        centre = groupe.mean(0)
        normale = np.linalg.svd(groupe - centre)[2][2]
        normale = normale if normale @ haut > 0 else -normale
        plans.append((float(centre @ haut), len(groupe), normale, centre))
        reste = reste[~dedans]
    solides = [p for p in plans if p[1] >= max(60, 0.06 * len(points))]
    return min(solides, key=lambda p: p[0])[2:] if solides else None


def cadrer_objet(vues, points):
    """Centre visé par toutes les prises de vue, rayon du volume à sculpter, verticale, hauteur du support."""
    centres = np.array([-v["R"].T @ v["t"] for v in vues])
    axes = np.array([v["R"][2] for v in vues])
    P = np.eye(3) - axes[:, :, None] * axes[:, None, :]
    vise = np.linalg.solve(P.sum(0), np.einsum("nij,nj->i", P, centres))
    recul = float(np.median(np.linalg.norm(centres - vise, axis=1)))
    # Demi-largeur du champ à la distance de l'objet, sur le petit côté de l'image.
    demi = np.median([min(v["largeur"] / v["K"][0, 0], v["hauteur"] / v["K"][1, 1]) / 2 for v in vues])
    rayon = recul * demi * 0.9
    haut = verticale(vues)
    ecart = points - vise
    pres = points[(np.linalg.norm(ecart - np.outer(ecart @ haut, haut), axis=1) < 1.5 * rayon)
                  & (np.abs(ecart @ haut) < 2 * rayon)]
    plan = plan_support(pres, haut, rayon / 60, np.random.default_rng(0))
    support = None
    if plan:
        haut, centre = plan  # le plan de la table donne une verticale plus sûre que les caméras
        support = float((centre - vise) @ haut)
    return vise, rayon, rotation_vers_y(haut), support


def construire_objet(travail):
    vues, points, liste = cartes_utiles(travail)
    vise, rayon, M, support = cadrer_objet(vues, points)
    # La grille est centrée sur l'objet, l'axe y vers le haut, en unités COLMAP.
    bas, haut = np.full(3, -rayon), np.full(3, rayon)
    if support is not None:
        bas[1] = support + rayon / 80  # juste au-dessus de la table : le dessous se referme à plat
    axes, pas = axes_de_grille(bas, haut, rayon / 110)
    cartes = []
    for vue, carte in liste:
        A = vue["R"] @ M.T
        cartes.append((vue, carte, (A, vue["R"] @ vise + vue["t"])))
    somme, poids = fusionner(cartes, axes, pas, loin_est_vide=True)
    avancement(0.87, 1, "volume : surface")
    p, faces = surface(somme, poids, axes, pas, ferme=True)
    p, faces = alleger(p, faces, 200_000)
    dossier = travail.racine / "volume"
    dossier.mkdir(exist_ok=True)
    ecrire_ply(dossier / "maillage.ply", p @ M + vise, faces)

    # Échelle : la vidéo ne la donne pas. Hauteur saisie par l'utilisateur, sinon 10 cm.
    etat = lire_json(travail.etat)
    hauteur = float(p[:, 1].max() - p[:, 1].min())
    cm = etat.get("hauteur_cm") or 10.0
    mm = (p - [0, p[:, 1].min(), 0]) * (cm * 10 / hauteur)
    ecrire_stl(travail.racine / "objet.stl", np.stack([mm[:, 0], -mm[:, 2], mm[:, 1]], 1), faces)  # z vers le haut
    # Pour l'affichage : l'objet fait 1 de haut, posé à zéro.
    k = 1 / hauteur
    matrice = np.eye(4)
    matrice[:3, :3] = k * M
    matrice[:3, 3] = -k * (M @ vise) - [0, k * p[:, 1].min(), 0]
    # Encombrement au sol : le plus petit rectangle, pas celui aligné sur la première prise de vue.
    cotes = sorted(cv2.minAreaRect(p[:, [0, 2]].astype(np.float32))[1], reverse=True)
    largeur = cotes[0] * k
    ecrire_json(dossier / "repere.json", dict(matrice=matrice.ravel().tolist(), orbite=dict(largeur=largeur)))
    a, b, c = (mm[faces[:, i]] for i in range(3))
    travail.note(volume=f"{len(faces)} triangles",
                 support="trouvé" if support is not None else "non trouvé (le dessous peut être faux)",
                 dimensions=f"hauteur {cm:g} cm" + ("" if etat.get("hauteur_cm") else " (par défaut, à corriger)")
                            + f", emprise {cotes[0] * k * cm:.1f} x {cotes[1] * k * cm:.1f} cm",
                 volume_cm3=round(abs(np.einsum("ij,ij->", a, np.cross(b, c))) / 6000, 1), stl="objet.stl")
