"""Module Formes : déduit du nuage de points la verticale, le sol, les murs et le plafond.

Repère de sortie : y vers le haut, sol à y = 0, mètres supposés (hauteur du téléphone = 1,45 m).
"""
import numpy as np

from commun import EchecEtape, ecrire_json
from scene import charger

HAUTEUR_TELEPHONE = 1.45


def verticale(vues):
    """Les axes « droite » du téléphone restent horizontaux même quand on vise le sol."""
    droites = np.array([v["R"][0] for v in vues])
    haut_moyen = -np.array([v["R"][1] for v in vues]).mean(0)
    haut_moyen /= np.linalg.norm(haut_moyen)
    valeurs, vecteurs = np.linalg.eigh(droites.T @ droites / len(droites))
    haut = vecteurs[:, 0]
    if haut @ haut_moyen < 0:
        haut = -haut
    # Sans assez de rotation autour de la verticale, cette estimation est instable.
    if valeurs[1] < 0.05 or haut @ haut_moyen < 0.85:
        return haut_moyen
    return haut


def rotation_vers_y(haut):
    x = np.cross(haut, [0, 0, 1.0] if abs(haut[2]) < 0.9 else [1.0, 0, 0])
    x /= np.linalg.norm(x)
    z = np.cross(x, haut)
    return np.stack([x, haut, z])


def pic_horizontal(hauteurs, pas, en_bas):
    """Hauteur du plan horizontal le plus marqué, en partant d'une extrémité."""
    if len(hauteurs) < 30:
        return None
    bords = np.arange(hauteurs.min() - pas, hauteurs.max() + 2 * pas, pas)
    compte, _ = np.histogram(hauteurs, bords)
    lisse = np.convolve(compte, [1, 2, 1], "same") / 4
    seuil = max(10, 0.30 * lisse.max())
    indices = range(len(lisse)) if en_bas else range(len(lisse) - 1, -1, -1)
    for i in indices:
        if lisse[i] >= seuil and lisse[i] >= lisse[max(0, i - 2):i + 3].max():
            proches = hauteurs[np.abs(hauteurs - (bords[i] + pas / 2)) < pas]
            return float(np.median(proches))
    return None


def droite_ransac(xz, rng, seuil, essais=600):
    i = rng.integers(0, len(xz), (essais, 2))
    a, b = xz[i[:, 0]], xz[i[:, 1]]
    d = b - a
    longueur = np.linalg.norm(d, axis=1)
    ok = longueur > 0.4
    if not ok.any():
        return None
    a, d = a[ok], d[ok] / longueur[ok, None]
    normales = np.stack([-d[:, 1], d[:, 0]], 1)
    ecarts = np.abs(normales @ xz.T - (normales * a).sum(1)[:, None])
    meilleur = int((ecarts < seuil).sum(1).argmax())
    return ecarts[meilleur] < seuil


def ajuster(xz):
    centre = xz.mean(0)
    _, _, vt = np.linalg.svd(xz - centre, full_matrices=False)
    direction, normale = vt[0], vt[1]
    return centre, direction, normale


def plus_long_troncon(s, trou=0.7):
    ordre = np.sort(s)
    coupes = np.flatnonzero(np.diff(ordre) > trou) + 1
    morceaux = np.split(ordre, coupes)
    plus = max(morceaux, key=len)
    return float(np.percentile(plus, 1)), float(np.percentile(plus, 99))


def part_traversante(a, b, cameras, points):
    """Part des lignes de vue caméra-point qui traversent le segment de mur."""
    d = b - a
    n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
    cote_cam = (cameras - a) @ n
    cote_pt = (points - a) @ n
    derriere = (cote_cam * cote_pt < 0) & (np.abs(cote_pt) > 0.25)
    if not derriere.any():
        return 0.0
    t = cote_cam / np.where(cote_cam == cote_pt, 1e-9, cote_cam - cote_pt)
    croisement = cameras + (points - cameras) * t[:, None]
    u = (croisement - a) @ d / (d @ d)
    return float((derriere & (u > 0.05) & (u < 0.95)).mean())


def double_de(a, b, murs):
    """Un nuage épais donne plusieurs droites pour le même mur : presque parallèles, proches et superposées."""
    d = (b - a) / np.linalg.norm(b - a)
    for m in murs:
        e = m["b"] - m["a"]
        longueur = np.linalg.norm(e)
        e = e / longueur
        if abs(d[0] * e[1] - d[1] * e[0]) > 0.2:  # plus de 12 degrés
            continue
        milieu = (a + b) / 2 - m["a"]
        if abs(milieu[0] * e[1] - milieu[1] * e[0]) > 0.45:
            continue
        debut, fin = sorted([(a - m["a"]) @ e, (b - m["a"]) @ e])
        if min(fin, longueur) - max(debut, 0) > 0.5 * (fin - debut):
            return True
    return False


