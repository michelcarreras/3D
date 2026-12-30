"""Enchaîne les étapes de l'essai et écrit le rapport.

Usage : principal.py [--mode 1|2|3] [vidéo ou photos...]   (sans argument : le dossier deposez-ici)
        1 = sans IA, 2 = avec IA locale, 3 = les deux (sinon la question est posée)
        principal.py --objet [--hauteur cm] [vidéo ou photos...]   (un petit objet filmé en tournant autour)
        principal.py --reprendre <essai>    (continue un essai interrompu)
Chaque étape tourne dans son propre processus : si un moteur plante, le rapport est quand même écrit.
"""
import ctypes
import datetime
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from commun import EchecEtape, Travail, avancement, copier_dossier, ecrire_json, evenement, lire_json

KIT = Path(__file__).resolve().parent.parent
RESULTATS = KIT / "resultats"

ETAPES = {
    "images": "Préparation des images",
    "placement": "Position des prises de vue",
    "profondeur": "Distances estimées par l'IA",
    "formes": "Sol et murs",
    "textures": "Photos sur les surfaces",
    "balade": "Page de balade",
    "volume": "Volume",
    "habillage": "Photos sur le volume",
}


def executer(nom, travail):
    """Corps d'une étape, appelé dans le sous-processus."""
    if nom == "images":
        import images
        sources = [Path(p) for p in lire_json(travail.racine / "sources.json")]
        images.preparer(sources, travail)
    elif nom == "placement":
        import placement
        placement.placer(travail, lire_json(travail.etat).get("source") == "vidéo")
    elif nom == "profondeur":
        import profondeur
        profondeur.calculer(travail, KIT / "moteurs")
    elif nom == "formes":
        import formes
        formes.construire(travail)
    elif nom == "textures":
        import textures
        textures.texturer(travail)
    elif nom == "balade":
        import balade
        balade.exporter(travail, travail.racine / "balade.html")
    elif nom == "volume":
        import volume
        volume.construire(travail)
    elif nom == "habillage":
        import habillage
        habillage.calculer(travail, KIT / "moteurs")


# Part approximative de chaque étape dans la durée totale, pour la barre de progression.
POIDS = {"images": 4, "placement": 55, "profondeur": 25, "formes": 2, "textures": 3, "balade": 1,
         "volume": 5, "habillage": 10}


def suivre_colmap(ligne, travail):
    """COLMAP dit où il en est dans son journal : on en tire l'avancement du placement."""
    if m := re.search(r"Processed file \[(\d+)/(\d+)\]", ligne):
        avancement(0.25 * int(m[1]) / int(m[2]), 1, f"points de repère, image {m[1]} sur {m[2]}")
    elif m := re.search(r"Processing (?:image|block) \[(\d+)/(\d+)(?:, (\d+)/(\d+))?\]", ligne):
        part = int(m[1]) / int(m[2])
        if m[3]:  # comparaison de toutes les paires : blocs en deux dimensions
            part = (int(m[1]) - 1 + int(m[3]) / int(m[4])) / int(m[2])
        avancement(0.25 + 0.45 * part, 1, "comparaison des images")
    elif m := re.search(r"=== Running (.+?) ===", ligne):  # méthode globale : elle annonce ses phases
        phases = {"rotation averaging": (0.5, "orientation des prises de vue"),
                  "track establishment": (0.52, "suivi des points"),
                  "global positioning": (0.55, "positions, toutes ensemble"),
                  "iterative bundle adjustment": (0.7, "ajustement"),
                  "iterative retriangulation and refinement": (0.9, "finitions")}
        if m[1] in phases:
            avancement(phases[m[1]][0], 1, phases[m[1]][1])
    elif m := re.search(r"num_reg_frames=(\d+)", ligne):
        total = max(1, len(list(travail.images.glob("*.jpg"))))
        avancement(0.7 + 0.3 * int(m[1]) / total, 1, f"prises de vue situées : {m[1]} sur {total}")


