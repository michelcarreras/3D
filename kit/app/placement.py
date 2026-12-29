"""Module Placement : retrouve avec COLMAP d'où chaque image a été prise."""
import shutil

import pycolmap

from commun import EchecEtape, avancement, ecrire_json, lire_json


def _dernier_point(instantanes):
    """Meilleur état intermédiaire du calcul des positions, laissé par un essai interrompu."""
    dossiers = sorted((d for d in instantanes.glob("*") if d.is_dir()), key=lambda d: d.stat().st_mtime)
    if len(dossiers) > 1:
        shutil.rmtree(dossiers.pop())  # le plus récent peut avoir été coupé en pleine écriture
    lus = []
    for d in dossiers:
        try:
            lus.append((pycolmap.Reconstruction(d).num_reg_images(), d))
        except Exception:  # fichier abîmé : on fait sans
            pass
    return max(lus, default=(0, None))


def _calculer(travail, exhaustif, pousse=False):
    """Une passe complète. Relancée après une interruption, elle garde ce qui est déjà fait : COLMAP saute
    les images et les paires déjà en base, et les positions repartent du dernier état intermédiaire."""
    suivi, instantanes = travail.racine / "placement.json", travail.racine / "instantanes"
    etat = lire_json(suivi) if suivi.exists() else {}
    passe = 2 if pousse else 1
    if etat.get("passe") != passe:
        for chemin in (travail.base, instantanes):
            if chemin.is_dir():
                shutil.rmtree(chemin)
            elif chemin.exists():
                chemin.unlink()
        ecrire_json(suivi, {**etat, "passe": passe})
    if travail.modeles.exists():
        shutil.rmtree(travail.modeles)
    travail.modeles.mkdir(parents=True)
    instantanes.mkdir(exist_ok=True)

    lecture = pycolmap.ImageReaderOptions()
    lecture.camera_model = "SIMPLE_RADIAL"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = 4096
    comparaison = pycolmap.FeatureMatchingOptions()
    if pousse:  # second essai : on cherche aussi les repères à peine visibles (murs presque unis, flou)
        extraction.sift.max_num_features = 8192
        extraction.sift.peak_threshold = 0.004
        comparaison.guided_matching = True
    # La vidéo et un même téléphone n'ont qu'un objectif ; des photos peuvent mélanger les zooms.
    mode = pycolmap.CameraMode.SINGLE if travail.source_video else pycolmap.CameraMode.AUTO
    print("Recherche des points de repère dans chaque image...")
    pycolmap.extract_features(travail.base, travail.images, camera_mode=mode,
                              reader_options=lecture, extraction_options=extraction)
    print("Comparaison des images entre elles...")
    if exhaustif:
        pycolmap.match_exhaustive(travail.base, matching_options=comparaison)
    else:
        paires = pycolmap.SequentialPairingOptions()
        paires.overlap = 12
        paires.quadratic_overlap = True
        pycolmap.match_sequential(travail.base, matching_options=comparaison, pairing_options=paires)
    print("Calcul des positions de prise de vue...")
    reglages = pycolmap.IncrementalPipelineOptions()
    reglages.snapshot_path = instantanes
    reglages.snapshot_frames_freq = 10
    deja, depart = _dernier_point(instantanes)
    modeles = None
    if depart is not None:
        print(f"Reprise avec {deja} prises de vue déjà situées.")
        modeles = pycolmap.incremental_mapping(travail.base, travail.images, travail.modeles, reglages,
                                               input_path=depart)
    if not modeles:
        modeles = pycolmap.incremental_mapping(travail.base, travail.images, travail.modeles, reglages)
    if not modeles:
        return None
    # Plusieurs morceaux : la vidéo a des ruptures que le calcul n'a pas su franchir.
    travail.morceaux = sorted((m.num_reg_images() for m in modeles.values()), reverse=True)
    return max(modeles.values(), key=lambda m: m.num_reg_images())


def placer(travail, source_video):
    travail.source_video = source_video
    travail.morceaux = []
    total = len(list(travail.images.glob("*.jpg")))
    exhaustif = not source_video or total <= 50
    suivi, premier = travail.racine / "placement.json", travail.racine / "premier_essai"
    etat = lire_json(suivi) if suivi.exists() else {}
    deja_pousse = etat.get("passe") == 2  # interrompu pendant le second essai : le premier est acquis
    modele = None if deja_pousse else _calculer(travail, exhaustif)
    if deja_pousse or modele is None or modele.num_reg_images() < 0.8 * total:
        print("Trop d'images perdues, nouvel essai plus poussé (plus long)...")
        avancement(0, 1, "second essai, plus poussé et plus long")
        if not deja_pousse:
            score = 0
            if modele is not None:
                premier.mkdir(exist_ok=True)
                modele.write(premier)
                score = modele.num_reg_images()
            etat = dict(passe=1, score=score, morceaux=travail.morceaux)
            ecrire_json(suivi, etat)
        second = _calculer(travail, True, pousse=True)
        if etat.get("score") and (second is None or second.num_reg_images() < etat["score"]):
            second, travail.morceaux = pycolmap.Reconstruction(premier), etat["morceaux"]
        modele = second
        exhaustif = True
    if modele is None or modele.num_reg_images() < 8:
        raise EchecEtape(
            "Le logiciel n'arrive pas à situer les images. Causes habituelles : murs unis sans repères, "
            "mouvement trop rapide, pièce sombre, ou téléphone qui pivote sur place au lieu d'avancer."
        )
    if len(travail.morceaux) > 1:
        travail.note(morceaux=", ".join(str(n) for n in travail.morceaux) + " images")
    if modele.num_reg_images() < 0.7 * total:
        travail.avertir(f"Résultat peu fiable : {modele.num_reg_images()} images situées sur {total}. Refilme en "
                        "marchant lentement, sans pivoter sur place, avec des meubles ou le sol dans l'image.")
    meilleur = travail.racine / "meilleur"
    meilleur.mkdir(exist_ok=True)
    modele.write(meilleur)
    if travail.redresse.exists():
        shutil.rmtree(travail.redresse)
    pycolmap.undistort_images(travail.redresse, meilleur, travail.images)
    shutil.rmtree(travail.racine / "instantanes", ignore_errors=True)
    travail.note(images_placees=modele.num_reg_images(), points=modele.num_points3D(),
                 erreur_px=round(modele.compute_mean_reprojection_error(), 2),
                 comparaison="toutes les paires" if exhaustif else "images voisines")
    print(f"{modele.num_reg_images()} images situées sur {total}.")
