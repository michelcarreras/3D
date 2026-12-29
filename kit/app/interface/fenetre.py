"""La fenêtre : un petit serveur local et une page affichée par Edge (ou Chrome) sans barre d'adresse.

L'interface ne calcule rien et n'importe aucun module de calcul. Elle lance app/principal.py, lit ses lignes
« @@ {json} » et les fichiers du dossier d'essai. Contrat décrit dans fiches/modules.md.

Usage : fenetre.py [fichiers à préparer...]    (--sans-fenetre : affiche seulement l'adresse)
"""
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

ICI = Path(__file__).resolve().parent
KIT = ICI.parent.parent
RESULTATS = KIT / "resultats"
DEPOT = RESULTATS / "_depot"
VIDEOS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}
PHOTOS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
ESSAI = re.compile(r"essai-[\w-]+")
JETON = secrets.token_urlsafe(16)
SANS_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Application:
    def __init__(self, fichiers):
        self.verrou = threading.RLock()
        self.depot = [f for f in fichiers if f.is_file() and f.suffix.lower() in VIDEOS | PHOTOS]
        self.processus = None
        self.travail = None  # suivi du calcul en cours ou du dernier terminé
        self.dernier_signe = time.time()
        self.fermeture = None

    def occupe(self):
        return self.processus is not None and self.processus.poll() is None

    # --- calcul -------------------------------------------------------------------------------------

    def demarrer(self, arguments, genre):
        with self.verrou:
            if self.occupe():
                return False
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            self.travail = dict(genre=genre, debut=time.time(), fin=None, etapes=[], essais=[], detail="",
                                fraction=0.0, erreur="", arrete=False, signe=time.time())
            self.processus = subprocess.Popen(
                [str(python), "-u", str(KIT / "app" / "principal.py"), *arguments],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", env={**os.environ, "E3D_SUIVI": "1", "PYTHONUTF8": "1"},
                creationflags=SANS_CONSOLE, start_new_session=os.name != "nt")
            threading.Thread(target=self.suivre, args=(self.processus, self.travail), daemon=True).start()
            return True

    def suivre(self, processus, travail):
        fin = []
        for ligne in processus.stdout:
            if not ligne.startswith("@@ "):
                fin = (fin + [ligne.rstrip()])[-8:]
                continue
            try:
                e = json.loads(ligne[3:])
            except ValueError:
                continue
            with self.verrou:
                travail["signe"] = time.time()
                self.noter(travail, e)
        processus.wait()
        with self.verrou:
            travail["fin"] = time.time()
            if processus.returncode and not travail["arrete"] and not any(
                    x["etat"] == "echec" for x in travail["etapes"]):
                travail["erreur"] = "Le calcul s'est arrêté.\n" + "\n".join(fin)

    @staticmethod
    def noter(travail, e):
        if e["type"] == "plan":
            travail["etapes"] = [dict(x, etat="attente", duree=0, message="") for x in e["etapes"]]
        elif e["type"] == "essai":
            travail["essais"].append(e["dossier"])
        elif e["type"] == "etape":
            for x in travail["etapes"]:
                if x["nom"] == e["nom"] and (x["mode"] == e["mode"] or e["nom"] == "relief"):
                    x.update(etat={"debut": "cours"}.get(e["etat"], e["etat"]), duree=e.get("duree", 0),
                             message=e.get("message", ""))
            travail["fraction"], travail["detail"] = 0.0, ""
        elif e["type"] == "avancement":
            travail["fraction"], travail["detail"] = e["fraction"], e["detail"]

    def arreter(self):
        with self.verrou:
            if not self.occupe():
                return
            self.travail["arrete"] = True
            if os.name == "nt":  # /T : arrête aussi les moteurs lancés par le calcul
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.processus.pid)],
                               capture_output=True, creationflags=SANS_CONSOLE)
            else:
                os.killpg(self.processus.pid, signal.SIGKILL)

    # --- lecture des résultats ----------------------------------------------------------------------

    @staticmethod
    def essai(nom):
        """Résumé d'un dossier d'essai, tiré de ses seuls fichiers."""
        dossier = RESULTATS / nom
        try:
            etat = json.loads((dossier / "etat.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            etat = {}
        images = sorted(p.name for p in (dossier / "images").glob("*.jpg"))
        placees = sorted(p.name for p in (dossier / "redresse" / "images").glob("*.jpg"))
        return dict(nom=nom, etat=etat, images=images, placees=placees,

                    balade=(dossier / "balade.html").exists(), volume=(dossier / "balade-volume.html").exists(),
                    relief=(dossier / "balade-relief.html").exists(),
                    rapport=(dossier / "rapport.txt").exists(),
                    rapport_relief=(dossier / "rapport-relief.txt").exists())

    @staticmethod
    def reprenable(nom):
        """Nom de l'essai à continuer, s'il n'est pas allé au bout et que ses images sont prêtes."""
        def lire(n):
            try:
                return json.loads((RESULTATS / n / "reprise.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
        r = lire(nom) if nom else {}
        if "de" in r:
            nom, r = r["de"], lire(r["de"])
        if r.get("fini") is False and f"{nom}:images" in r.get("faites", {}):
            return nom
        return ""

    def instantane(self, demande):
        with self.verrou:
            travail = None
            if self.travail:
                travail = dict(self.travail, etapes=[dict(x) for x in self.travail["etapes"]],
                               essais=list(self.travail["essais"]), actif=self.occupe(),
                               ecoule=round((self.travail["fin"] or time.time()) - self.travail["debut"]),
                               silence=round(time.time() - self.travail["signe"]))
            depot = [dict(nom=f.name, taille=f.stat().st_size, video=f.suffix.lower() in VIDEOS)
                     for f in self.depot if f.exists()]
        anciens = sorted((d.name for d in RESULTATS.glob("essai-*") if d.is_dir()), reverse=True)
        montres = travail["essais"] if travail else []
        if ESSAI.fullmatch(demande or "") and (RESULTATS / demande).is_dir():
            montres = [demande]
        # À reprendre : l'essai choisi dans la liste, sinon le dernier, s'il a été coupé en route.
        cible = demande if demande in anciens else anciens[0] if anciens else ""
        return dict(a_reprendre=self.reprenable(cible), depot=depot, travail=travail, essais=[self.essai(n) for n in montres], anciens=anciens[:20])

    # --- dépôt --------------------------------------------------------------------------------------

    def vider(self):
        with self.verrou:
            if not self.occupe():
                self.depot = []
                shutil.rmtree(DEPOT, ignore_errors=True)

    def recevoir(self, nom, flux, taille):
        nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(nom).name) or "fichier"
        if Path(nom).suffix.lower() not in VIDEOS | PHOTOS:
            return False
        DEPOT.mkdir(parents=True, exist_ok=True)
        cible = DEPOT / nom
        try:
            with open(cible, "wb") as f:
                while taille > 0:
                    bloc = flux.read(min(taille, 1 << 20))
                    if not bloc:
                        break
                    f.write(bloc)
                    taille -= len(bloc)
        except OSError:  # disque plein, nom refusé
            traceback.print_exc()
            taille = taille or 1
        if taille:
            cible.unlink(missing_ok=True)
            return False
        with self.verrou:
            if cible not in self.depot:
                self.depot.append(cible)
        return True


class Requetes(BaseHTTPRequestHandler):
    app = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *arguments):
        pass

    def autorise(self):
        """Seule la fenêtre ouverte par ce programme peut parler au serveur."""
        hote = self.headers.get("Host", "")
        url = urlparse(self.path)
        morceaux = [unquote(m) for m in url.path.split("/") if m]
        ok = (hote == f"127.0.0.1:{self.server.server_port}" and len(morceaux) >= 2
              and secrets.compare_digest(morceaux[0].encode(), JETON.encode()))
        if not ok:
            self.close_connection = True
            self.envoyer(403, b"interdit", "text/plain")
            return None
        return morceaux[1:], {k: v[0] for k, v in parse_qs(url.query).items()}

    def envoyer(self, code, corps, genre, entetes=()):
        self.send_response(code)
        self.send_header("Content-Type", genre)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        for nom, valeur in entetes:
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(corps)

    def json(self, donnees, code=200):
        self.envoyer(code, json.dumps(donnees, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def fichier(self, chemin):
        """Envoie un fichier, par tranches pour que la vidéo puisse être parcourue."""
        if not chemin.is_file():
            return self.envoyer(404, b"absent", "text/plain")
        taille = chemin.stat().st_size
        debut, fin, code = 0, taille - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m[1] or m[2]):
            debut = int(m[1]) if m[1] else max(0, taille - int(m[2]))
            fin = min(int(m[2]), taille - 1) if m[1] and m[2] else taille - 1
            code = 206
            if debut > fin:
                return self.envoyer(416, b"", "text/plain", [("Content-Range", f"bytes */{taille}")])
        genre = {".mov": "video/mp4", ".m4v": "video/mp4", ".txt": "text/plain; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".html": "text/html; charset=utf-8"}.get(
            chemin.suffix.lower()) or mimetypes.guess_type(chemin.name)[0] or "application/octet-stream"
        self.send_response(code)
        self.send_header("Content-Type", genre)
        self.send_header("Content-Length", str(fin - debut + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if code == 206:
            self.send_header("Content-Range", f"bytes {debut}-{fin}/{taille}")
        self.end_headers()
        with open(chemin, "rb") as f:
            f.seek(debut)
            reste = fin - debut + 1
            while reste > 0:
                bloc = f.read(min(reste, 1 << 18))
                if not bloc:
                    break
                self.wfile.write(bloc)
                reste -= len(bloc)

    def do_GET(self):
        demande = self.autorise()
        if not demande:
            return
        chemin, q = demande
        app = self.app
        app.dernier_signe, app.fermeture = time.time(), None
        try:
            if chemin[0] == "page" and len(chemin) == 2 and chemin[1] in ("index.html", "page.js", "page.css"):
                self.fichier(ICI / chemin[1])
            elif chemin == ["api", "etat"]:
                self.json(app.instantane(q.get("essai")))
            elif chemin[0] == "depot" and len(chemin) >= 2:
                f = next((f for f in app.depot if f.name == chemin[1]), None)
                self.fichier(f) if f else self.envoyer(404, b"absent", "text/plain")
            elif chemin[0] == "f" and len(chemin) >= 3 and ESSAI.fullmatch(chemin[1]):
                racine = (RESULTATS / chemin[1]).resolve()
                cible = racine.joinpath(*chemin[2:]).resolve()
                if racine not in cible.parents:
                    return self.envoyer(403, b"interdit", "text/plain")
                self.fichier(cible)
            else:
                self.envoyer(404, b"absent", "text/plain")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def do_POST(self):
        demande = self.autorise()
        if not demande:
            return
        chemin, q = demande
        app = self.app
        app.dernier_signe = time.time()
        taille = int(self.headers.get("Content-Length") or 0)
        if chemin == ["api", "depot"]:
            ok = app.recevoir(q.get("nom", ""), self.rfile, taille)
            if not ok:
                self.close_connection = True
            return self.json(dict(ok=ok), 200 if ok else 400)
        corps = self.rfile.read(taille) if taille else b""
        if chemin == ["api", "fermer"]:
            app.fermeture = time.time() + 6  # un rechargement de la page annule la fermeture
            return self.json(dict(ok=True))
        app.fermeture = None
        try:
            donnees = json.loads(corps or b"{}")
        except ValueError:
            return self.json(dict(ok=False), 400)
        essai = str(donnees.get("essai", ""))
        essai = essai if ESSAI.fullmatch(essai) and (RESULTATS / essai).is_dir() else ""
        ok = False
        if chemin == ["api", "lancer"]:
            mode = str(donnees.get("mode"))
            sources = [str(f) for f in app.depot if f.exists()]
            options = None
            if mode in ("1", "2", "3"):
                options = ["--mode", mode]
            elif mode == "objet":
                options = ["--objet"]
                try:
                    cm = float(str(donnees.get("hauteur", "")).replace(",", "."))
                    if 0.5 <= cm <= 500:
                        options += ["--hauteur", str(cm)]
                except ValueError:
                    pass
            if options and sources:
                ok = app.demarrer([*options, *sources], "essai")
        elif chemin == ["api", "reprendre"] and essai:
            ok = app.demarrer(["--reprendre", essai], "essai")
        elif chemin == ["api", "arreter"]:
            app.arreter()
            ok = True
        elif chemin == ["api", "vider"]:
            app.vider()
            ok = True
        elif chemin == ["api", "dossier"] and essai and os.name == "nt":
            os.startfile(RESULTATS / essai)  # noqa: S606
            ok = True
        self.json(dict(ok=ok))


def ouvrir_fenetre(adresse):
    candidats = []
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            candidats += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                          Path(base) / "Google/Chrome/Application/chrome.exe"]
    for navigateur in candidats:
        if navigateur.is_file():
            subprocess.Popen([str(navigateur), f"--app={adresse}", "--window-size=1200,880"])
            return
    webbrowser.open(adresse)


def surveiller(app, serveur):
    """Arrête le programme quand la fenêtre est fermée."""
    while True:
        time.sleep(1)
        maintenant = time.time()
        fermee = app.fermeture and maintenant > app.fermeture
        # Sans nouvelles depuis longtemps (navigateur planté) : on laisse d'abord finir un calcul.
        perdue = maintenant - app.dernier_signe > 240 and not app.occupe()
        if fermee or perdue:
            app.arreter()
            serveur.shutdown()
            return


def main():
    arguments = sys.argv[1:]
    sans_fenetre = "--sans-fenetre" in arguments
    fichiers = [Path(a).resolve() for a in arguments if a != "--sans-fenetre"]
    if not fichiers and (KIT / "deposez-ici").is_dir():
        fichiers = sorted((KIT / "deposez-ici").iterdir())
    shutil.rmtree(DEPOT, ignore_errors=True)
    app = Application(fichiers)
    Requetes.app = app
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Requetes)
    serveur.daemon_threads = True
    adresse = f"http://127.0.0.1:{serveur.server_port}/{quote(JETON)}/page/index.html"
    threading.Thread(target=surveiller, args=(app, serveur), daemon=True).start()
    if sans_fenetre:
        print(adresse, flush=True)
    else:
        ouvrir_fenetre(adresse)
    serveur.serve_forever()


if __name__ == "__main__":
    try:
        if sys.stdout is None:  # pythonw : pas de console
            (KIT / "moteurs").mkdir(exist_ok=True)
            sys.stdout = sys.stderr = open(KIT / "moteurs" / "fenetre.log", "w", encoding="utf-8")
        main()
    except Exception:
        traceback.print_exc()
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, traceback.format_exc()[-900:], "La fenêtre n'a pas pu s'ouvrir", 16)
        sys.exit(1)
