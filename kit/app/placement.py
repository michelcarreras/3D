"""Module Placement : retrouve avec COLMAP d'où chaque image a été prise."""
import shutil

import pycolmap

from commun import EchecEtape


def _calculer(travail, exhaustif):
    for chemin in (travail.base, travail.modeles):
        if chemin.is_dir():
            shutil.rmtree(chemin)
        elif chemin.exists():
            chemin.unlink()
    travail.modeles.mkdir(parents=True)

    lecture = pycolmap.ImageReaderOptions()
    lecture.camera_model = "SIMPLE_RADIAL"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = 4096
    # La vidéo et un même téléphone n'ont qu'un objectif ; des photos peuvent mélanger les zooms.
    mode = pycolmap.CameraMode.SINGLE if travail.source_video else pycolmap.CameraMode.AUTO
    print("Recherche des points de repère dans chaque image...")
    pycolmap.extract_features(travail.base, travail.images, camera_mode=mode,
                              reader_options=lecture, extraction_options=extraction)
    print("Comparaison des images entre elles...")
    if exhaustif:
        pycolmap.match_exhaustive(travail.base)
    else:
        paires = pycolmap.SequentialPairingOptions()
        paires.overlap = 12
        paires.quadratic_overlap = True
        pycolmap.match_sequential(travail.base, pairing_options=paires)
    print("Calcul des positions de prise de vue...")
    modeles = pycolmap.incremental_mapping(travail.base, travail.images, travail.modeles)
    if not modeles:
        return None
    return max(modeles.values(), key=lambda m: m.num_reg_images())


def placer(travail, source_video):
    travail.source_video = source_video
    total = len(list(travail.images.glob("*.jpg")))
    exhaustif = not source_video or total <= 50
    modele = _calculer(travail, exhaustif)
    if not exhaustif and (modele is None or modele.num_reg_images() < 0.8 * total):
        print("Trop d'images perdues, nouvel essai en comparant toutes les paires (plus long)...")
        premier = None
        if modele is not None:
            premier = travail.racine / "premier_essai"
            premier.mkdir(exist_ok=True)
            modele.write(premier)
        second = _calculer(travail, True)
        if premier and (second is None or second.num_reg_images() < modele.num_reg_images()):
            second = pycolmap.Reconstruction(premier)
        modele = second
        exhaustif = True
    if modele is None or modele.num_reg_images() < 8:
        raise EchecEtape(
            "Le logiciel n'arrive pas à situer les images. Causes habituelles : murs unis sans repères, "
            "mouvement trop rapide, pièce sombre, ou téléphone qui pivote sur place au lieu d'avancer."
        )
    meilleur = travail.racine / "meilleur"
    meilleur.mkdir(exist_ok=True)
    modele.write(meilleur)
    if travail.redresse.exists():
        shutil.rmtree(travail.redresse)
    pycolmap.undistort_images(travail.redresse, meilleur, travail.images)
    travail.note(images_placees=modele.num_reg_images(), points=modele.num_points3D(),
                 erreur_px=round(modele.compute_mean_reprojection_error(), 2),
                 comparaison="toutes les paires" if exhaustif else "images voisines")
    print(f"{modele.num_reg_images()} images situées sur {total}.")
