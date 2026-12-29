"""Envoie site/index.html dans www/3d sur l'hébergement, et rien d'autre.

En SFTP uniquement : en cas d'échec, on s'arrête, sans repli sur le FTP en clair.
Lancé par .github/workflows/mettre-en-ligne.yml. Le journal est public :
ne rien y afficher des autres dossiers du serveur.
"""
import base64
import hashlib
import os
import sys
from pathlib import Path

import paramiko

# Empreintes des clés du serveur, relevées le 29/12/2026. Si elles changent,
# on n'envoie pas le mot de passe.
EMPREINTES = {
    "STQIT3bw7l51NtJu4YsIEJppYaBqM3kKX20ysmP7e9s",  # ED25519
    "uBdcYlNYrlPPo8xeRsUSiH4T6qCWED1OgR01zlLVKPg",  # RSA
}
MARQUE = "kit d'essai pour Windows"
page = Path(__file__).resolve().parent.parent / "site" / "index.html"

serveur = os.environ["FTP_SERVER"].strip().split("://")[-1].strip("/")
transport = paramiko.Transport((serveur, 22))
transport.start_client(timeout=60)
cle = base64.b64encode(hashlib.sha256(transport.get_remote_server_key().asbytes()).digest())
if cle.decode().rstrip("=") not in EMPREINTES:
    sys.exit("La clé du serveur n'est pas celle attendue : arrêt avant l'envoi du mot de passe.")
transport.auth_password(os.environ["FTP_LOGIN"], os.environ["FTP_PASS"])
sftp = paramiko.SFTPClient.from_transport(transport)

if "www" not in sftp.listdir("."):
    sys.exit("Pas de dossier www à la racine du compte : arrêt sans rien écrire.")
if "3d" not in sftp.listdir("www"):
    sftp.mkdir("www/3d")
    print("Dossier www/3d créé.")
presents = sftp.listdir("www/3d")
if "index.php" in presents:
    sys.exit("www/3d contient déjà un index.php : arrêt sans rien écrire.")
if "index.html" in presents:
    with sftp.open("www/3d/index.html") as f:
        if MARQUE not in f.read().decode("utf-8", "replace"):
            sys.exit("www/3d contient déjà une autre page : arrêt sans rien écrire.")

sftp.put(str(page), "www/3d/index.html")
sftp.close()
transport.close()
print("Page envoyée dans www/3d, en SFTP.")
