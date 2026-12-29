"""Module Images : extrait les images nettes d'une vidéo, ou prépare des photos."""
import cv2

from commun import EchecEtape, avancement, ecrire_image, lire_image

VIDEOS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}
PHOTOS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
MAXIMUM = 120
GRAND_COTE = 1600


def reduire(image, grand_cote=GRAND_COTE):
    h, w = image.shape[:2]
    f = grand_cote / max(h, w)
    if f >= 1:
        return image
    return cv2.resize(image, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)


def nettete(image):
    gris = cv2.cvtColor(reduire(image, 640), cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gris, cv2.CV_64F).var())


def controler(travail):
    """Prévient quand les images ont peu de chances de donner un bon résultat."""
    floues = sombres = debout = 0
    fichiers = sorted(travail.images.glob("*.jpg"))
    for fichier in fichiers:
        image = lire_image(fichier)
        floues += nettete(image) < 50
        sombres += float(image.mean()) < 55
        debout += image.shape[0] > image.shape[1]
    total = len(fichiers)
    travail.note(images_floues=floues)
    if floues > 0.15 * total:
        travail.avertir(f"{floues} images sur {total} sont floues. Avance plus lentement et allume davantage.")
    if sombres > 0.25 * total:
        travail.avertir("La vidéo est sombre. Filme de jour ou allume toutes les lumières.")
    if debout > 0.5 * total:
        travail.avertir("Le téléphone était tenu debout. À l'horizontale, chaque image montre plus de la pièce.")


def depuis_video(chemin, sortie):
    video = cv2.VideoCapture(str(chemin))
    if not video.isOpened():
        raise EchecEtape(f"La vidéo {chemin.name} ne s'ouvre pas. Essaie de la réenregistrer en MP4.")
    ips = video.get(cv2.CAP_PROP_FPS) or 30
    total = video.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    duree = total / ips if total else 60
    # Une image par fenêtre, la plus nette ; au plus 3 par seconde.
    fenetre = max(1, round(ips * max(1 / 3, duree / MAXIMUM)))
    meilleure, score, rang, ecrites = None, -1.0, 0, 0
    while True:
        ok, image = video.read()
        if ok:
            n = nettete(image)
            if n > score:
                meilleure, score = image, n
            rang += 1
            if total and rang % 15 == 0:
                avancement(rang, total, f"{ecrites} images gardées")
        if meilleure is not None and (not ok or rang % fenetre == 0):
            ecrites += 1
            ecrire_image(sortie / f"{ecrites:04d}.jpg", reduire(meilleure))
            meilleure, score = None, -1.0
        if not ok:
            break
    video.release()
    return ecrites, round(rang / ips, 1)


def preparer(sources, travail):
    travail.images.mkdir(parents=True, exist_ok=True)
    videos = [s for s in sources if s.suffix.lower() in VIDEOS]
    photos = sorted(s for s in sources if s.suffix.lower() in PHOTOS)
    refuses = [s.name for s in sources if s not in videos and s not in photos]
    if videos:
        if len(videos) > 1:
            print(f"Plusieurs vidéos : seule {videos[0].name} est utilisée.")
        nombre, duree = depuis_video(videos[0], travail.images)
        travail.note(source="vidéo", duree_video_s=duree, images=nombre)
    else:
        nombre = 0
        for rang, photo in enumerate(photos):
            avancement(rang, len(photos), f"{nombre} images gardées")
            image = lire_image(photo)
            if image is None:
                refuses.append(photo.name)
                continue
            nombre += 1
            ecrire_image(travail.images / f"{nombre:04d}.jpg", reduire(image))
        travail.note(source="photos", images=nombre)
    if refuses:
        travail.note(fichiers_ignores=refuses)
    if nombre < 12:
        raise EchecEtape(
            f"Seulement {nombre} image(s) utilisable(s), il en faut au moins 12. "
            "Il faut une vidéo d'une trentaine de secondes ou plus, ou des photos en JPG (le format HEIC n'est pas lu)."
        )
    controler(travail)
    print(f"{nombre} images gardées.")
