"""Lecture du résultat de COLMAP (images redressées, caméras, points)."""
import numpy as np
import pycolmap


def charger(travail):
    """Retourne (vues, points, couleurs). Chaque vue : nom, K, R, t (monde vers caméra), taille."""
    rec = pycolmap.Reconstruction(travail.redresse / "sparse")
    vues = []
    for identifiant in sorted(rec.reg_image_ids(), key=lambda i: rec.images[i].name):
        image = rec.images[identifiant]
        camera = rec.cameras[image.camera_id]
        pose = image.cam_from_world()
        vues.append(dict(nom=image.name, K=np.array(camera.calibration_matrix()),
                         R=np.array(pose.rotation.matrix()), t=np.array(pose.translation),
                         largeur=camera.width, hauteur=camera.height))
    garde = [p for p in rec.points3D.values() if p.track.length() >= 3 and p.error < 2.0]
    points = np.array([p.xyz for p in garde]).reshape(-1, 3)
    couleurs = np.array([p.color for p in garde], np.uint8).reshape(-1, 3)
    return vues, points, couleurs
