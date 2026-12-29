"""Module Placement : retrouve avec COLMAP d'où chaque image a été prise."""
import shutil

import pycolmap

from commun import EchecEtape, avancement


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


def _reglages(instantanes):
    """Ajustements globaux moins fréquents et plus courts : bien plus rapide, pour un écart à peine mesurable."""
    r = pycolmap.IncrementalPipelineOptions()
    r.snapshot_path = instantanes
    r.snapshot_frames_freq = 10
    r.ba_global_frames_ratio = 1.4
    r.ba_global_points_ratio = 1.4
    r.ba_global_max_num_iterations = 30
    r.ba_global_max_refinements = 2
    r.ba_local_max_num_iterations = 12
    r.ba_local_max_refinements = 1
    r.mapper.ba_local_num_images = 4
    return r


def _positions(travail, depart=None):
    if travail.modeles.exists():
        shutil.rmtree(travail.modeles)
    travail.modeles.mkdir(parents=True)
    instantanes = travail.racine / "instantanes"
    instantanes.mkdir(exist_ok=True)
    reglages = _reglages(instantanes)
    deja, reprise = _dernier_point(instantanes)
    if reprise is not None:
        print(f"Reprise avec {deja} prises de vue déjà situées.")
        depart = reprise
    modeles = None
    if depart is not None:
        modeles = pycolmap.incremental_mapping(travail.base, travail.images, travail.modeles, reglages,
                                               input_path=depart)
    if not modeles:
        modeles = pycolmap.incremental_mapping(travail.base, travail.images, travail.modeles, reglages)
    if not modeles:
        return None
    # Plusieurs morceaux : la vidéo a des ruptures que le calcul n'a pas su franchir.
    travail.morceaux = sorted((m.num_reg_images() for m in modeles.values()), reverse=True)
    return max(modeles.values(), key=lambda m: m.num_reg_images())


def _comparer(travail, couples, comparaison=None):
    liste = travail.racine / "paires.txt"
    liste.write_text("".join(f"{a} {b}\n" for a, b in couples), encoding="utf-8")
    paires = pycolmap.ImportedPairingOptions()
    paires.match_list_path = liste
    pycolmap.match_image_pairs(travail.base, matching_options=comparaison or pycolmap.FeatureMatchingOptions(),
                               pairing_options=paires)


def _rattraper(travail, modele):
    """Compare chaque image non située à un échantillon des images situées, puis reprend le calcul là où il
    en est. Bien moins long que de tout recommencer en comparant toutes les paires."""
    noms = sorted(p.name for p in travail.images.glob("*.jpg"))
    situees = sorted(modele.images[i].name for i in modele.reg_image_ids())
    perdues = [n for n in noms if n not in set(situees)]
    temoins = situees[::max(1, len(situees) // 25)]
    comparaison = pycolmap.FeatureMatchingOptions()
    comparaison.guided_matching = True
    _comparer(travail, [(a, b) for a in perdues for b in temoins], comparaison)
    depart = travail.racine / "premier_essai"
    depart.mkdir(exist_ok=True)
    modele.write(depart)
    second = _positions(travail, depart)
    return second if second is not None and second.num_reg_images() > modele.num_reg_images() else modele


def placer(travail, source_video):
    """Relancée après une interruption, l'étape garde ce qui est fait : COLMAP saute les images et les paires
    déjà en base, et les positions repartent du dernier état intermédiaire."""
    travail.morceaux = []
    total = len(list(travail.images.glob("*.jpg")))
    exhaustif = not source_video or total <= 40

    lecture = pycolmap.ImageReaderOptions()
    lecture.camera_model = "SIMPLE_RADIAL"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.max_image_size = 1280
    extraction.sift.max_num_features = 2500
    # La vidéo et un même téléphone n'ont qu'un objectif ; des photos peuvent mélanger les zooms.
    mode = pycolmap.CameraMode.SINGLE if source_video else pycolmap.CameraMode.AUTO
    print("Recherche des points de repère dans chaque image...")
    pycolmap.extract_features(travail.base, travail.images, camera_mode=mode,
                              reader_options=lecture, extraction_options=extraction)
    print("Comparaison des images entre elles...")
    if exhaustif:
        pycolmap.match_exhaustive(travail.base)
    else:
        paires = pycolmap.SequentialPairingOptions()
        paires.overlap = 8
        paires.quadratic_overlap = True
        pycolmap.match_sequential(travail.base, pairing_options=paires)
        # Une image sur huit comparée à toutes les autres du même échantillon : retrouve les endroits revus.
        noms = sorted(p.name for p in travail.images.glob("*.jpg"))[::8]
        _comparer(travail, [(a, b) for i, a in enumerate(noms) for b in noms[i + 1:]])
    print("Calcul des positions de prise de vue...")
    modele = _positions(travail)
    if modele is not None and not exhaustif and 8 <= modele.num_reg_images() < 0.8 * total:
        print(f"{total - modele.num_reg_images()} images non situées, rattrapage...")
        avancement(0.7, 1, "rattrapage des images non situées")
        modele = _rattraper(travail, modele)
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