def lancer(nom, travail):
    titre = ETAPES[nom]
    mode = lire_json(travail.etat).get("mode", "") if travail.etat.exists() else ""
    print(f"\n--- {titre} ---", flush=True)
    evenement("etape", nom=nom, mode=mode, etat="debut")
    debut = time.time()
    erreur = travail.racine / "erreur.txt"
    erreur.unlink(missing_ok=True)
    with open(travail.racine / "journal.txt", "a", encoding="utf-8", errors="replace") as journal:
        journal.write(f"\n=== {titre} ===\n")
        journal.flush()
        processus = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).resolve()), "--etape", nom, str(travail.racine)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        signe = 0.0
        for ligne in processus.stdout:
            # Même muette à l'écran, une ligne du moteur prouve qu'il travaille.
            if time.time() - signe > 2:
                signe = time.time()
                evenement("vie")
            if ligne.startswith("@@ "):
                print(ligne, end="", flush=True)
                continue
            journal.write(ligne)
            if nom == "placement" and os.environ.get("E3D_SUIVI"):
                suivre_colmap(ligne, travail)
            # Les messages détaillés des moteurs restent dans le journal.
            if not ligne.startswith(("I2", "W2", "E2", "F2")) and "[App" not in ligne:
                print(ligne, end="", flush=True)
        code = processus.wait()
    duree = time.time() - debut
    if code == 0:
        evenement("etape", nom=nom, mode=mode, etat="fin", duree=round(duree))
        return dict(titre=titre, reussie=True, duree=duree, message="")
    message = erreur.read_text(encoding="utf-8") if erreur.exists() else f"arrêt brutal du moteur (code {code})"
    print(f"ÉCHEC : {message}")
    evenement("etape", nom=nom, mode=mode, etat="echec", duree=round(duree), message=message)
    return dict(titre=titre, reussie=False, duree=duree, message=message)


