// La page interroge le serveur local et redessine ce qui a changé. Aucune bibliothèque.
const base = location.pathname.split('/page/')[0];
const $ = (id) => document.getElementById(id);
let etat = null;
let choisi = '';           // essai précédent affiché à la demande
let envoiEnCours = false;
const vu = {};             // signatures de ce qui est déjà dessiné

const api = async (chemin, corps) => {
  const r = await fetch(`${base}/api/${chemin}`, corps === undefined ? undefined : { method: 'POST', body: JSON.stringify(corps) });
  return r.json();
};
const fichier = (essai, chemin) => `${base}/f/${essai}/${chemin}`;
const duree = (s) => (s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`);
const element = (nom, proprietes = {}, ...enfants) => {
  const e = Object.assign(document.createElement(nom), proprietes);
  e.append(...enfants);
  return e;
};
const change = (cle, valeur) => {
  const s = JSON.stringify(valeur);
  if (vu[cle] === s) return false;
  vu[cle] = s;
  return true;
};
function avis(texte) {
  $('avis').textContent = texte;
  $('avis').hidden = !texte;
}

// --- dépôt ---------------------------------------------------------------------------------------

const VIDEO = /\.(mp4|mov|m4v|avi|mkv|webm|3gp)$/i;
const PHOTO = /\.(jpe?g|png|bmp|webp|tiff?)$/i;

function envoyer(f, fait, total) {
  return new Promise((ok, echec) => {
    const x = new XMLHttpRequest();
    x.open('POST', `${base}/api/depot?nom=${encodeURIComponent(f.name)}`);
    x.upload.onprogress = (e) => { $('envoi').querySelector('progress').value = (fait + e.loaded) / total; };
    x.onload = () => (x.status === 200 ? ok() : echec(new Error(f.name)));
    x.onerror = () => echec(new Error(f.name));
    x.send(f);
  });
}

async function deposer(liste) {
  if (envoiEnCours || etat?.travail?.actif) return;
  const tous = [...liste];
  let fichiers = tous.filter((f) => VIDEO.test(f.name) || PHOTO.test(f.name));
  const videos = fichiers.filter((f) => VIDEO.test(f.name));
  if (videos.length) fichiers = [videos[0]];
  if (!fichiers.length) {
    avis('Ces fichiers ne sont pas lus. Il faut une vidéo (MP4, MOV) ou des photos en JPG ou PNG. Le format HEIC ne passe pas.');
    return;
  }
  avis(videos.length > 1 ? `Une seule vidéo à la fois : ${videos[0].name} est gardée.` : '');
  envoiEnCours = true;
  $('envoi').hidden = false;
  const total = fichiers.reduce((s, f) => s + f.size, 0) || 1;
  let fait = 0;
  try {
    // Une nouvelle vidéo remplace ce qui était là ; des photos s'ajoutent aux photos.
    if (videos.length || etat?.depot.some((f) => f.video)) await api('vider', {});
    for (const [i, f] of fichiers.entries()) {
      $('envoi').querySelector('span').textContent = `${i + 1} sur ${fichiers.length}`;
      await envoyer(f, fait, total);
      fait += f.size;
    }
  } catch (e) {
    avis(`Impossible de copier ${e.message}. Vérifie la place libre sur le disque.`);
  }
  envoiEnCours = false;
  $('envoi').hidden = true;
  choisi = '';
  actualiser();
}

$('choix').onchange = (e) => { deposer(e.target.files); e.target.value = ''; };
addEventListener('dragover', (e) => { e.preventDefault(); document.body.classList.add('survol'); });
addEventListener('dragleave', (e) => { if (!e.relatedTarget) document.body.classList.remove('survol'); });
addEventListener('drop', (e) => {
  e.preventDefault();
  document.body.classList.remove('survol');
  if (e.dataTransfer?.files.length) deposer(e.dataTransfer.files);
});
$('vider').onclick = async () => { await api('vider', {}); avis(''); actualiser(); };

function dessinerDepot(depot) {
  if (!change('depot', depot)) return;
  $('apercu').hidden = !depot.length;
  const video = document.querySelector('video');
  const film = depot.find((f) => f.video);
  $('sans-apercu').hidden = true;
  video.hidden = !film;
  if (film) {
    video.onerror = () => { video.hidden = true; $('sans-apercu').hidden = false; };
    // Certains téléphones filment en HEVC : le son passe parfois sans l'image.
    video.onloadedmetadata = () => { if (!video.videoWidth) video.onerror(); };
    video.src = `${base}/depot/${encodeURIComponent(film.nom)}`;
  } else {
    video.removeAttribute('src');
    video.load();
  }
  $('photos').hidden = !!film || !depot.length;
  $('photos').replaceChildren(...(film ? [] : depot.slice(0, 200).map(
    (f) => element('img', { src: `${base}/depot/${encodeURIComponent(f.nom)}`, alt: f.nom, loading: 'lazy' }))));
  const mo = depot.reduce((s, f) => s + f.taille, 0) / 1e6;
  $('nom-depot').textContent = `${film ? film.nom : `${depot.length} photo${depot.length > 1 ? 's' : ''}`} (${mo.toFixed(0)} Mo)`;
}

// --- calcul --------------------------------------------------------------------------------------

$('lancer').onclick = async () => {
  choisi = '';
  $('visite').hidden = true;
  $('balade').removeAttribute('src');
  $('lancer').disabled = true;
  const objet = document.querySelector('input[name=sujet]:checked').value === 'objet';
  await api('lancer', objet ? { mode: 'objet', hauteur: $('hauteur').value }
    : { mode: '2' });
  actualiser();
};
for (const r of document.querySelectorAll('input[name=sujet]')) {
  r.onchange = () => {
    for (const e of document.querySelectorAll('.pour-objet')) e.hidden = r.value !== 'objet';
    for (const e of document.querySelectorAll('.pour-lieu')) e.hidden = r.value === 'objet';
  };
}
$('arreter').onclick = async () => { await api('arreter', {}); actualiser(); };
$('reprendre').onclick = async () => {
  const essai = etat.a_reprendre;
  choisi = '';
  $('anciens').value = '';
  $('reprendre').disabled = true;
  await api('reprendre', { essai });
  $('reprendre').disabled = false;
  await actualiser();
  $('suivi').scrollIntoView({ behavior: 'smooth' });
};

const libelle = (n) => {
  const m = n.match(/essai-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)\d\d-(.*)/);
  if (!m) return n;
  const sorte = { objet: ', objet', 'sans-ia': ', sans IA' }[m[6]] || '';
  return `${m[3]}/${m[2]} à ${m[4]} h ${m[5]}${sorte}`;
};

const total = (t) => t.etapes.reduce((s, e) => s + e.poids, 0) || 1;
const fait = (t) => t.etapes.reduce((s, e) => s + e.poids * (e.etat === 'fin' ? 1 : e.etat === 'cours' ? t.fraction : 0), 0);
const pourcent = (t) => Math.round((100 * fait(t)) / total(t));

// Barre fixe en bas de fenêtre : visible où qu'on soit dans la page, tant que le calcul tourne.
function dessinerTemoin(t) {
  const actif = !!t?.actif;
  $('temoin').hidden = !actif;
  document.body.classList.toggle('calcule', actif);
  if (!actif) return;
  const e = t.etapes.find((x) => x.etat === 'cours');
  $('temoin-titre').textContent = `Calcul en cours : ${pourcent(t)} % en ${duree(t.ecoule)}`;
  $('temoin-etape').textContent = e ? `${e.titre}${t.detail ? `, ${t.detail}` : ''}` : '';
  // La pose des photos ne dit rien tant qu'elle travaille : son silence n'a rien d'anormal.
  const muet = t.silence > 120 && e?.nom !== 'habillage';
  $('temoin').classList.toggle('muet', muet);
  $('temoin-vie').textContent = muet
    ? `Aucune nouvelle depuis ${duree(t.silence)}. Certaines étapes restent muettes un moment. Au-delà de 15 min, arrête et envoie le fichier journal.txt du dossier de l’essai.`
    : `Dernier signe d’activité il y a ${duree(t.silence)}.`;
}
$('temoin-voir').onclick = () => $('suivi').scrollIntoView({ behavior: 'smooth' });

function dessinerSuivi(t) {
  $('suivi').hidden = !t || !!choisi;
  if (!t) return;
  $('barre').value = fait(t) / total(t);
  const echec = t.etapes.find((e) => e.etat === 'echec');
  const complet = !t.actif && t.etapes.length && t.etapes.every((e) => e.etat === 'fin');
  $('titre-suivi').textContent = t.actif ? `Calcul en cours : ${pourcent(t)} %`
    : t.arrete ? 'Calcul interrompu' : complet ? 'Calcul terminé' : 'Le calcul n’a pas abouti';
  $('detail').textContent = t.actif ? t.detail : '';
  $('temps').textContent = duree(t.ecoule);
  $('arreter').hidden = !t.actif;
  $('garde').hidden = !t.actif;
  $('erreur').hidden = !t.erreur;
  $('erreur').textContent = t.erreur;
  if (!change('etapes', [t.etapes, echec])) return;
  const marques = { attente: '·', cours: '›', fin: '✓', echec: '✗' };
  const deux = new Set(t.etapes.map((e) => e.mode)).size > 1;
  $('etapes').replaceChildren(...t.etapes.map((e) => element('li', { className: e.etat },
    element('span', {}, marques[e.etat]),
    element('span', {}, deux && !['images', 'placement'].includes(e.nom) ? `${e.titre}, ${e.mode}` : e.titre),
    element('span', {}, e.etat === 'fin' || e.etat === 'echec' ? duree(e.duree) : ''),
    ...(e.message ? [element('small', {}, e.message)] : []))));
}

// --- résultats -----------------------------------------------------------------------------------

function dessinerImages(essais) {
  // Les deux modes partagent les mêmes images : on montre celles du premier essai.
  const e = essais[0];
  $('section-images').hidden = !e?.images.length;
  if (!e || !change('images', [e.nom, e.images, e.placees.length])) return;
  const placees = new Set(e.placees);
  const perdues = placees.size ? e.images.filter((n) => !placees.has(n)).length : 0;
  $('titre-images').textContent = `Images gardées : ${e.images.length}${perdues ? `, dont ${perdues} non situées (pâles)` : ''}`;
  $('images').replaceChildren(...e.images.map((n) => element('img', {
    src: fichier(e.nom, `images/${n}`), alt: n, loading: 'lazy', className: placees.size && !placees.has(n) ? 'perdue' : '',
  })));
}

function dessinerConseils(essais) {
  const liste = [...new Set(essais.flatMap((e) => e.etat.avertissements || []))];
  if (change('conseils', liste)) $('conseils').replaceChildren(...liste.map((t) => element('li', {}, t)));
}

function voir(essai, page, titre) {
  $('visite').hidden = false;
  $('titre-visite').textContent = titre;
  $('balade').src = fichier(essai, page);
  $('visite').scrollIntoView({ behavior: 'smooth' });
}
$('fermer-visite').onclick = () => { $('visite').hidden = true; $('balade').removeAttribute('src'); };
$('grand').onclick = () => $('balade').requestFullscreen();

async function copier(essai, nom, bouton) {
  const texte = await (await fetch(fichier(essai, nom))).text();
  await navigator.clipboard.writeText(texte.replace(/^﻿/, ''));
  bouton.textContent = 'Rapport copié';
  setTimeout(() => { bouton.textContent = 'Copier le rapport'; }, 2000);
}

function fiche(e, actif) {
  const m = e.etat;
  const lignes = [['Sol', m.sol], ['Murs', m.murs_trouves === undefined ? undefined : `${m.murs_trouves} trouvé${m.murs_trouves > 1 ? 's' : ''}, ${m.murs_devines} deviné${m.murs_devines > 1 ? 's' : ''}`],
    ['Plafond', m.plafond], ['Taille', m.emprise], ['Images situées', m.images_placees === undefined ? undefined : `${m.images_placees} sur ${m.images}`],
    ['Volume', m.volume], ['Dimensions', m.dimensions], ['Support', m.support], ['Imprimante 3D', m.stl]].filter(([, v]) => v !== undefined);
  const bouton = (texte, action, classe = '') => element('button', { type: 'button', className: classe, onclick: action }, texte);
  const actions = [];
  // Les anciens essais faits avec et sans IA gardent leur étiquette, pour les distinguer.
  const titre = m.objet ? 'Objet' : m.mode === 'sans IA' ? 'Lieu, sans IA' : 'Lieu';
  if (e.volume) actions.push(bouton(m.objet ? 'Voir l’objet' : 'Se promener', () => voir(e.nom, 'balade-volume.html', titre), 'fort'));
  // Les murs à plat ne servent que de secours, quand le volume n'a pas pu se faire.
  else if (e.balade) actions.push(bouton('Se promener (murs à plat)', () => voir(e.nom, 'balade.html', titre), 'fort'));
  if (e.relief) actions.push(bouton('Voir le relief', () => voir(e.nom, 'balade-relief.html', `Relief ${mode}`)));
  if (e.rapport) actions.push(bouton('Copier le rapport', (ev) => copier(e.nom, 'rapport.txt', ev.target)));
  if (e.rapport_relief) actions.push(bouton('Rapport du relief', (ev) => copier(e.nom, 'rapport-relief.txt', ev.target)));
  actions.push(bouton('Ouvrir le dossier', () => api('dossier', { essai: e.nom })));
  return element('article', {},
    element('h3', {}, titre),
    element('dl', {}, ...lignes.flatMap(([k, v]) => [element('dt', {}, k), element('dd', {}, String(v))])),
    element('div', { className: 'actions' }, ...actions));
}

function dessinerResultats(essais, actif) {
  const prets = essais.filter((e) => e.rapport || e.balade || e.volume);
  $('section-resultats').hidden = !prets.length;
  if (change('resultats', [prets.map((e) => [e.nom, e.etat, e.balade, e.relief, e.rapport, e.rapport_relief, e.volume]), actif])) {
    $('resultats').replaceChildren(...prets.map((e) => fiche(e, actif)));
  }
}

function dessinerAnciens(anciens) {
  $('section-anciens').hidden = !anciens.length;
  if (!change('anciens', anciens)) return;
  $('anciens').replaceChildren(element('option', { value: '' }, 'Revoir un essai…'),
    ...anciens.map((n) => element('option', { value: n }, libelle(n))));
  $('anciens').value = choisi;
}
$('anciens').onchange = (e) => { choisi = e.target.value; $('visite').hidden = true; actualiser(); };

async function actualiser() {
  try {
    etat = await api(`etat${choisi ? `?essai=${choisi}` : ''}`);
  } catch {
    $('temoin').hidden = true;
    $('perdu').hidden = false;
    return;
  }
  $('perdu').hidden = true;
  const actif = !!etat.travail?.actif;
  // Pendant un calcul, on ne peut pas revoir un autre essai : sa progression serait cachée.
  if (actif && choisi) { choisi = ''; return actualiser(); }
  $('anciens').disabled = actif;
  if (actif) $('anciens').value = '';
  dessinerTemoin(etat.travail);
  dessinerDepot(etat.depot);
  dessinerSuivi(etat.travail);
  dessinerResultats(etat.essais, actif);
  dessinerConseils(etat.essais);
  dessinerImages(etat.essais);
  dessinerAnciens(etat.anciens);
  $('lancer').disabled = actif || envoiEnCours || !etat.depot.length;
  $('lancer').textContent = actif ? 'Calcul en cours…' : 'Lancer le calcul';
  $('vider').hidden = actif;
  $('reprise').hidden = actif || !etat.a_reprendre;
  if (etat.a_reprendre) $('reprise').querySelector('p').textContent = `L’essai du ${libelle(etat.a_reprendre)} n’est pas allé au bout.`;
  $('vide').hidden = !!etat.travail || etat.essais.length > 0;
}

async function boucle() {
  await actualiser();
  setTimeout(boucle, etat?.travail?.actif ? 700 : 1500);
}
boucle();

addEventListener('beforeunload', (e) => { if (etat?.travail?.actif) e.preventDefault(); });
addEventListener('pagehide', () => navigator.sendBeacon(`${base}/api/fermer`));
