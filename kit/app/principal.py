"""Enchaîne les étapes de l'essai et écrit le rapport.

Usage : principal.py [--mode 1|2|3] [vidéo ou photos...]   (sans argument : le dossier deposez-ici)
        1 = sans IA, 2 = avec IA locale, 3 = les deux (sinon la question est posée)
        principal.py --relief               (calcul du relief sur le dernier essai)
Chaque étape tourne dans son propre processus : si un moteur plante, le rapport est quand même écrit.
"""
import ctypes
import datetime
import os
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

from commun import EchecEtape, Travail, copier_dossier, ecrire_json, lire_json

KIT = Path(__file__).resolve().parent.parent
RESULTATS = KIT / "resultats"

ETAPES = {
    "images": "Préparation des images",
    "placement": "Position des prises de vue",
    "profondeur": "Distances estimées par l'IA",
    "formes": "Sol et murs",
    "textures": "Photos sur les surfaces",
    "balade": "Page de balade",
    "relief": "Calcul du relief",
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
    elif nom == "relief":
        import relief
        relief.calculer(travail, KIT / "moteurs")


def lancer(nom, travail):
    titre = ETAPES[nom]
    print(f"\n--- {titre} ---", flush=True)
    debut = time.time()
    erreur = travail.racine / "erreur.txt"
    erreur.unlink(missing_ok=True)
    with open(travail.racine / "journal.txt", "a", encoding="utf-8", errors="replace") as journal:
        journal.write(f"\n=== {titre} ===\n")
        journal.flush()
        processus = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).resolve()), "--etape", nom, str(travail.racine)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for ligne in processus.stdout:
            journal.write(ligne)
            # Les messages détaillés des moteurs restent dans le journal.
            if not ligne.startswith(("I2", "W2", "E2", "F2")) and "[App" not in ligne:
                print(ligne, end="", flush=True)
        code = processus.wait()
    duree = time.time() - debut
    if code == 0:
        return dict(titre=titre, reussie=True, duree=duree, message="")
    message = erreur.read_text(encoding="utf-8") if erreur.exists() else f"arrêt brutal du moteur (code {code})"
    print(f"ÉCHEC : {message}")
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
    "fichiers_ignores": "Fichiers ignorés", "images_placees": "Images situées", "points": "Points en relief",
    "erreur_px": "Erreur moyenne (pixels)", "comparaison": "Comparaison", "sol": "Sol",
    "murs_trouves": "Murs trouvés", "murs_devines": "Murs devinés", "plafond": "Plafond",
    "emprise": "Taille estimée (hauteur du téléphone supposée : 1,45 m)", "murs_couverts": "Murs couverts par des photos",
    "balade": "Fichier de balade", "mode": "Mode", "profondeurs_calees": "Images avec distances estimées",
    "ecart_profondeur": "Écart typique avec les points mesurés", "points_denses": "Points en relief estimés", "balade_mo": "Poids de la balade (Mo)", "relief_points": "Points du relief",
    "relief_faces": "Triangles du relief", "relief_mo": "Poids de la balade avec relief (Mo)",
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
    lignes += [f"  {LIBELLES.get(k, k)} : {v}" for k, v in etat.items()]
    echec = next((e for e in etapes if not e["reussie"]), None)
    if echec:
        fin = (travail.racine / "journal.txt").read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
        lignes += ["", "Fin du journal"] + [f"  {l[:200]}" for l in fin]
    chemin = travail.racine / nom
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8-sig")
    return chemin


def ouvrir(chemin):
    if os.name == "nt":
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
    if reussi:
        ouvrir(travail.racine / "balade.html")
    ouvrir(chemin)
    return reussi


def derouler(travail, noms, etapes):
    for nom in noms:
        if etapes and not etapes[-1]["reussie"]:
            break
        etapes.append(lancer(nom, travail))
    return etapes


def nouvel_essai(arguments):
    mode = None
    if arguments[:1] == ["--mode"]:
        mode, arguments = arguments[1], arguments[2:]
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
    premier = "avec IA locale" if mode == "2" else "sans IA"
    travail = Travail(RESULTATS / f"{nom}-{premier.replace(' ', '-').lower()}")
    travail.racine.mkdir(parents=True)
    ecrire_json(travail.racine / "sources.json", [str(s) for s in sources])
    travail.note(mode=premier)
    communes = derouler(travail, ("images", "placement"), [])
    suite = ("formes", "textures", "balade")
    if mode == "2":
        return 0 if terminer(travail, derouler(travail, ("profondeur", *suite), communes)) else 1
    reussi = terminer(travail, derouler(travail, suite, list(communes)))
    if mode == "3" and communes[-1]["reussie"]:
        # Les images et leur position sont les mêmes : on les reprend au lieu de tout refaire.
        second = Travail(RESULTATS / f"{nom}-avec-ia-locale")
        second.racine.mkdir()
        for element in ("images", "redresse"):
            copier_dossier(travail.racine / element, second.racine / element)
        for element in ("etat.json", "journal.txt"):
            (second.racine / element).write_bytes((travail.racine / element).read_bytes())
        etat = lire_json(second.etat)
        garder = ("source", "duree_video_s", "images", "fichiers_ignores", "images_placees", "points",
                  "erreur_px", "comparaison")
        ecrire_json(second.etat, {"mode": "avec IA locale", **{k: etat[k] for k in garder if k in etat}})
        reussi = terminer(second, derouler(second, ("profondeur", *suite), list(communes))) and reussi
    return 0 if reussi else 1


def relief_du_dernier():
    essais = sorted((d for d in RESULTATS.glob("essai-*") if (d / "scene.json").exists()))
    if not essais:
        print("Aucun essai réussi pour l'instant. Lance d'abord LANCER.bat.")
        return 1
    travail = Travail(essais[-1])
    etape = lancer("relief", travail)
    chemin = rapport(travail, [etape], "rapport-relief.txt")
    print(f"\nRapport : {chemin}")
    if etape["reussie"]:
        ouvrir(travail.racine / "balade-relief.html")
    ouvrir(chemin)
    return 0 if etape["reussie"] else 1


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
    sys.exit(relief_du_dernier() if arguments == ["--relief"] else nouvel_essai(arguments))


if __name__ == "__main__":
    main()
