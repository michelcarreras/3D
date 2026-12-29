"""Fabrique la vidéo d'un objet de synthèse aux dimensions connues, filmé en tournant autour.

Un pavé de 20 x 12 x 15 cm (hauteur 12) portant un petit cube de 8 x 6 x 8 cm, sur une table, dans une pièce.
La caméra fait un tour à 55 cm, un peu au-dessus, puis un tour plus haut. Hauteur totale vraie : 18 cm.
Usage : objet_synthese.py sortie.mp4
"""
import sys

import cv2
import numpy as np

from piece_synthese import H, W, directions, rect, rendre


def pave(x0, x1, y0, y1, z0, z1, graine):
    dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
    faces = [((x0, y1, z0), (dx, 0, 0), (0, -dy, 0)), ((x1, y1, z1), (-dx, 0, 0), (0, -dy, 0)),
             ((x1, y1, z0), (0, 0, dz), (0, -dy, 0)), ((x0, y1, z1), (0, 0, -dz), (0, -dy, 0)),
             ((x0, y1, z0), (dx, 0, 0), (0, 0, dz))]
    liste = []
    for i, (o, u, v) in enumerate(faces):
        # Texture dessinée dix fois plus grande, pour que les détails tiennent sur un petit objet.
        o_, u_, v_, t = rect(o, np.array(u) * 10, np.array(v) * 10, graine + i)
        liste.append((np.array(o, float), np.array(u, float), np.array(v, float), t))
    return liste


if __name__ == "__main__":
    scene = [rect((-1.5, 0, -1.5), (3, 0, 0), (0, 0, 3), 5),  # table
             rect((-2, 1.5, -2), (4, 0, 0), (0, -2.5, 0), 1), rect((2, 1.5, -2), (0, 0, 4), (0, -2.5, 0), 2),
             rect((2, 1.5, 2), (-4, 0, 0), (0, -2.5, 0), 3), rect((-2, 1.5, 2), (0, 0, -4), (0, -2.5, 0), 4)]
    scene += pave(-.10, .10, 0, .12, -.075, .075, 20) + pave(-.02, .06, .12, .18, -.04, .04, 30)
    video = cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*"mp4v"), 10, (W, H))
    rayons = directions(False)
    for i in range(400):
        a = 4 * np.pi * i / 400
        haut = .32 if i < 200 else .52
        pos = np.array([.52 * np.cos(a), haut, .52 * np.sin(a)])
        avant = np.array([0, .07, 0]) - pos
        video.write(rendre(scene, pos, avant / np.linalg.norm(avant), rayons))
    video.release()
