"""Module Profondeur (mode « avec IA locale ») : distance de chaque pixel, estimée par un petit modèle.

Depth Anything V2 Small (Apache 2.0), exécuté sur le processeur par ONNX Runtime. Le modèle ne donne que des
distances relatives : chaque image est recalée sur les points que COLMAP a mesurés par géométrie.
Sorties : profondeur/<image>.npy (distances, unités COLMAP) et profondeur/nuage.npz (nuage dense filtré).
"""
import hashlib
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pycolmap

from commun import EchecEtape, avancement, lire_image
from scene import charger

URL = "https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/v2.0.0/depth_anything_v2_vits_dynamic.onnx"
EMPREINTE = "46c4e8eeda3a27f34701831b6a2ec7753d7b38779b215acb5633424703deed8f"
GRAND_COTE = 700


def modele(moteurs):
    chemin = Path(moteurs) / "depth_anything_v2_small.onnx"
    if not chemin.exists():
        print("Téléchargement du modèle de profondeur (99 Mo, une seule fois)...", flush=True)
        chemin.parent.mkdir(exist_ok=True)
        partiel = chemin.with_suffix(".partiel")
        urllib.request.urlretrieve(URL, partiel, lambda blocs, bloc, total: blocs % 64 or avancement(
            blocs * bloc, total, "téléchargement du modèle (une seule fois)"))
        if hashlib.sha256(partiel.read_bytes()).hexdigest() != EMPREINTE:
            partiel.unlink()
            raise EchecEtape("Le modèle téléchargé n'est pas celui attendu. Relance pour le télécharger de nouveau.")
        partiel.replace(chemin)
    return chemin


def ouvrir(chemin):
    try:
        import onnxruntime
    except ImportError as e:
        raise EchecEtape("Le moteur de l'IA ne démarre pas. Installe https://aka.ms/vs/17/release/vc_redist.x64.exe "
                         f"puis relance. (Détail : {e})") from e
    return onnxruntime.InferenceSession(chemin.read_bytes(), providers=["CPUExecutionProvider"])


