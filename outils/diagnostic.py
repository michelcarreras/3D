"""Lecture seule : pourquoi l'adresse publique ne sert pas la page. Journal public, aucun nom de dossier."""
import ftplib, io, os, socket, urllib.request, urllib.error

def http(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status, r.geturl(), r.headers.get("Server"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.geturl(), e.headers.get("Server"), e.read()
    except Exception as e:
        return None, url, None, str(e).encode()

accueil = None
for chemin in ("", "3d", "3d/", "3d/index.html", "3D/", "index.html", "index.php"):
    code, fin, srv, corps = http("https://tarkalys.com/" + chemin)
    print(f"/{chemin} -> {code} ({len(corps)} octets, serveur {srv}, adresse finale {fin})")
    if chemin == "":
        accueil = corps

serveur = os.environ["FTP_SERVER"].strip().split("://")[-1].strip("/")
ftp = ftplib.FTP(timeout=60); ftp.connect(serveur, 21)
ftp.login(os.environ["FTP_LOGIN"], os.environ["FTP_PASS"])
print("même machine que le domaine :", socket.gethostbyname(serveur) == socket.gethostbyname("tarkalys.com"))

def noms(d):
    try:
        return {n.rsplit("/", 1)[-1] for n in ftp.nlst(d)} - {".", ".."}
    except ftplib.all_errors:
        return set()

def lire(f):
    b = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + f, b.write)
    except ftplib.all_errors:
        return None
    return b.getvalue()

www = noms("www")
print("www : index.html", "index.html" in www, "/ index.php", "index.php" in www, "/ .htaccess", lire("www/.htaccess") is not None, "/", len(www), "éléments")
print("www/3d contient :", sorted(noms("www/3d")))
ou = []
if accueil:
    for i, d in enumerate([""] + sorted(noms(".")) + ["www/" + n for n in sorted(www)]):
        if lire((d + "/" if d else "") + "index.html") == accueil:
            ou.append("www" if d == "www" else "la racine" if d == "" else "un sous-dossier de www" if d.startswith("www/") else "un dossier hors www")
print("la page d'accueil du domaine est l'index.html de :", ou or "aucun trouvé")