def murs_detectes(xz, hauteurs, cam_xz_par_point, rng):
    reste = np.arange(len(xz))
    total = len(xz)
    murs = []
    essais = 0
    while len(reste) > 40 and len(murs) < 12 and essais < 40:
        essais += 1
        masque = droite_ransac(xz[reste], rng, 0.06)
        if masque is None or masque.sum() < max(40, 0.025 * total):
            break
        choisis = reste[masque]
        centre, direction, normale = ajuster(xz[choisis])
        s = (xz[choisis] - centre) @ direction
        s0, s1 = plus_long_troncon(s)
        dans = choisis[(s >= s0) & (s <= s1)]
        reste = reste[~masque]
        if len(dans) < 30 or s1 - s0 < 0.8:
            continue
        etendue = np.percentile(hauteurs[dans], 95) - np.percentile(hauteurs[dans], 5)
        if etendue < 0.6:  # trop plat pour un mur : table, bord de meuble
            continue
        a, b = centre + s0 * direction, centre + s1 * direction
        if double_de(a, b, murs) or part_traversante(a, b, cam_xz_par_point, xz) > 0.03:
            continue
        murs.append(dict(a=a, b=b, points=len(dans), devine=False,
                         haut=float(np.percentile(hauteurs[dans], 98))))
    return murs


def axes_dominants(murs, cameras):
    if murs:
        angles = np.array([np.arctan2(*(m["b"] - m["a"])[::-1]) for m in murs])
        poids = np.array([m["points"] for m in murs])
        theta = np.arctan2((poids * np.sin(4 * angles)).sum(), (poids * np.cos(4 * angles)).sum()) / 4
    else:
        _, direction, _ = ajuster(cameras)
        theta = np.arctan2(direction[1], direction[0])
    u = np.array([np.cos(theta), np.sin(theta)])
    return u, np.array([-u[1], u[0]])


def fermer(murs, xz, cameras, plafond):
    """Ajoute, sur chaque côté sans mur trouvé, un mur « deviné » à la limite de ce qui a été vu."""
    u, v = axes_dominants(murs, cameras)
    base = np.stack([u, v])
    p = xz @ base.T
    c = cameras @ base.T
    bas = np.minimum(np.percentile(p, 2, axis=0), c.min(0) - 0.4)
    haut = np.maximum(np.percentile(p, 98, axis=0), c.max(0) + 0.4)
    for axe in (0, 1):
        autre = 1 - axe
        for limite, signe in ((bas, -1), (haut, 1)):
            couvert = 0.0
            for m in murs:
                a, b = base @ m["a"], base @ m["b"]
                parallele = abs(a[axe] - b[axe]) < 0.35 * abs(a[autre] - b[autre])
                if parallele and abs((a[axe] + b[axe]) / 2 - limite[axe]) < 0.8:
                    couvert += abs(a[autre] - b[autre])
            if couvert >= 0.45 * (haut[autre] - bas[autre]):
                continue
            a, b = np.zeros(2), np.zeros(2)
            a[axe] = b[axe] = limite[axe] + 0.05 * signe
            a[autre], b[autre] = bas[autre], haut[autre]
            murs.append(dict(a=base.T @ a, b=base.T @ b, points=0, devine=True, haut=plafond or 2.4))
    coins = [base.T @ np.array(q) for q in
             ([bas[0] - .1, bas[1] - .1], [haut[0] + .1, bas[1] - .1],
              [haut[0] + .1, haut[1] + .1], [bas[0] - .1, haut[1] + .1])]
    return murs, coins


def raccorder(murs, portee=0.6):
    """Prolonge ou raccourcit chaque bout de mur jusqu'au mur voisin qu'il frôle, pour fermer les coins."""
    origine = [(m["a"].copy(), m["b"].copy()) for m in murs]
    for i, m in enumerate(murs):
        for bout, autre in (("a", "b"), ("b", "a")):
            p, d = origine[i][bout == "b"], origine[i][bout == "b"] - origine[i][autre == "b"]
            d = d / np.linalg.norm(d)
            meilleur = None
            for j, (c, e) in enumerate(origine):
                f = e - c
                det = d[0] * -f[1] + f[0] * d[1]
                if j == i or abs(det) < 0.5 * np.linalg.norm(f):  # presque parallèles
                    continue
                t, u = np.linalg.solve(np.stack([d, -f], 1), c - p)
                marge = portee / np.linalg.norm(f)
                if abs(t) <= portee and -marge <= u <= 1 + marge and (meilleur is None or abs(t) < abs(meilleur)):
                    meilleur = t
            if meilleur is not None:
                m[bout] = p + meilleur * d
    return murs


