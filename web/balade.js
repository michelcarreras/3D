// Visite à hauteur d'yeux d'une scène : rectangles texturés (essai) ou maillage GLB (relief).
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

const S = window.SCENE;
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xb9c2c6);
const camera = new THREE.PerspectiveCamera(70, 1, 0.05, 200);
camera.rotation.order = 'YXZ';

const octets = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const murs = [...(S.collisions || [])];
let guides = null;

for (const s of S.surfaces || []) {
  const o = new THREE.Vector3(...s.o), u = new THREE.Vector3(...s.u), v = new THREE.Vector3(...s.v);
  const coins = [o, o.clone().add(u), o.clone().add(u).add(v), o.clone().add(v)];
  const g = new THREE.BufferGeometry().setFromPoints(coins);
  g.setAttribute('uv', new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
  g.setIndex([0, 3, 1, 1, 3, 2]);
  const image = new Image();
  const texture = new THREE.Texture(image);
  texture.colorSpace = THREE.SRGBColorSpace;
  image.onload = () => { texture.needsUpdate = true; };
  image.src = 'data:image/jpeg;base64,' + s.texture;
  scene.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: texture, side: THREE.DoubleSide })));
  if (s.type === 'mur') murs.push([s.o[0], s.o[2], s.o[0] + s.u[0], s.o[2] + s.u[2]]);
}

if (S.glb) {
  const fichiers = new THREE.LoadingManager();
  fichiers.setURLModifier((url) => S.images[url] || url);
  new GLTFLoader(fichiers).parse(octets(S.glb).buffer, '', (gltf) => {
    gltf.scene.traverse((m) => {
      if (m.isMesh) m.material = new THREE.MeshBasicMaterial({ map: m.material.map, side: THREE.DoubleSide });
    });
    const groupe = new THREE.Group();
    groupe.matrixAutoUpdate = false;
    groupe.matrix.set(...S.matrice);
    groupe.add(gltf.scene);
    scene.add(groupe);
  });
}

if (S.points && S.points.length) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(S.points.flat(), 3));
  const c = new THREE.Color();
  g.setAttribute('color', new THREE.Float32BufferAttribute(
    S.couleurs.flatMap(([r, v, b]) => c.setRGB(r / 255, v / 255, b / 255, THREE.SRGBColorSpace).toArray()), 3));
  guides = new THREE.Points(g, new THREE.PointsMaterial({ size: 0.025, vertexColors: true }));
  guides.visible = false;
  scene.add(guides);
}

if (S.titre) document.title = `Balade ${S.titre}`;

// Un objet : on tourne autour au lieu de marcher. Il est posé à zéro et mesure 1 de haut.
let orbite = null;
if (S.orbite) {
  const taille_ = Math.max(1, S.orbite.largeur);
  camera.position.set(1.3 * taille_, 1.1 * taille_, 1.6 * taille_);
  orbite = new OrbitControls(camera, renderer.domElement);
  orbite.target.set(0, 0.45, 0);
  orbite.autoRotate = true;
  orbite.enableDamping = true;
  orbite.addEventListener('start', () => { orbite.autoRotate = false; document.getElementById('aide').hidden = true; });
  document.getElementById('aide').textContent = 'Glisse pour tourner autour, molette ou deux doigts pour zoomer.';
}

function bouton(texte, action, etat) {
  const b = document.createElement('button');
  b.textContent = texte;
  if (etat !== undefined) b.setAttribute('aria-pressed', etat);
  b.onclick = () => { const r = action(); if (r !== undefined) b.setAttribute('aria-pressed', r); b.blur(); };
  document.getElementById('outils').appendChild(b);
}
let traverse = false;
if (guides) bouton('Points calculés', () => (guides.visible = !guides.visible), false);
if (murs.length) bouton('Traverser les murs', () => (traverse = !traverse), false);
if (!S.orbite) bouton('Revenir au départ', () => { depart(); });

let cap = 0, tangage = 0;
function depart() {
  camera.position.set(S.depart.x, 1.55, S.depart.z);
  cap = S.depart.cap;
  tangage = 0;
}
if (!S.orbite) depart();

const touches = new Set();
addEventListener('keydown', (e) => { touches.add(e.code); if (e.code.startsWith('Arrow')) e.preventDefault(); });
addEventListener('keyup', (e) => touches.delete(e.code));
addEventListener('blur', () => touches.clear());

const doigts = new Map();
const toile = renderer.domElement;
toile.addEventListener('pointerdown', (e) => {
  if (S.orbite) return;
  const marche = e.pointerType === 'touch' && e.clientX < innerWidth / 2;
  doigts.set(e.pointerId, { marche, x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY });
  toile.setPointerCapture(e.pointerId);
  document.getElementById('aide').hidden = true;
});
toile.addEventListener('pointermove', (e) => {
  const d = doigts.get(e.pointerId);
  if (!d) return;
  if (!d.marche) {
    cap += (e.clientX - d.x) * 0.005;
    tangage = Math.max(-1.3, Math.min(1.3, tangage + (e.clientY - d.y) * 0.005));
  }
  d.x = e.clientX; d.y = e.clientY;
});
const lacher = (e) => doigts.delete(e.pointerId);
toile.addEventListener('pointerup', lacher);
toile.addEventListener('pointercancel', lacher);

// Le marcheur est un cercle de 25 cm de rayon, repoussé par les murs.
function repousser(p) {
  for (const [ax, az, bx, bz] of murs) {
    const dx = bx - ax, dz = bz - az;
    const t = Math.max(0, Math.min(1, ((p.x - ax) * dx + (p.z - az) * dz) / (dx * dx + dz * dz)));
    const ex = p.x - ax - t * dx, ez = p.z - az - t * dz;
    const d = Math.hypot(ex, ez);
    if (d < 0.25 && d > 1e-6) { p.x += (ex / d) * (0.25 - d); p.z += (ez / d) * (0.25 - d); }
  }
}

const horloge = new THREE.Timer();
renderer.setAnimationLoop((temps) => {
  if (orbite) { orbite.update(); renderer.render(scene, camera); return; }
  horloge.update(temps);
  const dt = Math.min(horloge.getDelta(), 0.05);
  const appui = (...c) => (c.some((k) => touches.has(k)) ? 1 : 0);
  let avant = appui('KeyW', 'ArrowUp') - appui('KeyS', 'ArrowDown');
  let cote = appui('KeyD', 'ArrowRight') - appui('KeyA', 'ArrowLeft');
  for (const d of doigts.values()) {
    if (!d.marche) continue;
    avant += Math.max(-1, Math.min(1, (d.y0 - d.y) / 60));
    cote += Math.max(-1, Math.min(1, (d.x - d.x0) / 60));
  }
  const vitesse = 1.6 * dt;
  const pas = Math.max(1, Math.ceil(vitesse / 0.1));
  for (let i = 0; i < pas; i++) {
    camera.position.x += ((-Math.sin(cap) * avant + Math.cos(cap) * cote) * vitesse) / pas;
    camera.position.z += ((-Math.cos(cap) * avant - Math.sin(cap) * cote) * vitesse) / pas;
    if (!traverse) repousser(camera.position);
  }
  camera.rotation.set(tangage, cap, 0);
  renderer.render(scene, camera);
});

function taille() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
}
addEventListener('resize', taille);
taille();
window.__marcheur = camera;