def materiel():
    infos = {"Système": f"{platform.system()} {platform.release()} ({platform.version()})",
             "Processeur": platform.processor() or "inconnu",
             "Cœurs": str(os.cpu_count())}
    if os.name != "nt":
        return infos
    try:
        import winreg
        cle = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        infos["Processeur"] = winreg.QueryValueEx(cle, "ProcessorNameString")[0].strip()
    except OSError:
        pass
    try:
        class Memoire(ctypes.Structure):
            _fields_ = [("taille", ctypes.c_ulong), ("charge", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("totale", "libre", "a", "b", "c", "d", "e")]
        m = Memoire()
        m.taille = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        infos["Mémoire"] = f"{m.totale / 2**30:.1f} Go (libre au départ : {m.libre / 2**30:.1f} Go)"
    except (AttributeError, OSError):
        pass
    try:
        sortie = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; (Get-CimInstance Win32_VideoController).Name"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60).stdout
        infos["Carte graphique"] = ", ".join(l.strip() for l in sortie.splitlines() if l.strip()) or "inconnue"
    except (OSError, subprocess.SubprocessError):
        infos["Carte graphique"] = "inconnue"
    return infos


LIBELLES = {
    "source": "Source", "duree_video_s": "Durée de la vidéo (s)", "images": "Images gardées",
    "fichiers_ignores": "Fichiers ignorés", "images_placees": "Images situées", "methode": "Méthode de positionnement",
    "detail_placement": "Durée des sous-étapes", "points": "Points en relief",
    "erreur_px": "Erreur moyenne (pixels)", "comparaison": "Comparaison", "sol": "Sol",
    "murs_trouves": "Murs trouvés", "murs_devines": "Murs devinés", "plafond": "Plafond",
    "emprise": "Taille estimée (hauteur du téléphone supposée : 1,45 m)", "murs_couverts": "Murs couverts par des photos",
    "balade": "Fichier de balade", "images_floues": "Images floues", "morceaux": "Morceaux séparés trouvés", "mode": "Mode", "profondeurs_calees": "Images avec distances estimées",
    "ecart_profondeur": "Écart typique avec les points mesurés", "points_denses": "Points en relief estimés", "balade_mo": "Poids de la balade (Mo)", "relief_points": "Points du relief",
    "volume": "Volume", "volume_mo": "Poids de la balade en volume (Mo)", "support": "Support de l'objet",
    "dimensions": "Dimensions de l'objet", "volume_cm3": "Matière (cm³)", "stl": "Fichier pour l'imprimante 3D",
    "objet": "Objet", "hauteur_cm": "Hauteur saisie (cm)",
}


def rapport(travail, etapes, nom="rapport.txt"):
    lignes = [f"Essai du {datetime.datetime.now():%d/%m/%Y à %H:%M}", "", "Ordinateur"]
    lignes += [f"  {k} : {v}" for k, v in materiel().items()]
    lignes += ["", "Étapes"]
    for e in etapes:
        minutes, secondes = divmod(round(e["duree"]), 60)
        lignes.append(f"  {'OK   ' if e['reussie'] else 'ÉCHEC'} {e['titre']} : {minutes} min {secondes:02d} s")
        if e["message"]:
            lignes.append(f"        {e['message']}")
    etat = lire_json(travail.etat) if travail.etat.exists() else {}
    lignes += ["", "Mesures"]
    lignes += [f"  {LIBELLES.get(k, k)} : {v}" for k, v in etat.items() if k != "avertissements"]
    if etat.get("avertissements"):
        lignes += ["", "À savoir"] + [f"  {a}" for a in etat["avertissements"]]
    echec = next((e for e in etapes if not e["reussie"]), None)
    if echec:
        fin = (travail.racine / "journal.txt").read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
        lignes += ["", "Fin du journal"] + [f"  {l[:200]}" for l in fin]
    chemin = travail.racine / nom
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8-sig")
    return chemin


def ouvrir(chemin):
    if os.name == "nt" and not os.environ.get("E3D_SUIVI"):  # l'interface affiche elle-même
        os.startfile(chemin)  # noqa: S606


MODES = {"1": "sans IA", "2": "avec IA locale"}


def choisir_mode():
    print("Comment calculer ?")
    print("  1  sans IA : géométrie seulement")
    print("  2  avec IA locale : un petit modèle estime les distances, sur ton PC")
    print("  3  les deux, pour comparer")
    while True:
        try:
            choix = input("Tape 1, 2 ou 3 puis Entrée (Entrée seule = 3) : ").strip() or "3"
        except EOFError:
            choix = "3"
        if choix in ("1", "2", "3"):
            return choix


def terminer(travail, etapes):
    chemin = rapport(travail, etapes)
    print(f"\nRapport : {chemin}")
    reussi = etapes[-1]["reussie"]
    evenement("resultat", dossier=travail.racine.name, reussi=reussi)
    if reussi:
        volume = travail.racine / "balade-volume.html"
        ouvrir(volume if volume.exists() else travail.racine / "balade.html")
    ouvrir(chemin)
    return reussi


# Ce qu'un essai a déjà fait est noté dans reprise.json, pour pouvoir le continuer après une interruption
# ou une extinction du PC, et pour ne pas resituer deux fois les images de la même vidéo.
SUITE = ("formes", "textures", "balade")
VOLUME = ("volume", "habillage")
COMMUNES = ("images", "placement")
GARDER = ("methode", "detail_placement", "objet", "hauteur_cm", "source", "duree_video_s", "images", "fichiers_ignores", "images_placees", "points",
          "erreur_px", "comparaison", "images_floues", "morceaux", "avertissements")


def signature(sources):
    """Reconnaît les mêmes fichiers d'un lancement à l'autre : nom, taille, début et fin."""
    h = hashlib.sha256()
    for s in sources:
        taille = s.stat().st_size
        h.update(f"{s.name} {taille} ".encode("utf-8", "surrogatepass"))
        with open(s, "rb") as f:
            h.update(f.read(1 << 20))
            f.seek(max(0, taille - (1 << 20)))
            h.update(f.read(1 << 20))
    return h.hexdigest()


def reprise_de(dossier):
    try:
        return lire_json(dossier / "reprise.json")
    except (OSError, ValueError):
        return {}


def suivant(travail, noms, etapes, reprise, premier):
    """Déroule des étapes en sautant celles qui sont déjà faites."""
    for nom in noms:
        if etapes and not etapes[-1]["reussie"]:
            break
        cle = f"{travail.racine.name}:{nom}"
        if cle in reprise["faites"]:
            duree = reprise["faites"][cle]
            evenement("etape", nom=nom, mode=lire_json(travail.etat)["mode"], etat="debut")
            evenement("etape", nom=nom, mode=lire_json(travail.etat)["mode"], etat="fin",
                      duree=round(duree), message="Déjà fait, repris tel quel.")
            etapes.append(dict(titre=ETAPES[nom], reussie=True, duree=duree, message=""))
            continue
        if nom == "images":
            shutil.rmtree(travail.images, ignore_errors=True)
        etapes.append(lancer(nom, travail))
        if etapes[-1]["reussie"]:
            reprise["faites"][cle] = etapes[-1]["duree"]
            ecrire_json(premier.racine / "reprise.json", reprise)
    return etapes


def poursuivre(premier):
    reprise = reprise_de(premier.racine)
    mode = reprise["mode"]
    nom_premier = lire_json(premier.etat)["mode"]
    avec_ia = ("profondeur", *SUITE, *VOLUME)
    suite = {"1": SUITE, "2": avec_ia, "3": SUITE, "objet": ("profondeur", *VOLUME)}[mode]
    prevues = [(n, nom_premier) for n in (*COMMUNES, *suite)]
    if mode == "3":
        prevues += [(n, "avec IA locale") for n in avec_ia]
    evenement("plan", etapes=[dict(nom=n, mode=m, titre=ETAPES[n], poids=POIDS[n]) for n, m in prevues])
    evenement("essai", dossier=premier.racine.name)
    communes = suivant(premier, COMMUNES, [], reprise, premier)
    reussi = terminer(premier, suivant(premier, suite, list(communes), reprise, premier))
    if mode == "3" and communes[-1]["reussie"]:
        # Les images et leur position sont les mêmes : on les reprend au lieu de tout refaire.
        second = Travail(RESULTATS / premier.racine.name.replace("-sans-ia", "-avec-ia-locale"))
        evenement("essai", dossier=second.racine.name)
        if f"{second.racine.name}:copie" not in reprise["faites"]:
            copier_essai(premier, second, "avec IA locale")
            ecrire_json(second.racine / "reprise.json", {"de": premier.racine.name})
            reprise["faites"][f"{second.racine.name}:copie"] = 0
            ecrire_json(premier.racine / "reprise.json", reprise)
        reussi = terminer(second, suivant(second, avec_ia, list(communes), reprise, premier)) and reussi
    reprise["fini"] = reussi
    ecrire_json(premier.racine / "reprise.json", reprise)
    return 0 if reussi else 1


def copier_essai(source, cible, mode):
    """Reprend d'un essai les images, leur position et les mesures qui vont avec."""
    cible.racine.mkdir(exist_ok=True)
    for element in ("images", "redresse"):
        copier_dossier(source.racine / element, cible.racine / element)
    for element in ("sources.json", "journal.txt"):
        if (source.racine / element).exists():
            (cible.racine / element).write_bytes((source.racine / element).read_bytes())
    etat = lire_json(source.etat)
    ecrire_json(cible.etat, {"mode": mode, **{k: etat[k] for k in GARDER if k in etat}})


def deja_situees(empreinte, sauf):
    """Dernier essai des mêmes fichiers dont les images sont déjà situées."""
    for d in sorted(RESULTATS.glob("essai-*"), reverse=True):
        r = reprise_de(d)
        if d != sauf and r.get("signature") == empreinte and f"{d.name}:placement" in r.get("faites", {}):
            return Travail(d), r
    return None, None


def nouvel_essai(arguments):
    mode, hauteur = None, None
    if arguments[:1] == ["--mode"]:
        mode, arguments = arguments[1], arguments[2:]
    elif arguments[:1] == ["--objet"]:
        mode, arguments = "objet", arguments[1:]
        if arguments[:1] == ["--hauteur"]:
            hauteur, arguments = float(arguments[1]), arguments[2:]
    sources = [Path(a).resolve() for a in arguments]
    if len(sources) == 1 and sources[0].is_dir():
        sources = sorted(sources[0].iterdir())
    if not sources:
        sources = sorted((KIT / "deposez-ici").iterdir())
    sources = [s for s in sources if s.is_file() and s.suffix.lower() != ".txt"]
    if not sources:
        print("Rien à traiter. Mets ta vidéo ou tes photos dans le dossier « deposez-ici », puis relance.")
        return 1
    mode = mode or choisir_mode()
    nom = f"essai-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    premier = {"2": "avec IA locale", "objet": "objet"}.get(mode, "sans IA")
    travail = Travail(RESULTATS / f"{nom}-{premier.replace(' ', '-').lower()}")
    travail.racine.mkdir(parents=True)
    ecrire_json(travail.racine / "sources.json", [str(s) for s in sources])
    reprise = dict(mode=mode, signature=signature(sources), faites={}, fini=False)
    ancien, sa_reprise = deja_situees(reprise["signature"], travail.racine)
    if ancien:
        print(f"Mêmes fichiers que {ancien.racine.name} : images et positions reprises.")
        copier_essai(ancien, travail, premier)
        for n in COMMUNES:
            reprise["faites"][f"{travail.racine.name}:{n}"] = sa_reprise["faites"][f"{ancien.racine.name}:{n}"]
    else:
        travail.note(mode=premier)
    travail.note(mode=premier, **({"objet": True, "hauteur_cm": hauteur} if mode == "objet" else {"objet": False}))
    ecrire_json(travail.racine / "reprise.json", reprise)
    return poursuivre(travail)


def reprendre(nom):
    dossier = RESULTATS / nom
    origine = reprise_de(dossier).get("de")
    if origine:
        dossier = RESULTATS / origine
    if not reprise_de(dossier).get("mode"):
        print("Cet essai ne peut pas être repris.")
        return 1
    return poursuivre(Travail(dossier))


def main():
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    arguments = sys.argv[1:]
    if arguments[:1] == ["--etape"]:
        travail = Travail(arguments[2])
        try:
            executer(arguments[1], travail)
        except EchecEtape as e:
            (travail.racine / "erreur.txt").write_text(str(e), encoding="utf-8")
            sys.exit(2)
        except Exception as e:  # tout doit finir dans le rapport
            traceback.print_exc()
            (travail.racine / "erreur.txt").write_text(f"{type(e).__name__} : {e}", encoding="utf-8")
            sys.exit(3)
        return
    if arguments[:1] == ["--reprendre"]:
        sys.exit(reprendre(arguments[1]))
    sys.exit(nouvel_essai(arguments))


if __name__ == "__main__":
    main()
