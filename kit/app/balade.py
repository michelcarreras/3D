"""Module Balade : assemble une page web autonome (un seul fichier, sans les photos)."""
import base64
import json
from pathlib import Path

from commun import lire_json

ICI = Path(__file__).parent


def b64(chemin):
    return base64.b64encode(Path(chemin).read_bytes()).decode("ascii")


def page(donnees, sortie):
    modele = (ICI / "balade_modele.html").read_text(encoding="utf-8")
    code = (ICI / "balade.js").read_text(encoding="utf-8")
    charge = json.dumps(donnees, separators=(",", ":")).replace("</", "<\\/")
    html = modele.replace("/*DONNEES*/null", charge).replace("/*CODE*/", code.replace("</script", "<\\/script"))
    Path(sortie).write_text(html, encoding="utf-8")


def exporter(travail, sortie):
    scene = lire_json(travail.scene)
    scene["titre"] = lire_json(travail.etat).get("mode", "")
    scene.pop("transfo")
    for s in scene["surfaces"]:
        s["texture"] = b64(travail.textures / f"{s['nom']}.jpg")
    page(scene, sortie)
    travail.note(balade=Path(sortie).name, balade_mo=round(Path(sortie).stat().st_size / 1e6, 1))
    print(f"Balade prête : {sortie}")
