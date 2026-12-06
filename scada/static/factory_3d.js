import * as THREE from "./vendor/three.module.js";
import { OrbitControls } from "./vendor/OrbitControls.js";

const BELT_Y = 0.92;
const PART_BASE_Y = 1.01;
const STAGE_BOUNDS = {
  belt_in: [-2.0, 0.0],
  belt_12: [0.0, 2.0],
  belt_23: [2.0, 4.0],
  belt_out: [4.0, 6.0],
};

const STATION_WORLD_X = {
  s1: -2.9,
  s2: 0.0,
  s3: 2.9,
};

const CAMERA_PRESETS = {
  iso: { pos: [0.4, 6.8, 9.6], target: [0.2, 0.95, 0.0] },
  s1: { pos: [-2.9, 3.1, 4.1], target: [-2.9, 1.15, 0.0] },
  s2: { pos: [0.7, 3.0, 4.0], target: [0.0, 1.25, 0.0] },
  s3: { pos: [3.2, 3.2, 4.2], target: [3.2, 1.15, 0.0] },
  sort: { pos: [5.5, 3.8, 4.8], target: [5.6, 0.85, 0.0] },
  top: { pos: [0.2, 11.8, 0.01], target: [0.2, 0.8, 0.0] },
};

function worldXFromMeters(xMeters) {
  return (Number(xMeters) - 2.0) * 1.45;
}

function makeTextSprite(text, color = "#cbd5e1", bg = "rgba(13, 17, 23, 0.88)") {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = bg;
  ctx.strokeStyle = "rgba(148, 163, 184, 0.45)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.roundRect(4, 6, 248, 52, 10);
  ctx.fill();
  ctx.stroke();
  ctx.font = "bold 24px monospace";
  ctx.fillStyle = color;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, 128, 33);

  const texture = new THREE.CanvasTexture(canvas);
  texture.minFilter = THREE.LinearFilter;
  const material = new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false });
  const sprite = new THREE.Sprite(material);
  sprite.scale.set(1.55, 0.39, 1);
  return sprite;
}

function createTfFrame(label, size = 0.55) {
  const group = new THREE.Group();
  const axes = new THREE.AxesHelper(size);
  group.add(axes);
  const tag = makeTextSprite(label, "#94a3b8", "rgba(15, 23, 42, 0.85)");
  tag.scale.set(1.15, 0.28, 1);
  tag.position.set(0, size + 0.18, 0);
  group.add(tag);
  return group;
}

function createWorkpieceMesh(partType, sharedMats) {
  const group = new THREE.Group();
  if (partType === "A") {
    // Cyan anodized machined manifold billet
    const base = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.16, 0.26), sharedMats.typeA);
    base.position.y = 0.08;
    group.add(base);
    const cap = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.05, 0.18), sharedMats.metalLight);
    cap.position.y = 0.185;
    group.add(cap);
    for (const bx of [-0.06, 0.06]) {
      const bore = new THREE.Mesh(new THREE.CylinderGeometry(0.036, 0.036, 0.02, 12), sharedMats.darkSteel);
      bore.position.set(bx, 0.215, 0);
      group.add(bore);
    }
  } else if (partType === "B") {
    // Amber precision flanged cylindrical gear housing
    const flange = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.17, 0.08, 16), sharedMats.typeB);
    flange.position.y = 0.04;
    group.add(flange);
    const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.105, 0.115, 0.13, 12), sharedMats.typeB);
    hub.position.y = 0.145;
    group.add(hub);
    const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, 0.06, 12), sharedMats.metalLight);
    collar.position.y = 0.23;
    group.add(collar);
  } else {
    // Emerald chamfered sensor chassis
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.30, 0.11, 0.24), sharedMats.typeC);
    body.position.y = 0.055;
    group.add(body);
    const dome = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.09, 0.07, 14), sharedMats.darkSteel);
    dome.position.set(0, 0.145, 0);
    group.add(dome);
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.02, 12), sharedMats.typeC);
    lens.position.set(0, 0.185, 0);
    group.add(lens);
  }
  return group;
}

export class Factory3DViewport {
  constructor(container, { onSelectStation } = {}) {
    this.container = container;
    this.onSelectStation = onSelectStation || (() => {});
    this.active = false;
    this.initialized = false;
    this.motionAllowed = false;
    this.snapshot = null;
    this.snapshotAt = 0;
    this.selectedStation = "s2";
    this.showTfFrames = true;
    this.showLabels = true;
    this.sortedCounts = { A: 0, B: 0, C: 0 };
    this.seenPartTypes = new Map();
    this.activePartIds = new Set();
    this.partMeshes = new Map();
    this.diverterAngle = 0;
    this.diverterTargetAngle = 0;
    this.diverterHoldUntil = 0;
    this.cameraLerp = null;
    this.rafId = null;
    this.lastFrameTime = performance.now();
    this.rollerAngle = 0;
    this.spindleAngle = 0;
    this.turretAngle = 0;
    this.clickableMeshes = [];
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    this.webGLUnavailable = false;
  }