def estimer(session, image):
    """Proximité relative (grand = proche), à la taille de travail du modèle."""
    h, w = image.shape[:2]
    f = GRAND_COTE / max(h, w)
    taille = (round(w * f / 14) * 14, round(h * f / 14) * 14)
    x = cv2.cvtColor(cv2.resize(image, taille, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    x = (x.astype(np.float32) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    return session.run(None, {session.get_inputs()[0].name: x})[0][0]


def recaler(proximite, distances, rng):
    """Cherche a et b tels que 1/distance = a * proximité + b, en ignorant les points aberrants."""
    cible = 1 / distances
    i = rng.integers(0, len(cible), (300, 2))
    d1, d2 = proximite[i[:, 0]], proximite[i[:, 1]]
    valides = np.abs(d1 - d2) > 1e-3 * (np.ptp(proximite) + 1e-9)
    if not valides.any():
        return None
    a = (cible[i[valides, 0]] - cible[i[valides, 1]]) / (d1 - d2)[valides]
    b = cible[i[valides, 0]] - a * d1[valides]
    a, b = a[a > 0], b[a > 0]
    if not len(a):
        return None
    predit = a[:, None] * proximite + b[:, None]
    bons = np.abs(predit * distances - 1) < 0.08
    k = int(bons.sum(1).argmax())
    m = bons[k]
    if m.sum() < 15:
        return None
    A = np.stack([proximite[m], np.ones(m.sum())], 1) * distances[m, None]
    (a, b), *_ = np.linalg.lstsq(A, np.ones(m.sum()), rcond=None)
    ecart = np.median(np.abs(1 / np.clip(a * proximite + b, 1e-9, None) - distances) / distances)
    return float(a), float(b), float(ecart)


def corriger(carte, pixels, distances):
    """Le calage d'un seul bloc laisse des erreurs de plusieurs centimètres, qui dédoublent les murs.
    On étire chaque carte par une grille lisse pour qu'elle passe par les points mesurés.
    pixels : positions dans la carte ; distances : mesurées en ces points."""
    h, w = carte.shape
    nx, ny = (33, 19) if w >= h else (19, 33)
    x, y = np.clip(pixels[:, 0], 0, w - 1.001), np.clip(pixels[:, 1], 0, h - 1.001)
    ici = carte[y.astype(int), x.astype(int)]
    ok = np.isfinite(ici) & (distances > 0)
    if ok.sum() < 20:
        return carte
    rapport = np.log(distances[ok] / ici[ok])
    gx, gy = x[ok] / (w - 1) * (nx - 1), y[ok] / (h - 1) * (ny - 1)
    ix, iy = np.minimum(gx.astype(int), nx - 2), np.minimum(gy.astype(int), ny - 2)
    fx, fy = gx - ix, gy - iy
    colonnes = np.stack([iy * nx + ix, iy * nx + ix + 1, (iy + 1) * nx + ix, (iy + 1) * nx + ix + 1], 1)
    valeurs = np.stack([(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy], 1)
    # Lissage : deux nœuds voisins doivent rester proches.
    rang = np.arange(nx * ny).reshape(ny, nx)
    a = np.concatenate([rang[:, :-1].ravel(), rang[:-1].ravel()])
    b = np.concatenate([rang[:, 1:].ravel(), rang[1:].ravel()])
    lissage = np.zeros((nx * ny, nx * ny))
    np.add.at(lissage, (a, a), 0.3), np.add.at(lissage, (b, b), 0.3)
    np.add.at(lissage, (a, b), -0.3), np.add.at(lissage, (b, a), -0.3)
    lissage += 1e-4 * np.eye(nx * ny)
    force = np.ones(len(rapport))
    for _ in range(3):  # les points qui s'écartent beaucoup pèsent moins au tour suivant
        normal, second = lissage.copy(), np.zeros(nx * ny)
        np.add.at(normal, (colonnes[:, :, None], colonnes[:, None, :]),
                  force[:, None, None] * valeurs[:, :, None] * valeurs[:, None, :])
        np.add.at(second, colonnes, valeurs * (force * rapport)[:, None])
        noeuds = np.linalg.solve(normal, second)
        ecart = np.abs((noeuds[colonnes] * valeurs).sum(1) - rapport)
        force = np.minimum(1, 0.02 / np.maximum(ecart, 1e-9))
    grille = noeuds.reshape(ny, nx).astype(np.float32)
    champ = cv2.remap(grille, *np.meshgrid(np.linspace(0, nx - 1, w, dtype=np.float32),
                                           np.linspace(0, ny - 1, h, dtype=np.float32)), cv2.INTER_LINEAR)
    return (carte * np.exp(champ)).astype(np.float32)


def observations(rec, image):
    """Pixels et distances des points mesurés visibles dans cette image."""
    pixels, points = [], []
    for p in image.points2D:
        if p.has_point3D():
            pixels.append(p.xy)
            points.append(rec.points3D[p.point3D_id].xyz)
    if not points:
        return np.empty((0, 2)), np.empty(0)
    pose = image.cam_from_world()
    z = np.array(points) @ np.array(pose.rotation.matrix())[2] + pose.translation[2]
    pixels = np.array(pixels)
    return pixels[z > 0], z[z > 0]


def nuage_dense(vues, cartes, images):
    """Remonte les pixels dans l'espace et ne garde que ceux que d'autres vues confirment."""
    centres = np.array([-v["R"].T @ v["t"] for v in vues])
    axes = np.array([v["R"][2] for v in vues])
    tous, couleurs, medianes = [], [], []
    for i, v in enumerate(vues):
        if v["nom"] not in cartes:
            continue
        z = cartes[v["nom"]]
        h, w = z.shape
        ys, xs = np.mgrid[3:h:6, 3:w:6]
        zz = z[ys, xs]
        ok = np.isfinite(zz)
        px = (xs[ok] + 0.5) * v["largeur"] / w
        py = (ys[ok] + 0.5) * v["hauteur"] / h
        K = v["K"]
        rayons = np.stack([(px - K[0, 2]) / K[0, 0], (py - K[1, 2]) / K[1, 1], np.ones_like(px)], 1)
        monde = (rayons * zz[ok][:, None] - v["t"]) @ v["R"]
        # Voisines : les vues proches qui regardent à peu près du même côté, sauf les quasi identiques.
        distance = np.linalg.norm(centres - centres[i], axis=1)
        candidates = [j for j in np.argsort(distance) if j != i and axes[j] @ axes[i] > 0.6 and vues[j]["nom"] in cartes]
        accords = np.zeros(len(monde), int)
        for j in candidates[1:12:2]:
            u = vues[j]
            cam = monde @ u["R"].T + u["t"]
            d = cam[:, 2]
            autre = cartes[u["nom"]]
            qx = (u["K"][0, 0] * cam[:, 0] / np.maximum(d, 1e-9) + u["K"][0, 2]) * autre.shape[1] / u["largeur"]
            qy = (u["K"][1, 1] * cam[:, 1] / np.maximum(d, 1e-9) + u["K"][1, 2]) * autre.shape[0] / u["hauteur"]
            dedans = (d > 0) & (qx >= 0) & (qx < autre.shape[1] - 0.5) & (qy >= 0) & (qy < autre.shape[0] - 0.5)
            mesure = np.full(len(monde), np.nan)
            mesure[dedans] = autre[qy[dedans].astype(int), qx[dedans].astype(int)]
            accords += np.abs(d - mesure) < 0.06 * mesure
        garde = accords >= 2
        image = images[v["nom"]]
        tous.append(monde[garde])
        couleurs.append(image[py[garde].astype(int), px[garde].astype(int), ::-1])
        medianes.append(np.median(zz[ok]) if ok.any() else 0)
    if not tous:
        return np.empty((0, 3)), np.empty((0, 3), np.uint8)
    points, couleurs = np.concatenate(tous), np.concatenate(couleurs)
    if not len(points):
        return points, couleurs
    # Un point par petit cube, pour que les surfaces souvent filmées ne pèsent pas plus que les autres.
    cube = np.median(medianes) * 0.015
    _, premiers = np.unique(np.floor(points / cube).astype(np.int64), axis=0, return_index=True)
    return points[premiers], couleurs[premiers]


def calculer(travail, moteurs):
    session = ouvrir(modele(moteurs))
    travail.profondeur.mkdir(exist_ok=True)
    rec = pycolmap.Reconstruction(travail.redresse / "sparse")
    par_nom = {rec.images[i].name: rec.images[i] for i in rec.reg_image_ids()}
    vues, _, _ = charger(travail)
    rng = np.random.default_rng(0)
    cartes, images, ecarts = {}, {}, []
    for rang, v in enumerate(vues, 1):
        # Le dernier dixième de l'étape revient à l'assemblage du nuage.
        avancement(rang - 1, len(vues) / 0.9, f"image {rang} sur {len(vues)}")
        image = lire_image(travail.redresse / "images" / v["nom"])
        pixels, distances = observations(rec, par_nom[v["nom"]])
        if len(distances) < 15:
            continue
        sortie, note = travail.profondeur / f"{v['nom']}.npy", travail.profondeur / f"{v['nom']}.ecart"
        if note.exists():  # déjà calculée avant une interruption
            cartes[v["nom"]], images[v["nom"]] = np.load(sortie), image
            ecarts.append(float(note.read_text()))
            continue
        proximite = estimer(session, image)
        h, w = proximite.shape
        x = np.clip((pixels[:, 0] * w / v["largeur"]).astype(int), 0, w - 1)
        y = np.clip((pixels[:, 1] * h / v["hauteur"]).astype(int), 0, h - 1)
        ajustement = recaler(proximite[y, x].astype(float), distances, rng)
        if ajustement is None:
            continue
        a, b, ecart = ajustement
        loin = 3 * np.percentile(distances, 98)
        inverse = a * proximite + b
        carte = np.where(inverse > 1 / loin, 1 / np.maximum(inverse, 1 / loin), np.nan).astype(np.float32)
        carte = corriger(carte, np.stack([pixels[:, 0] * w / v["largeur"], pixels[:, 1] * h / v["hauteur"]], 1),
                         distances)
        np.save(sortie, carte)
        note.write_text(str(ecart))  # écrit en dernier : sa présence dit que la carte est entière
        cartes[v["nom"]], images[v["nom"]] = carte, image
        ecarts.append(ecart)
        if rang % 20 == 0 or rang == len(vues):
            print(f"  {rang} images sur {len(vues)}", flush=True)
    if len(cartes) < 8:
        raise EchecEtape("Trop peu d'images ont pu être recalées pour l'estimation des distances.")
    avancement(9, 10, "assemblage du nuage de points")
    points, couleurs = nuage_dense(vues, cartes, images)
    np.savez_compressed(travail.profondeur / "nuage.npz", points=points, couleurs=couleurs)
    travail.note(profondeurs_calees=len(cartes), ecart_profondeur=f"{np.median(ecarts):.1%}",
                 points_denses=len(points))
    print(f"{len(points)} points en relief estimés.")
