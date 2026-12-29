"""Fabrique la vidéo d'une pièce de synthèse aux dimensions connues (vérité terrain).

Pièce de 5 m x 4 m, 2,5 m de haut, une table. Le téléphone, à 1,45 m, fait le tour en visant le mur d'en face.
Options : --nu (un mur blanc et uni), --large (objectif ultra grand-angle x0,5 avec déformation),
--dur (images flouées, bruitées, peu contrastées). Usage : piece_synthese.py sortie.mp4 [options]
"""
import sys

import cv2
import numpy as np

W, H, F = 1280, 720, 760.0


def texture(graine, w, h, uni=False):
    rng = np.random.default_rng(graine)
    fond = rng.integers(120, 220, 3)
    if uni:
        return np.full((h, w, 3), 232, np.uint8)
    bruit = cv2.resize(rng.normal(0, 14, (h // 6, w // 6)).astype(np.float32), (w, h))
    img = np.clip(fond + bruit[..., None] + rng.normal(0, 5, (h, w, 1)), 0, 255).astype(np.uint8)
    for _ in range(int(w * h / 14000)):
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        c = [int(v) for v in rng.integers(0, 255, 3)]
        if rng.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + int(rng.integers(8, 60)), y + int(rng.integers(8, 60))), c, -1)
        else:
            cv2.putText(img, chr(int(rng.integers(65, 91))), (x, y), 0, float(rng.uniform(.6, 2)), c, 3)
    return img


def rect(o, u, v, graine, uni=False):
    o, u, v = (np.array(a, float) for a in (o, u, v))
    tw, th = int(np.linalg.norm(u) * 220), int(np.linalg.norm(v) * 220)
    return o, u, v, texture(graine, tw, th, uni)


def scene(nu):
    X, Z, Y = 5.0, 4.0, 2.5
    s = [rect((0, Y, 0), (X, 0, 0), (0, -Y, 0), 1), rect((X, Y, 0), (0, 0, Z), (0, -Y, 0), 2, nu),
         rect((X, Y, Z), (-X, 0, 0), (0, -Y, 0), 3), rect((0, Y, Z), (0, 0, -Z), (0, -Y, 0), 4),
         rect((0, 0, 0), (X, 0, 0), (0, 0, Z), 5), rect((0, Y, 0), (X, 0, 0), (0, 0, Z), 6)]
    # table
    s += [rect((2, .75, 1.6), (1.2, 0, 0), (0, 0, .8), 7), rect((2, .75, 2.4), (1.2, 0, 0), (0, -.75, 0), 8),
          rect((3.2, .75, 1.6), (-1.2, 0, 0), (0, -.75, 0), 9), rect((2, .75, 1.6), (0, 0, .8), (0, -.75, 0), 10),
          rect((3.2, .75, 2.4), (0, 0, -.8), (0, -.75, 0), 11)]
    return s


def directions(large):
    """Direction de chaque pixel dans le repère de la caméra, pour un objectif normal ou ultra grand-angle."""
    xs, ys = np.meshgrid(np.arange(W) - W / 2, np.arange(H) - H / 2)
    if not large:
        return (xs / F).astype(np.float64), (ys / F).astype(np.float64)
    K = np.array([[470.0, 0, W / 2], [0, 470.0, H / 2], [0, 0, 1]])
    px = np.stack([xs + W / 2, ys + H / 2], -1).reshape(-1, 1, 2).astype(np.float64)
    n = cv2.undistortPoints(px, K, np.array([-0.08, 0.008, 0, 0])).reshape(H, W, 2)
    return n[..., 0], n[..., 1]


def rendre(surfaces, pos, avant, rayons):
    droite = np.cross(avant, [0, 1.0, 0])
    droite /= np.linalg.norm(droite)
    bas = np.cross(avant, droite)
    xs, ys = rayons
    d = avant + xs[..., None] * droite + ys[..., None] * bas
    prof = np.full((H, W), np.inf)
    img = np.zeros((H, W, 3), np.uint8)
    for o, u, v, tex in surfaces:
        n = np.cross(u, v)
        den = d @ n
        t = ((o - pos) @ n) / np.where(np.abs(den) < 1e-9, 1e-9, den)
        p = pos + t[..., None] * d - o
        a, b = p @ u / (u @ u), p @ v / (v @ v)
        m = (t > 0.05) & (t < prof) & (a >= 0) & (a <= 1) & (b >= 0) & (b <= 1)
        if not m.any():
            continue
        c = cv2.remap(tex, (a * (tex.shape[1] - 1)).astype(np.float32), (b * (tex.shape[0] - 1)).astype(np.float32),
                      cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        img[m], prof[m] = c[m], t[m]
    return img


def chemin(n):
    """Rectangle arrondi à 0,9 m des murs ; le regard vise le mur d'en face en balayant."""
    for i in range(n):
        a = 2 * np.pi * i / n
        c, s = np.cos(a), np.sin(a)
        pos = np.array([2.5 + 1.6 * np.sign(c) * abs(c) ** .6, 1.45 + 0.03 * np.sin(11 * a), 2 + 1.2 * np.sign(s) * abs(s) ** .6])
        cap = a + np.pi + 0.5 * np.sin(5 * a)
        cible = np.array([2.5 + 2.6 * np.cos(cap), 0.85 + 0.25 * np.sin(3 * a), 2 + 2.1 * np.sin(cap)])
        avant = cible - pos
        yield pos, avant / np.linalg.norm(avant)


if __name__ == "__main__":
    s = scene("--nu" in sys.argv)
    video = cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*"mp4v"), 10, (W, H))
    rayons = directions("--large" in sys.argv)
    rng = np.random.default_rng(3)
    for rang, (pos, avant) in enumerate(chemin(400)):
        image = rendre(s, pos, avant, rayons)
        if "--dur" in sys.argv:
            image = cv2.convertScaleAbs(image, alpha=0.3, beta=60)
            taille = 3 + 8 * (rang % 37 < 12)  # passages de flou de bougé
            image = cv2.blur(image, (taille, 1))
            image = np.clip(image + rng.normal(0, 4, image.shape), 0, 255).astype(np.uint8)
        video.write(image)
    video.release()