def caler_sur_mesures(murs, mesures, cameras):
    """Sur un mur uni, l'IA sait qu'il y a un mur mais le place mal. La géométrie mesurée, elle, s'arrête
    au pied et au sommet du mur : quand un mur n'a presque aucun point mesuré, on le ramène à cette limite."""
    xz = mesures[:, [0, 2]]
    for m in murs:
        d = m["b"] - m["a"]
        longueur = np.linalg.norm(d)
        d = d / longueur
        n = np.array([-d[1], d[0]])
        if np.median((cameras - m["a"]) @ n) > 0:  # n pointe vers l'extérieur
            n = -n
        s, ecart = (xz - m["a"]) @ d, (xz - m["a"]) @ n
        travee = (s > 0.2) & (s < longueur - 0.2)
        sur_le_mur = travee & (np.abs(ecart) < 0.15) & (mesures[:, 1] > 0.3) & (mesures[:, 1] < 2.0)
        if sur_le_mur.sum() >= max(40, 0.01 * len(xz)) or travee.sum() < 100:
            continue
        limite = max(np.percentile(ecart[travee], 98), ((cameras - m["a"]) @ n).max() + 0.4)
        if abs(limite) < 1.0:
            m["a"], m["b"] = m["a"] + limite * n, m["b"] + limite * n
    return murs


def analyser(vues, points, graine=1, mesures=None):
    if len(points) < 200:
        raise EchecEtape(f"Trop peu de points en relief ({len(points)}) pour deviner les murs.")
    rng = np.random.default_rng(graine)
    centres = np.array([-v["R"].T @ v["t"] for v in vues])
    M = rotation_vers_y(verticale(vues))
    pts, cams = points @ M.T, centres @ M.T

    # Unité provisoire : distance médiane des caméras aux points, supposée de 2 m.
    milieu = np.median(cams, 0)
    echelle = 2.0 / np.median(np.linalg.norm(pts - np.median(pts, 0), axis=1))
    hauteur_cam = np.median(cams[:, 1])
    sous = pts[pts[:, 1] < hauteur_cam - 0.4 / echelle, 1]
    sol = pic_horizontal(sous * echelle, 0.05, en_bas=True)
    sol_trouve = sol is not None
    if sol_trouve:
        sol /= echelle
    else:
        sol = float(np.percentile(pts[:, 1], 3))
    if hauteur_cam - sol <= 0:
        raise EchecEtape("Impossible de trouver le sol : le téléphone semble être sous les objets filmés.")
    echelle = HAUTEUR_TELEPHONE / (hauteur_cam - sol)

    origine = np.array([milieu[0], sol, milieu[2]])
    pts = (pts - origine) * echelle
    cams = (cams - origine) * echelle
    # monde COLMAP -> scène : X_scene = echelle * (M X - origine)
    transfo = dict(M=M, origine=origine, echelle=float(echelle))

    plafond = pic_horizontal(pts[pts[:, 1] > HAUTEUR_TELEPHONE + 0.5, 1], 0.05, en_bas=False)
    if plafond is not None and not 1.9 < plafond < 4.5:
        plafond = None

    utiles = (pts[:, 1] > 0.15) & (pts[:, 1] < (plafond - 0.15 if plafond else 4.0))
    utiles &= np.linalg.norm(pts[:, [0, 2]], axis=1) < 25
    xz, hauteurs = pts[utiles][:, [0, 2]], pts[utiles][:, 1]
    cam_xz = cams[:, [0, 2]]
    cam_par_point = cam_xz[rng.integers(0, len(cam_xz), len(xz))]
    if len(xz) < 100:
        raise EchecEtape("Trop peu de points à hauteur de mur.")
    murs = murs_detectes(xz, hauteurs, cam_par_point, rng)
    nb_trouves = len(murs)
    limites = xz
    if mesures is not None:
        mesurees = (mesures @ M.T - origine) * echelle
        murs = caler_sur_mesures(murs, mesurees, cam_xz)
        # La limite du lieu reste celle des points mesurés, pas des distances estimées.
        haut_y = mesurees[:, 1]
        choix = (haut_y > 0.15) & (haut_y < (plafond - 0.15 if plafond else 4.0))
        choix &= np.linalg.norm(mesurees[:, [0, 2]], axis=1) < 25
        limites = mesurees[choix][:, [0, 2]]
    murs, coins = fermer(murs, limites, cam_xz, plafond)
    # Les distances estimées sont plus floues : les bouts de mur débordent davantage.
    murs = raccorder(murs, 0.6 if mesures is None else 0.9)
    hauteur_murs = plafond or float(np.clip(max([m["haut"] for m in murs if not m["devine"]], default=2.4), 2.0, 3.5))
    return dict(transfo=transfo, points=pts, cameras=cams, sol_trouve=sol_trouve, plafond=plafond,
                murs=murs, coins=coins, hauteur=hauteur_murs, nb_trouves=nb_trouves)


