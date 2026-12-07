// Live 3D preview of a PBR material: a sphere (or cube or flat panel) lit by
// a studio environment, using three.js. Renders on demand (after a change or
// while dragging), so it costs nothing while idle. Returns null when WebGL is
// not available; the panel then shows the 2D lit preview instead.
import {
  ACESFilmicToneMapping, BoxGeometry, DirectionalLight, Mesh, MeshStandardMaterial,
  PerspectiveCamera, PlaneGeometry, PMREMGenerator, RepeatWrapping, Scene, SphereGeometry,
  SRGBColorSpace, TextureLoader, WebGLRenderer,
} from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

const SHAPES = {
  sphere: () => new SphereGeometry(1, 96, 64),
  cube: () => new BoxGeometry(1.45, 1.45, 1.45),
  plane: () => new PlaneGeometry(2.2, 2.2),
};

// How often the texture repeats on each shape for "tiles" = 1: the sphere is
// twice as wide (around) as it is tall, so it gets twice the repeats across.
export function repeatFor(shape, tiles) {
  const t = Math.max(1, Number(tiles) || 1);
  return shape === 'sphere' ? [2 * t, t] : [t, t];
}

export function createViewer(canvas) {
  let renderer;
  try {
    renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true });
  } catch (err) {
    console.warn('[SuperMats] WebGL not available', err);
    return null;
  }
  if (!renderer.getContext()) return null;
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.toneMappingExposure = 0.9;

  const scene = new Scene();
  const pmrem = new PMREMGenerator(renderer);
  const envMap = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environment = envMap;
  const sun = new DirectionalLight(0xffffff, 1.6);
  sun.position.set(3, 4, 5);
  scene.add(sun);

  const camera = new PerspectiveCamera(35, 1, 0.1, 50);
  camera.position.set(0, 0, 4.2);

  const material = new MeshStandardMaterial({ roughness: 1, metalness: 0 });
  let shape = 'sphere';
  let tiles = 1;
  const mesh = new Mesh(SHAPES.sphere(), material);
  mesh.rotation.set(0.35, -0.6, 0);
  scene.add(mesh);

  const loader = new TextureLoader();
  const textures = {};
  const urls = {};
  let frame = 0;

  function draw() {
    frame = 0;
    const { clientWidth: w, clientHeight: h } = canvas;
    if (w && h && (canvas.width !== Math.round(w * renderer.getPixelRatio()) || canvas.height !== Math.round(h * renderer.getPixelRatio()))) {
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
    renderer.render(scene, camera);
  }
  const request = () => { if (!frame) frame = requestAnimationFrame(draw); };

  function applyRepeat() {
    const [rx, ry] = repeatFor(shape, tiles);
    Object.values(textures).forEach((tex) => tex.repeat.set(rx, ry));
  }

  const slots = { color: 'map', normal: 'normalMap', roughness: 'roughnessMap', ao: 'aoMap' };

  function setMap(kind, url) {
    const slot = slots[kind];
    if ((url || null) === (urls[kind] || null)) return;
    urls[kind] = url || null;
    if (!url) {
      if (textures[kind]) { textures[kind].dispose(); delete textures[kind]; }
      material[slot] = null;
      material.needsUpdate = true;
      request();
      return;
    }
    loader.load(url, (tex) => {
      if (urls[kind] !== url) { tex.dispose(); return; } // a newer map arrived meanwhile
      tex.wrapS = RepeatWrapping;
      tex.wrapT = RepeatWrapping;
      tex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      if (kind === 'color') tex.colorSpace = SRGBColorSpace;
      textures[kind]?.dispose();
      textures[kind] = tex;
      material[slot] = tex;
      applyRepeat();
      material.needsUpdate = true;
      request();
    });
  }

  // Drag to turn the shape.
  let drag = null;
  canvas.addEventListener('pointerdown', (e) => {
    drag = { x: e.clientX, y: e.clientY, rx: mesh.rotation.x, ry: mesh.rotation.y };
    canvas.setPointerCapture?.(e.pointerId);
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!drag) return;
    mesh.rotation.y = drag.ry + (e.clientX - drag.x) * 0.01;
    mesh.rotation.x = Math.max(-1.4, Math.min(1.4, drag.rx + (e.clientY - drag.y) * 0.01));
    request();
  });
  const stop = () => { drag = null; };
  canvas.addEventListener('pointerup', stop);
  canvas.addEventListener('pointercancel', stop);

  request();

  return {
    // maps: { color, normal, roughness, ao } as data URLs; missing = off.
    setMaps(maps) {
      Object.keys(slots).forEach((kind) => setMap(kind, maps[kind]));
    },
    setMetallic(value) {
      material.metalness = Math.max(0, Math.min(1, Number(value) || 0));
      request();
    },
    setShape(name) {
      if (!SHAPES[name] || name === shape) return;
      shape = name;
      mesh.geometry.dispose();
      mesh.geometry = SHAPES[name]();
      mesh.rotation.set(name === 'plane' ? -0.5 : 0.35, name === 'plane' ? 0 : -0.6, 0);
      applyRepeat();
      request();
    },
    setTiles(value) {
      tiles = value;
      applyRepeat();
      request();
    },
    snapshot() {
      draw();
      return canvas.toDataURL('image/png');
    },
    dispose() {
      if (frame) cancelAnimationFrame(frame);
      Object.values(textures).forEach((t) => t.dispose());
      mesh.geometry.dispose();
      material.dispose();
      envMap.dispose();
      pmrem.dispose();
      renderer.dispose();
    },
  };
}
