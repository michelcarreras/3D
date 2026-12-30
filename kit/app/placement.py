"""Module Placement : retrouve avec COLMAP d'où chaque image a été prise.

Méthode principale : reconstruction globale (GLOMAP), qui place toutes les images d'un coup. Si elle en situe
moins de huit sur dix, la méthode incrémentale (une image après l'autre) prend le relais.
"""
import contextlib
import shutil
import subprocess
import sys
import time

import pycolmap

from commun import EchecEtape, Travail, avancement, ecrire_json, lire_json

SEUIL = 0.8  # part des images à situer pour se passer du secours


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


def _positions(travail, depart=None, dossier="instantanes"):
    if travail.modeles.exists():
        shutil.rmtree(travail.modeles)
    travail.modeles.mkdir(parents=True)
    instantanes = travail.racine / dossier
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


@contextlib.contextmanager
def _chrono(travail, nom):
    """Cumule la durée de chaque sous-étape, pour le rapport."""
    debut = time.time()
    yield
    chemin = travail.racine / "temps.json"
    temps = lire_json(chemin) if chemin.exists() else {}
    temps[nom] = temps.get(nom, 0) + time.time() - debut
    ecrire_json(chemin, temps)


def globale(travail):
    """GLOMAP, dans son propre processus : s'il plante, le secours prend la suite."""
    base = travail.racine / "globale.db"
    shutil.copyfile(travail.base, base)  # le calage des focales modifie la base
    pycolmap.calibrate_view_graph(base)
    reglages = pycolmap.GlobalPipelineOptions()
    reglages.mapper.track_required_tracks_per_view = 150
    reglages.mapper.ba_num_iterations = 1
    sortie = travail.racine / "globale"
    shutil.rmtree(sortie, ignore_errors=True)
    sortie.mkdir()
    modeles = pycolmap.global_mapping(base, travail.images, sortie, reglages)
    if not modeles:
        return
    meilleur = travail.racine / "globale_meilleur"
    shutil.rmtree(meilleur, ignore_errors=True)
    meilleur.mkdir()
    max(modeles.values(), key=lambda m: m.num_reg_images()).write(meilleur)
    ecrire_json(travail.racine / "globale.json",
                sorted((m.num_reg_images() for m in modeles.values()), reverse=True))


def _globale(travail):
    """Modèle de la méthode globale, ou None. Déjà calculé avant une interruption : on le relit."""
    fait, meilleur = travail.racine / "globale.json", travail.racine / "globale_meilleur"
    if not fait.exists():
        with _chrono(travail, "positions, méthode globale"):
            code = subprocess.run([sys.executable, "-u", __file__, str(travail.racine)]).returncode
        if code:
            print(f"La méthode globale a échoué (code {code}).")
        if not fait.exists():
            return None
    travail.morceaux = lire_json(fait)
    return pycolmap.Reconstruction(meilleur)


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
    # Ses propres états intermédiaires : ceux du calcul précédent ne doivent pas reprendre la main.
    second = _positions(travail, depart, "instantanes_rattrapage")
    return second if second is not None and second.num_reg_images() > modele.num_reg_images() else modele


def _apparier(travail, exhaustif):
    if exhaustif:
        pycolmap.match_exhaustive(travail.base)
        return
    paires = pycolmap.SequentialPairingOptions()
    paires.overlap = 8
    paires.quadratic_overlap = True
    pycolmap.match_sequential(travail.base, pairing_options=paires)
    # Une image sur huit comparée à toutes les autres du même échantillon : retrouve les endroits revus.
    noms = sorted(p.name for p in travail.images.glob("*.jpg"))[::8]
    _comparer(travail, [(a, b) for i, a in enumerate(noms) for b in noms[i + 1:]])


def _situer(travail, total, exhaustif):
    """Retourne (modèle, nom de la méthode qui l'a donné)."""
    def situees(m):
        return 0 if m is None else m.num_reg_images()

    instantanes = travail.racine / "instantanes"
    modele, methode = None, "globale (GLOMAP)"
    if not instantanes.exists():  # sinon le secours était déjà lancé avant l'interruption
        modele = _globale(travail)
    if situees(modele) < SEUIL * total:
        morceaux = travail.morceaux
        if modele is not None:
            print(f"Méthode globale : {situees(modele)} images sur {total}, essai avec la méthode de secours.")
        avancement(0.7, 1, "méthode de secours, image par image")
        with _chrono(travail, "positions, méthode de secours"):
            secours = _positions(travail)
        morceaux_secours = travail.morceaux
        if modele is None and (travail.racine / "globale.json").exists():
            modele = _globale(travail)  # reprise : on relit le résultat global pour comparer
            morceaux = travail.morceaux
        if situees(secours) >= situees(modele):
            modele, methode, travail.morceaux = secours, "incrémentale (secours)", morceaux_secours
        else:
            travail.morceaux = morceaux
    if not exhaustif and 8 <= situees(modele) < SEUIL * total:
        print(f"{total - situees(modele)} images non situées, rattrapage...")
        avancement(0.7, 1, "rattrapage des images non situées")
        with _chrono(travail, "rattrapage des images perdues"):
            modele = _rattraper(travail, modele)
    return modele, methode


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
    with _chrono(travail, "points de repère"):
        pycolmap.extract_features(travail.base, travail.images, camera_mode=mode,
                                  reader_options=lecture, extraction_options=extraction)
    print("Comparaison des images entre elles...")
    with _chrono(travail, "comparaison des images"):
        _apparier(travail, exhaustif)
    print("Calcul des positions de prise de vue...")
    modele, methode = _situer(travail, total, exhaustif)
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
    with _chrono(travail, "redressement des images"):
        pycolmap.undistort_images(travail.redresse, meilleur, travail.images)
    for dossier in ("instantanes", "instantanes_rattrapage"):
        shutil.rmtree(travail.racine / dossier, ignore_errors=True)
    temps = lire_json(travail.racine / "temps.json")
    travail.note(methode=methode, detail_placement=", ".join(f"{k} {v:.0f} s" for k, v in temps.items()),
                 images_placees=modele.num_reg_images(), points=modele.num_points3D(),
                 erreur_px=round(modele.compute_mean_reprojection_error(), 2),
                 comparaison="toutes les paires" if exhaustif else "images voisines")
    print(f"{modele.num_reg_images()} images situées sur {total}.")


if __name__ == "__main__":
    globale(Travail(sys.argv[1]))