def surfaces(res):
    """Rectangles à texturer : origine en haut à gauche, puis les deux côtés."""
    liste = []
    h = res["hauteur"]
    cam_xz = res["cameras"][:, [0, 2]]
    for i, m in enumerate(res["murs"]):
        a, b = m["a"], m["b"]
        d = b - a
        n = np.array([-d[1], d[0]])
        # La face visible regarde les caméras ; « u » va de gauche à droite vu depuis elles.
        if np.median((cam_xz - a) @ n) < 0:
            n = -n
        if np.cross([d[0], 0, d[1]], [0, -1.0, 0]) @ [n[0], 0, n[1]] > 0:
            a, b, d = b, a, -d
        n = n / np.linalg.norm(n)
        liste.append(dict(nom=f"mur{i + 1}", type="mur", devine=m["devine"],
                          o=[a[0], h, a[1]], u=[d[0], 0, d[1]], v=[0, -h, 0], n=[n[0], 0, n[1]]))
    coins = np.array(res["coins"])
    c0, c1, _, c3 = coins
    for nom, y, normale, trouve in (("sol", 0.0, 1.0, res["sol_trouve"]),
                                    ("plafond", res["plafond"], -1.0, res["plafond"] is not None)):
        if y is None:
            continue
        liste.append(dict(nom=nom, type=nom, devine=not trouve,
                          o=[c0[0], y, c0[1]], u=[c1[0] - c0[0], 0, c1[1] - c0[1]],
                          v=[c3[0] - c0[0], 0, c3[1] - c0[1]], n=[0, normale, 0]))
    return liste


def construire(travail):
    vues, points, couleurs = charger(travail)
    dense = travail.profondeur / "nuage.npz"
    mesures = None
    if dense.exists():  # mode avec IA : le nuage estimé couvre aussi les surfaces unies
        mesures = points
        with np.load(dense) as nuage:
            points = np.concatenate([nuage["points"], points])
            couleurs = np.concatenate([nuage["couleurs"], couleurs])
    res = analyser(vues, points, mesures=mesures)
    liste = surfaces(res)
    pts, cams = res["points"], res["cameras"]
    proches = np.flatnonzero((np.abs(pts[:, [0, 2]]) < 25).all(1) & (np.abs(pts[:, 1]) < 8))
    maximum = 80000 if dense.exists() else 30000
    if len(proches) > maximum:
        proches = np.random.default_rng(0).choice(proches, maximum, replace=False)
    # Départ : la prise de vue la plus centrale, en regardant dans sa direction.
    k = int(np.linalg.norm(cams[:, [0, 2]] - np.median(cams[:, [0, 2]], 0), axis=1).argmin())
    avant = res["transfo"]["M"] @ vues[k]["R"][2]
    donnees = dict(
        transfo={c: np.asarray(v).tolist() for c, v in res["transfo"].items()},
        surfaces=[{c: (np.asarray(v).tolist() if c in "ouvn" else v) for c, v in s.items()} for s in liste],
        depart=dict(x=float(cams[k, 0]), z=float(cams[k, 2]), cap=float(np.arctan2(-avant[0], -avant[2]))),
        points=np.round(pts[proches], 3).tolist(),
        couleurs=couleurs[proches].tolist(),
    )
    ecrire_json(travail.scene, donnees)
    trouves = res["nb_trouves"]
    devines = len(res["murs"]) - trouves
    largeur = np.linalg.norm(res["coins"][1] - res["coins"][0])
    profondeur = np.linalg.norm(res["coins"][3] - res["coins"][0])
    travail.note(sol="trouvé" if res["sol_trouve"] else "deviné", murs_trouves=trouves, murs_devines=devines,
                 plafond=f"trouvé à {res['plafond']:.1f} m" if res["plafond"] else "non trouvé",
                 emprise=f"environ {largeur:.1f} m x {profondeur:.1f} m")
    print(f"Sol {'trouvé' if res['sol_trouve'] else 'deviné'}, {trouves} mur(s) trouvé(s), {devines} deviné(s).")