  init() {
    if (this.initialized || !this.container) return;
    try {
      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: "high-performance",
        alpha: false,
      });
    } catch (_err) {
      this.webGLUnavailable = true;
      this.container.innerHTML =
        '<div class="viewport-fallback">WebGL unavailable in this browser context. Switch to 2D Schematic.</div>';
      return;
    }

    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    this.renderer.setClearColor(0x161a20, 1);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.15;
    this.container.innerHTML = "";
    this.container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.fog = new THREE.Fog(0x161a20, 26, 62);

    this.camera = new THREE.PerspectiveCamera(42, 16 / 9, 0.1, 80);
    this.camera.position.set(...CAMERA_PRESETS.iso.pos);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.maxPolarAngle = Math.PI * 0.485;
    this.controls.minDistance = 2.4;
    this.controls.maxDistance = 20;
    this.controls.target.set(...CAMERA_PRESETS.iso.target);
    this.controls.addEventListener("start", () => {
      this.cameraLerp = null;
    });

    this._buildMaterials();
    this._buildLights();
    this._buildEnvironment();
    this._buildConveyors();
    this._buildStations();
    this._buildSortingArea();
    this._buildTfLayer();

    this.partsGroup = new THREE.Group();
    this.scene.add(this.partsGroup);

    this._resizeObserver = new ResizeObserver(() => this.resize());
    this._resizeObserver.observe(this.container);
    this.renderer.domElement.addEventListener("pointerdown", (ev) => this._onPointerDown(ev));

    this.selectStation(this.selectedStation, false);
    this.resize();
    this.initialized = true;
  }

  _buildMaterials() {
    // High-visibility Haas/Siemens/ABB matte industrial palette (solid colors, no neon wash)
    this.mats = {
      frameDark: new THREE.MeshStandardMaterial({ color: 0xd5dce4, roughness: 0.48, metalness: 0.25 }),
      darkSteel: new THREE.MeshStandardMaterial({ color: 0x3b4452, roughness: 0.55, metalness: 0.45 }),
      metalLight: new THREE.MeshStandardMaterial({ color: 0xbac4d0, roughness: 0.3, metalness: 0.72 }),
      beltSurface: new THREE.MeshStandardMaterial({ color: 0x252b34, roughness: 0.9, metalness: 0.06 }),
      roller: new THREE.MeshStandardMaterial({ color: 0x8c97a6, roughness: 0.35, metalness: 0.7 }),
      glass: new THREE.MeshStandardMaterial({
        color: 0xcbd5e1,
        roughness: 0.15,
        metalness: 0.1,
        transparent: true,
        opacity: 0.18,
      }),
      safetyYellow: new THREE.MeshStandardMaterial({ color: 0xe09f1f, roughness: 0.42, metalness: 0.15 }),
      typeA: new THREE.MeshStandardMaterial({ color: 0x2b8cbe, roughness: 0.38, metalness: 0.22 }),
      typeB: new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.38, metalness: 0.22 }),
      typeC: new THREE.MeshStandardMaterial({ color: 0x16a34a, roughness: 0.38, metalness: 0.22 }),
      laser: new THREE.MeshBasicMaterial({ color: 0xef4444, transparent: true, opacity: 0.42, side: THREE.DoubleSide }),
      spark: new THREE.MeshBasicMaterial({ color: 0xfde047, transparent: true, opacity: 0.0 }),
      faultRing: new THREE.MeshBasicMaterial({ color: 0xdc2626, transparent: true, opacity: 0.0, side: THREE.DoubleSide }),
      selectRing: new THREE.MeshBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.85, side: THREE.DoubleSide }),
    };
  }

  _buildLights() {
    // Neutral industrial workshop 3-point lighting so all instruments are clearly visible
    const hemi = new THREE.HemisphereLight(0xf8fafc, 0x3a4350, 1.35);
    this.scene.add(hemi);

    const key = new THREE.DirectionalLight(0xffffff, 1.55);
    key.position.set(6, 12, 9);
    this.scene.add(key);

    const fill = new THREE.DirectionalLight(0xe5e7eb, 0.85);
    fill.position.set(-8, 7, 5);
    this.scene.add(fill);

    const back = new THREE.DirectionalLight(0xdbeafe, 0.5);
    back.position.set(0, 8, -9);
    this.scene.add(back);
  }

  _buildEnvironment() {
    // Matte industrial epoxy floor + crisp metric CAD grid
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(36, 26),
      new THREE.MeshStandardMaterial({ color: 0x20262f, roughness: 0.9, metalness: 0.05 }),
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.005;
    this.scene.add(floor);

    const grid = new THREE.GridHelper(26, 52, 0x384252, 0x29313d);
    grid.position.y = 0.0;
    this.scene.add(grid);

    // Solid safety-yellow floor perimeter marking around the cell
    const borderPts = [
      new THREE.Vector3(-6.4, 0.012, -2.1),
      new THREE.Vector3(7.1, 0.012, -2.1),
      new THREE.Vector3(7.1, 0.012, 2.1),
      new THREE.Vector3(-6.4, 0.012, 2.1),
      new THREE.Vector3(-6.4, 0.012, -2.1),
    ];
    const borderGeo = new THREE.BufferGeometry().setFromPoints(borderPts);
    const borderLine = new THREE.Line(
      borderGeo,
      new THREE.LineBasicMaterial({ color: 0xd99b1e }),
    );
    this.scene.add(borderLine);

    // Floor selection ring that jumps to whichever station is clicked
    this.selectionRing = new THREE.Mesh(
      new THREE.RingGeometry(0.95, 1.08, 32),
      this.mats.selectRing,
    );
    this.selectionRing.rotation.x = -Math.PI / 2;
    this.selectionRing.position.set(0, 0.018, 0);
    this.scene.add(this.selectionRing);
  }

  _buildConveyors() {
    this.rollers = [];
    this.photoEyes = [];
    const segments = [
      { id: "belt_in", x0: -5.85, x1: -3.52 },
      { id: "belt_12", x0: -2.28, x1: -0.78 },
      { id: "belt_23", x0: 0.78, x1: 2.28 },
      { id: "belt_out", x0: 3.52, x1: 5.85 },
    ];

    const rollerGeo = new THREE.CylinderGeometry(0.042, 0.042, 0.56, 10);
    rollerGeo.rotateX(Math.PI / 2);

    for (const seg of segments) {
      const len = seg.x1 - seg.x0;
      const cx = (seg.x0 + seg.x1) / 2;

      // Belt bed
      const bed = new THREE.Mesh(new THREE.BoxGeometry(len, 0.1, 0.62), this.mats.beltSurface);
      bed.position.set(cx, BELT_Y, 0);
      this.scene.add(bed);

      // Side steel guide rails
      for (const rz of [-0.34, 0.34]) {
        const rail = new THREE.Mesh(new THREE.BoxGeometry(len, 0.14, 0.05), this.mats.frameDark);
        rail.position.set(cx, BELT_Y + 0.05, rz);
        this.scene.add(rail);
      }

      // Support legs
      for (const lx of [seg.x0 + 0.22, seg.x1 - 0.22]) {
        for (const lz of [-0.28, 0.28]) {
          const leg = new THREE.Mesh(new THREE.BoxGeometry(0.07, BELT_Y, 0.07), this.mats.darkSteel);
          leg.position.set(lx, BELT_Y / 2, lz);
          this.scene.add(leg);
        }
      }

      // Rollers
      const count = Math.max(4, Math.floor(len / 0.24));
      for (let i = 0; i <= count; i++) {
        const rx = seg.x0 + 0.12 + ((len - 0.24) * i) / count;
        const r = new THREE.Mesh(rollerGeo, this.mats.roller);
        r.position.set(rx, BELT_Y + 0.032, 0);
        this.scene.add(r);
        this.rollers.push(r);
      }

      // Photo-eye optical sensor at exit end of belt
      const eyeMat = new THREE.MeshStandardMaterial({
        color: 0x0ea5e9,
        emissive: 0x0ea5e9,
        emissiveIntensity: 0.05,
      });
      const eye = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.12, 0.06), eyeMat);
      eye.position.set(seg.x1 - 0.12, BELT_Y + 0.15, 0.36);
      this.scene.add(eye);
      this.photoEyes.push({ mesh: eye, mat: eyeMat, worldX: seg.x1 - 0.12 });
    }

    // Infeed feeder frame at start of line
    const feeder = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.65, 0.78), this.mats.frameDark);
    feeder.position.set(-6.05, BELT_Y + 0.15, 0);
    this.scene.add(feeder);
  }

  _registerClickable(mesh, stationKey) {
    mesh.userData.stationKey = stationKey;
    this.clickableMeshes.push(mesh);
  }

  _createAndonTower(x, z) {
    const group = new THREE.Group();
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.45, 8), this.mats.metalLight);
    pole.position.y = 0.22;
    group.add(pole);

    const lampMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      emissive: 0x10b981,
      emissiveIntensity: 0.2,
      roughness: 0.25,
    });
    const lamp = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.065, 0.18, 14), lampMat);
    lamp.position.y = 0.52;
    group.add(lamp);
    group.position.set(x, 2.15, z);
    return { group, lampMat };
  }

  _buildStations() {
    this.labelSprites = [];
    this.stationRefs = {};

    // ---------------- S1: PREPARATION GANTRY CELL ----------------
    const s1Group = new THREE.Group();
    s1Group.position.set(STATION_WORLD_X.s1, 0, 0);

    const s1Bed = new THREE.Mesh(new THREE.BoxGeometry(1.26, BELT_Y, 0.88), this.mats.darkSteel);
    s1Bed.position.y = BELT_Y / 2;
    s1Group.add(s1Bed);
    this._registerClickable(s1Bed, "s1");

    for (const px of [-0.55, 0.55]) {
      for (const pz of [-0.42, 0.42]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.11, 1.35, 0.11), this.mats.frameDark);
        post.position.set(px, BELT_Y + 0.675, pz);
        s1Group.add(post);
        this._registerClickable(post, "s1");
      }
    }
    const s1Top = new THREE.Mesh(new THREE.BoxGeometry(1.26, 0.16, 0.96), this.mats.frameDark);
    s1Top.position.y = BELT_Y + 1.32;
    s1Group.add(s1Top);
    this._registerClickable(s1Top, "s1");

    // Moving gantry head + pneumatic clamps
    const s1Head = new THREE.Group();
    const s1Spindle = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.06, 0.42, 12), this.mats.metalLight);
    s1Head.add(s1Spindle);
    const s1Tip = new THREE.Mesh(
      new THREE.CylinderGeometry(0.025, 0.012, 0.14, 10),
      new THREE.MeshStandardMaterial({ color: 0x22d3ee, emissive: 0x22d3ee, emissiveIntensity: 0.4 }),
    );
    s1Tip.position.y = -0.26;
    s1Head.add(s1Tip);
    s1Head.position.set(0, BELT_Y + 0.95, 0);
    s1Group.add(s1Head);

    const clampL = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.12, 0.07), this.mats.safetyYellow);
    clampL.position.set(0, PART_BASE_Y + 0.06, -0.34);
    const clampR = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.12, 0.07), this.mats.safetyYellow);
    clampR.position.set(0, PART_BASE_Y + 0.06, 0.34);
    s1Group.add(clampL, clampR);

    const s1Andon = this._createAndonTower(0.45, -0.35);
    s1Group.add(s1Andon.group);

    const s1Label = makeTextSprite("S1 PREP CELL", "#e5e7eb", "#1c2128");
    s1Label.position.set(0, 2.95, 0);
    s1Group.add(s1Label);
    this.labelSprites.push(s1Label);

    this.scene.add(s1Group);
    this.stationRefs.s1 = { group: s1Group, head: s1Head, clampL, clampR, andon: s1Andon };

    // ---------------- S2: BOTTLENECK CNC MACHINING CENTER ----------------
    const s2Group = new THREE.Group();
    s2Group.position.set(STATION_WORLD_X.s2, 0, 0);

    const s2Base = new THREE.Mesh(new THREE.BoxGeometry(1.56, BELT_Y, 1.24), this.mats.darkSteel);
    s2Base.position.y = BELT_Y / 2;
    s2Group.add(s2Base);
    this._registerClickable(s2Base, "s2");

    // Heavy CNC back wall, roof & pillars
    const s2Back = new THREE.Mesh(new THREE.BoxGeometry(1.56, 1.55, 0.18), this.mats.frameDark);
    s2Back.position.set(0, BELT_Y + 0.77, -0.53);
    s2Group.add(s2Back);
    this._registerClickable(s2Back, "s2");

    const s2Roof = new THREE.Mesh(new THREE.BoxGeometry(1.62, 0.22, 1.28), this.mats.frameDark);
    s2Roof.position.set(0, BELT_Y + 1.52, 0);
    s2Group.add(s2Roof);
    this._registerClickable(s2Roof, "s2");

    for (const px of [-0.72, 0.72]) {
      const frontPillar = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.5, 0.14), this.mats.frameDark);
      frontPillar.position.set(px, BELT_Y + 0.75, 0.55);
      s2Group.add(frontPillar);
      this._registerClickable(frontPillar, "s2");
    }

    // Tinted front CNC viewport glass
    const s2Glass = new THREE.Mesh(new THREE.BoxGeometry(1.3, 1.15, 0.03), this.mats.glass);
    s2Glass.position.set(0, BELT_Y + 0.8, 0.56);
    s2Group.add(s2Glass);

    // CNC Spindle + Rotating 4-Tool Changeover Turret
    const s2SpindleGroup = new THREE.Group();
    s2SpindleGroup.position.set(0, BELT_Y + 1.12, 0);
    const s2SpindleBody = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.11, 0.45, 16), this.mats.metalLight);
    s2SpindleGroup.add(s2SpindleBody);
    const s2Bit = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.012, 0.28, 10), this.mats.safetyYellow);
    s2Bit.position.y = -0.32;
    s2SpindleGroup.add(s2Bit);
    const s2Spark = new THREE.Mesh(new THREE.OctahedronGeometry(0.11, 0), this.mats.spark);
    s2Spark.position.y = -0.45;
    s2SpindleGroup.add(s2Spark);
    s2Group.add(s2SpindleGroup);

    // Automatic Tool Changer (ATC) Turret — rotates brightly during 4.0 s S2 changeover
    const s2Turret = new THREE.Group();
    s2Turret.position.set(-0.46, BELT_Y + 1.08, -0.18);
    const turretMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.0,
      metalness: 0.7,
      roughness: 0.3,
    });
    const turretDisk = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.08, 12), turretMat);
    turretDisk.rotation.x = Math.PI / 2;
    s2Turret.add(turretDisk);
    for (let i = 0; i < 4; i++) {
      const a = (i * Math.PI) / 2;
      const tool = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.16, 8), this.mats.safetyYellow);
      tool.position.set(Math.cos(a) * 0.16, Math.sin(a) * 0.16, 0.08);
      tool.rotation.x = Math.PI / 2;
      s2Turret.add(tool);
    }
    s2Group.add(s2Turret);

    // Fault perimeter floor halo
    const s2FaultHalo = new THREE.Mesh(new THREE.RingGeometry(1.12, 1.34, 32), this.mats.faultRing);
    s2FaultHalo.rotation.x = -Math.PI / 2;
    s2FaultHalo.position.y = 0.024;
    s2Group.add(s2FaultHalo);

    const s2Andon = this._createAndonTower(0.62, -0.42);
    s2Andon.group.position.y = 2.45;
    s2Group.add(s2Andon.group);

    const s2Label = makeTextSprite("S2 BOTTLENECK CNC", "#fbbf24", "#1c2128");
    s2Label.position.set(0, 3.22, 0);
    s2Group.add(s2Label);
    this.labelSprites.push(s2Label);

    this.scene.add(s2Group);
    this.stationRefs.s2 = {
      group: s2Group,
      spindle: s2SpindleGroup,
      spark: s2Spark,
      turret: s2Turret,
      turretMat,
      faultHalo: s2FaultHalo,
      andon: s2Andon,
    };

    // ---------------- S3: VISION INSPECTION & ROBOTIC SCANNER ----------------
    const s3Group = new THREE.Group();
    s3Group.position.set(STATION_WORLD_X.s3, 0, 0);

    const s3Bed = new THREE.Mesh(new THREE.BoxGeometry(1.26, BELT_Y, 0.88), this.mats.darkSteel);
    s3Bed.position.y = BELT_Y / 2;
    s3Group.add(s3Bed);
    this._registerClickable(s3Bed, "s3");

    // Vision arch
    for (const pz of [-0.42, 0.42]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.32, 0.1), this.mats.frameDark);
      leg.position.set(0, BELT_Y + 0.66, pz);
      s3Group.add(leg);
      this._registerClickable(leg, "s3");
    }
    const s3Arch = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.16, 0.96), this.mats.frameDark);
    s3Arch.position.set(0, BELT_Y + 1.3, 0);
    s3Group.add(s3Arch);
    this._registerClickable(s3Arch, "s3");

    // Sweeping laser scan plane
    const laserPlane = new THREE.Mesh(new THREE.PlaneGeometry(0.06, 0.72), this.mats.laser);
    laserPlane.position.set(0, BELT_Y + 0.72, 0);
    laserPlane.rotation.y = Math.PI / 2;
    laserPlane.visible = false;
    s3Group.add(laserPlane);

    // Articulated inspection robot arm mounted beside S3
    const armBase = new THREE.Group();
    armBase.position.set(0.2, 0, -0.82);
    const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 0.85, 14), this.mats.frameDark);
    pedestal.position.y = 0.425;
    armBase.add(pedestal);
    const shoulder = new THREE.Group();
    shoulder.position.y = 0.88;
    const upperArm = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.68, 0.12), this.mats.safetyYellow);
    upperArm.position.y = 0.34;
    shoulder.add(upperArm);
    const elbow = new THREE.Group();
    elbow.position.y = 0.68;
    const foreArm = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.09, 0.72), this.mats.metalLight);
    foreArm.position.z = 0.34;
    elbow.add(foreArm);
    const camHead = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.1, 0.14), this.mats.darkSteel);
    camHead.position.set(0, -0.05, 0.68);
    elbow.add(camHead);
    shoulder.add(elbow);
    armBase.add(shoulder);
    s3Group.add(armBase);

    const s3Andon = this._createAndonTower(-0.45, -0.35);
    s3Group.add(s3Andon.group);

    const s3Label = makeTextSprite("S3 VISION INSPECT", "#e5e7eb", "#1c2128");
    s3Label.position.set(0, 2.95, 0);
    s3Group.add(s3Label);
    this.labelSprites.push(s3Label);

    this.scene.add(s3Group);
    this.stationRefs.s3 = { group: s3Group, laserPlane, shoulder, elbow, andon: s3Andon };
  }

  _buildSortingArea() {
    // Pneumatic diverter gate at outfeed end
    this.diverterPivot = new THREE.Group();
    this.diverterPivot.position.set(5.82, BELT_Y + 0.16, 0);
    const blade = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.14, 0.06), this.mats.safetyYellow);
    blade.position.x = 0.24;
    this.diverterPivot.add(blade);
    this.scene.add(this.diverterPivot);

    // 3 Color-Coded Output Sorting Bins (A = Cyan, B = Amber, C = Emerald)
    this.bins = {};
    const binConfigs = [
      { key: "A", label: "BIN A", x: 6.15, z: -1.18, color: 0x2b8cbe, hex: "#60a5fa" },
      { key: "B", label: "BIN B", x: 6.55, z: 0.0, color: 0xd97706, hex: "#f59e0b" },
      { key: "C", label: "BIN C", x: 6.15, z: 1.18, color: 0x16a34a, hex: "#4ade80" },
    ];
    for (const cfg of binConfigs) {
      const g = new THREE.Group();
      g.position.set(cfg.x, 0, cfg.z);
      const shell = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.64, 0.72), this.mats.frameDark);
      shell.position.y = 0.32;
      g.add(shell);
      const rim = new THREE.Mesh(
        new THREE.BoxGeometry(0.8, 0.06, 0.76),
        new THREE.MeshStandardMaterial({ color: cfg.color, emissive: cfg.color, emissiveIntensity: 0.05 }),
      );
      rim.position.y = 0.66;
      g.add(rim);
      const fill = new THREE.Mesh(
        new THREE.BoxGeometry(0.64, 0.56, 0.6),
        new THREE.MeshStandardMaterial({ color: cfg.color, roughness: 0.35, metalness: 0.35 }),
      );
      fill.position.y = 0.08;
      fill.scale.y = 0.04;
      g.add(fill);

      const lbl = makeTextSprite(cfg.label, cfg.hex);
      lbl.scale.set(0.95, 0.25, 1);
      lbl.position.set(0, 1.02, 0);
      g.add(lbl);
      this.labelSprites.push(lbl);

      this.scene.add(g);
      this.bins[cfg.key] = { fill, group: g };
    }
  }

  _buildTfLayer() {
    this.tfGroup = new THREE.Group();
    const frames = [
      { name: "base_link", pos: [-5.8, 0.05, 1.35], size: 0.7 },
      { name: "s1_prep_link", pos: [STATION_WORLD_X.s1, BELT_Y + 0.05, 0.62], size: 0.48 },
      { name: "s2_cnc_link", pos: [STATION_WORLD_X.s2, BELT_Y + 0.05, 0.8], size: 0.52 },
      { name: "s3_vision_link", pos: [STATION_WORLD_X.s3, BELT_Y + 0.05, 0.62], size: 0.48 },
      { name: "diverter_link", pos: [5.82, BELT_Y + 0.28, 0.45], size: 0.42 },
    ];
    for (const f of frames) {
      const node = createTfFrame(f.name, f.size);
      node.position.set(...f.pos);
      this.tfGroup.add(node);
    }
    this.tfGroup.visible = this.showTfFrames;
    this.scene.add(this.tfGroup);
  }

  _onPointerDown(ev) {
    if (!this.renderer || !this.camera) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    this.pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hits = this.raycaster.intersectObjects(this.clickableMeshes, false);
    if (hits.length > 0) {
      const key = hits[0].object.userData.stationKey;
      if (key) {
        this.selectStation(key, true);
      }
    }
  }

  selectStation(stationKey, notify = true) {
    if (!STATION_WORLD_X[stationKey]) return;
    this.selectedStation = stationKey;
    if (this.selectionRing) {
      this.selectionRing.position.x = STATION_WORLD_X[stationKey];
    }
    if (notify) {
      this.onSelectStation(stationKey);
    }
  }

  setCameraPreset(presetName) {
    const preset = CAMERA_PRESETS[presetName];
    if (!preset || !this.camera || !this.controls) return;
    this.cameraLerp = {
      startPos: this.camera.position.clone(),
      endPos: new THREE.Vector3(...preset.pos),
      startTarget: this.controls.target.clone(),
      endTarget: new THREE.Vector3(...preset.target),
      progress: 0,
    };
  }

  setShowTfFrames(enabled) {
    this.showTfFrames = Boolean(enabled);
    if (this.tfGroup) this.tfGroup.visible = this.showTfFrames;
  }

  setShowLabels(enabled) {
    this.showLabels = Boolean(enabled);
    for (const spr of this.labelSprites || []) {
      spr.visible = this.showLabels;
    }
  }

  setActive(active) {
    this.active = Boolean(active);
    if (this.active) {
      this.init();
      this.resize();
      if (!this.rafId && !this.webGLUnavailable) {
        this.lastFrameTime = performance.now();
        this._loop();
      }
    } else if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  setMotionAllowed(allowed) {
    this.motionAllowed = Boolean(allowed);
  }

  setSnapshot(cellSnapshot, receivedAt) {
    if (!cellSnapshot) return;
    const prevCompleted = this.snapshot ? Number(this.snapshot.completed_parts || 0) : 0;
    const nextCompleted = Number(cellSnapshot.completed_parts || 0);
    if (nextCompleted < prevCompleted) {
      this.sortedCounts = { A: 0, B: 0, C: 0 };
      this.seenPartTypes.clear();
      this.activePartIds.clear();
    }

    const nextIds = new Set();
    for (const p of cellSnapshot.parts || []) {
      nextIds.add(p.part_id);
      this.seenPartTypes.set(p.part_id, p.part_type);
    }
    // Detect parts that just exited belt_out into sorted bins
    for (const oldId of this.activePartIds) {
      if (!nextIds.has(oldId) && nextCompleted > prevCompleted) {
        const pType = this.seenPartTypes.get(oldId) || "A";
        if (this.sortedCounts[pType] !== undefined) {
          this.sortedCounts[pType] += 1;
        }
        this.diverterTargetAngle = pType === "A" ? 0.55 : pType === "C" ? -0.55 : 0.0;
        this.diverterHoldUntil = performance.now() + 550;
      }
    }
    this.activePartIds = nextIds;
    this.snapshot = cellSnapshot;
    this.snapshotAt = receivedAt || performance.now();
  }

  getSortedCounts() {
    return { ...this.sortedCounts };
  }

  resize() {
    if (!this.renderer || !this.camera || !this.container) return;
    const w = Math.max(320, this.container.clientWidth);
    const h = Math.max(260, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  _updateParts(nowMs) {
    const snap = this.snapshot;
    if (!snap || !Array.isArray(snap.parts)) return;

    const dtSinceSnap = this.motionAllowed
      ? Math.min(0.25, Math.max(0, (nowMs - this.snapshotAt) / 1000))
      : 0;
    const speedMps = Number(snap.active_speed_mm_s || 0) / 1000;
    const timeScale = Number(snap.time_scale || 1);

    const queueOffsets = { q1: 0, q2: 0, q3: 0 };
    const alive = new Set();

    for (const p of snap.parts) {
      const id = p.part_id;
      alive.add(id);
      let entry = this.partMeshes.get(id);
      if (!entry || entry.type !== p.part_type) {
        if (entry) this.partsGroup.remove(entry.mesh);
        const mesh = createWorkpieceMesh(p.part_type, this.mats);
        this.partsGroup.add(mesh);
        entry = { mesh, type: p.part_type };
        this.partMeshes.set(id, entry);
      }

      let xMeters = Number(p.x_m || 0);
      let zOffset = 0;
      let yOffset = PART_BASE_Y;

      if (STAGE_BOUNDS[p.stage]) {
        const [minX, maxX] = STAGE_BOUNDS[p.stage];
        xMeters = Math.min(maxX, Math.max(minX, xMeters + speedMps * timeScale * dtSinceSnap));
      } else if (p.stage === "q1" || p.stage === "q2" || p.stage === "q3") {
        // Neat staging buffer just upstream of station without overlapping station center
        const idx = queueOffsets[p.stage]++;
        const col = idx % 2;
        const row = Math.min(5, Math.floor(idx / 2));
        xMeters -= 0.42 + row * 0.24;
        zOffset = (col === 0 ? -0.16 : 0.16);
      } else if (p.stage === "s1") {
        xMeters = 0.0;
      } else if (p.stage === "s2") {
        xMeters = 2.0;
      } else if (p.stage === "s3") {
        xMeters = 4.0;
      }

      entry.mesh.position.set(worldXFromMeters(xMeters), yOffset, zOffset);
      entry.mesh.visible = p.stage !== "done";
    }

    for (const [id, entry] of this.partMeshes.entries()) {
      if (!alive.has(id)) {
        this.partsGroup.remove(entry.mesh);
        this.partMeshes.delete(id);
      }
    }

    // Photo-eye optical sensor triggers
    for (const pe of this.photoEyes) {
      let triggered = false;
      for (const entry of this.partMeshes.values()) {
        if (Math.abs(entry.mesh.position.x - pe.worldX) < 0.24) {
          triggered = true;
          break;
        }
      }
      pe.mat.emissiveIntensity = triggered ? 1.8 : 0.2;
    }
  }

  _updateMachines(dtSec, nowMs) {
    const snap = this.snapshot || {};
    const stations = snap.stations || {};
    const running = this.motionAllowed;
    const speedMps = Number(snap.active_speed_mm_s || 0) / 1000;
    const timeScale = Number(snap.time_scale || 1);
    const faultS2 = Boolean(snap.fault_s2);
    const eStop = Boolean(snap.e_stop);
    const changeover = Boolean(snap.s2_in_changeover);
    const pulse = 0.5 + 0.5 * Math.sin(nowMs * 0.012);

    // Conveyor rollers
    if (running) {
      this.rollerAngle += speedMps * Math.min(4, Math.max(1, timeScale * 0.35)) * dtSec * 8.0;
      for (const r of this.rollers) {
        r.rotation.z = -this.rollerAngle;
      }
    }

    // S1 Prep Gantry & Clamps
    const s1Busy = Boolean(stations.s1 && stations.s1.part_id != null);
    const s1Prog = Number(stations.s1?.progress || 0);
    const s1 = this.stationRefs.s1;
    if (s1) {
      const targetClampZ = s1Busy ? 0.17 : 0.34;
      s1.clampL.position.z += (-targetClampZ - s1.clampL.position.z) * 0.18;
      s1.clampR.position.z += (targetClampZ - s1.clampR.position.z) * 0.18;
      const targetHeadY = s1Busy && running ? BELT_Y + 0.44 : BELT_Y + 0.92;
      s1.head.position.y += (targetHeadY - s1.head.position.y) * 0.16;
      s1.head.position.x = s1Busy && running ? Math.sin(s1Prog * Math.PI * 4) * 0.14 : 0;
      s1.andon.lampMat.emissive.setHex(eStop ? 0xef4444 : s1Busy && running ? 0x10b981 : 0x334155);
      s1.andon.lampMat.emissiveIntensity = eStop ? 1.2 * pulse + 0.3 : s1Busy && running ? 1.1 : 0.15;
    }

    // S2 CNC Bottleneck, Changeover Turret & Fault Strobe
    const s2Busy = Boolean(stations.s2 && stations.s2.part_id != null);
    const s2 = this.stationRefs.s2;
    if (s2) {
      const machining = running && s2Busy && !changeover && !faultS2 && !eStop;
      const targetY = machining ? BELT_Y + 0.64 : BELT_Y + 1.12;
      s2.spindle.position.y += (targetY - s2.spindle.position.y) * 0.15;
      if (machining) {
        this.spindleAngle += dtSec * 22;
        s2.spindle.rotation.y = this.spindleAngle;
        this.mats.spark.opacity = 0.55 + 0.4 * Math.random();
        s2.spark.rotation.y += dtSec * 14;
      } else {
        this.mats.spark.opacity = 0.0;
      }

      if (changeover && running) {
        this.turretAngle += dtSec * 4.2;
        s2.turret.rotation.z = this.turretAngle;
        s2.turretMat.emissiveIntensity = 0.9 + 0.6 * pulse;
      } else {
        s2.turretMat.emissiveIntensity = 0.0;
      }

      if (faultS2 || eStop) {
        this.mats.faultRing.opacity = 0.35 + 0.5 * pulse;
        s2.andon.lampMat.emissive.setHex(0xef4444);
        s2.andon.lampMat.emissiveIntensity = 0.6 + 1.1 * pulse;
      } else if (changeover) {
        this.mats.faultRing.opacity = 0.0;
        s2.andon.lampMat.emissive.setHex(0xf59e0b);
        s2.andon.lampMat.emissiveIntensity = 0.9 + 0.5 * pulse;
      } else {
        this.mats.faultRing.opacity = 0.0;
        s2.andon.lampMat.emissive.setHex(s2Busy && running ? 0x10b981 : 0x334155);
        s2.andon.lampMat.emissiveIntensity = s2Busy && running ? 1.1 : 0.15;
      }
    }

    // S3 Vision Laser & Articulated Inspection Arm
    const s3Busy = Boolean(stations.s3 && stations.s3.part_id != null);
    const s3Prog = Number(stations.s3?.progress || 0);
    const s3 = this.stationRefs.s3;
    if (s3) {
      s3.laserPlane.visible = s3Busy && running;
      s3.laserPlane.position.x = (s3Prog - 0.5) * 0.42;
      const targetShoulderY = s3Busy && running ? (s3Prog - 0.5) * 0.45 : 0.0;
      s3.shoulder.rotation.y += (targetShoulderY - s3.shoulder.rotation.y) * 0.14;
      const targetElbowX = s3Busy && running ? 0.18 : -0.15;
      s3.elbow.rotation.x += (targetElbowX - s3.elbow.rotation.x) * 0.12;
      s3.andon.lampMat.emissive.setHex(eStop ? 0xef4444 : s3Busy && running ? 0x22d3ee : 0x334155);
      s3.andon.lampMat.emissiveIntensity = eStop ? 1.2 * pulse + 0.3 : s3Busy && running ? 1.1 : 0.15;
    }

    // Diverter arm & Output bin fill levels
    if (nowMs > this.diverterHoldUntil) {
      this.diverterTargetAngle = 0.0;
    }
    this.diverterAngle += (this.diverterTargetAngle - this.diverterAngle) * 0.2;
    if (this.diverterPivot) {
      this.diverterPivot.rotation.y = this.diverterAngle;
    }
    for (const key of ["A", "B", "C"]) {
      const bin = this.bins[key];
      if (!bin) continue;
      const ratio = Math.min(1.0, Math.max(0.05, this.sortedCounts[key] / 40));
      bin.fill.scale.y = ratio;
      bin.fill.position.y = 0.06 + (0.56 * ratio) / 2;
    }
  }

  _loop() {
    if (!this.active) return;
    this.rafId = requestAnimationFrame(() => this._loop());
    const now = performance.now();
    const dtSec = Math.min(0.05, (now - this.lastFrameTime) / 1000);
    this.lastFrameTime = now;

    if (this.cameraLerp) {
      this.cameraLerp.progress = Math.min(1, this.cameraLerp.progress + dtSec * 3.2);
      const t = 1 - Math.pow(1 - this.cameraLerp.progress, 3);
      this.camera.position.lerpVectors(this.cameraLerp.startPos, this.cameraLerp.endPos, t);
      this.controls.target.lerpVectors(this.cameraLerp.startTarget, this.cameraLerp.endTarget, t);
      if (this.cameraLerp.progress >= 1) this.cameraLerp = null;
    }

    this._updateParts(now);
    this._updateMachines(dtSec, now);
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }
}
