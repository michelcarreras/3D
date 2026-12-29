"""Envoie site/index.html dans www/3d sur l'hébergement, et rien d'autre.

Lancé par .github/workflows/mettre-en-ligne.yml. Le journal est public :
ne rien y afficher des autres dossiers du serveur.
"""
import ftplib
import io
import os
import sys
from pathlib import Path

MARQUE = "kit d'essai pour Windows"
page = Path(__file__).resolve().parent.parent / "site" / "index.html"


def noms(ftp):
    return {n.rsplit("/", 1)[-1] for n in ftp.nlst()} - {".", ".."}


serveur = os.environ["FTP_SERVER"].strip()
if "://" in serveur:
    serveur = serveur.split("://", 1)[1]
serveur = serveur.strip("/")

ftp = ftplib.FTP_TLS(timeout=60)
ftp.connect(serveur, 21)
ftp.login(os.environ["FTP_LOGIN"], os.environ["FTP_PASS"])  # chiffre avant d'envoyer le mot de passe
ftp.prot_p()

if "www" not in noms(ftp):
    sys.exit("Pas de dossier www à la racine du compte FTP : arrêt sans rien écrire.")
ftp.cwd("www")
if "3d" not in noms(ftp):
    ftp.mkd("3d")
    print("Dossier www/3d créé.")
ftp.cwd("3d")

presents = noms(ftp)
if "index.php" in presents:
    sys.exit("www/3d contient déjà un index.php : arrêt sans rien écrire.")
if "index.html" in presents:
    ancien = io.BytesIO()
    ftp.retrbinary("RETR index.html", ancien.write)
    if MARQUE not in ancien.getvalue().decode("utf-8", "replace"):
        sys.exit("www/3d contient déjà une autre page : arrêt sans rien écrire.")

with page.open("rb") as f:
    ftp.storbinary("STOR index.html", f)
ftp.quit()
print("Page envoyée dans www/3d.")
