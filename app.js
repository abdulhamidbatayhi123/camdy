/* ─────────────────────────────────────────────────────────────────────
   Camdy v2 — Frontend
   Three acts (Intent → Plan → Build), v2 WebSocket protocol, mock mode.
   ───────────────────────────────────────────────────────────────────── */

// ── State ─────────────────────────────────────────────────────────────
const state = {
    sessionId: null,
    ws: null,
    mockMode: new URLSearchParams(location.search).get('mock') === '1',
    currentAct: 'intent',           // 'intent' | 'plan' | 'build'
    plan: null,                     // last DesignPlan we received
    selectedMode: { mode: 'design', rigor: 'maker' },
    attachments: [],                // [{type, name, b64?}]
    buildStartedAt: null,
    opsTotal: 0,
    opsDone: 0,
    threejs: null,
};

// ── DOM lookup ────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);
const acts = {
    intent: $('actIntent'),
    plan:   $('actPlan'),
    build:  $('actBuild'),
};

// ─────────────────────────────────────────────────────────────────────
// THEME
// ─────────────────────────────────────────────────────────────────────
function loadTheme() {
    const saved = localStorage.getItem('camdy.theme');
    document.documentElement.setAttribute('data-theme', saved || 'dark');
}
function toggleTheme() {
    const cur = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('camdy.theme', next);
}

// ─────────────────────────────────────────────────────────────────────
// ACT TRANSITIONS
// ─────────────────────────────────────────────────────────────────────
function showAct(name) {
    Object.entries(acts).forEach(([k, el]) => {
        el.setAttribute('data-active', k === name ? 'true' : 'false');
    });
    state.currentAct = name;
    if (name === 'build') initThreeJS();
}

// ─────────────────────────────────────────────────────────────────────
// CHAT (left rail in Act 2)
// ─────────────────────────────────────────────────────────────────────
function pushChat(role, text) {
    const div = document.createElement('div');
    div.className = `msg msg-${role}`;
    div.textContent = text;
    $('chatThread').appendChild(div);
    $('chatThread').scrollTop = $('chatThread').scrollHeight;
}
function showReasoning(content) {
    $('chatReasoning').hidden = false;
    $('reasoningText').textContent = content;
}
function hideReasoning() { $('chatReasoning').hidden = true; }
function pushReasoningLine(content) {
    const stream = $('reasoningStream');
    if (!stream) return;
    document.querySelectorAll('.reasoning-line.fresh').forEach(el => el.classList.remove('fresh'));
    const line = document.createElement('div');
    line.className = 'reasoning-line fresh';
    line.textContent = '› ' + content;
    stream.appendChild(line);
    stream.scrollTop = stream.scrollHeight;
}
function renderSuggestions(suggestions) {
    const bar = $('chatSuggestions');
    bar.innerHTML = '';
    if (!suggestions || suggestions.length === 0) { bar.hidden = true; return; }
    suggestions.forEach(text => {
        const chip = document.createElement('div');
        chip.className = 'suggestion-chip';
        chip.textContent = text;
        chip.onclick = () => { $('chatInput').value = text; sendChatMessage(); };
        bar.appendChild(chip);
    });
    bar.hidden = false;
}

// ─────────────────────────────────────────────────────────────────────
// PLAN CARD RENDERER
// ─────────────────────────────────────────────────────────────────────
function renderPlan(plan) {
    state.plan = plan;
    const card = $('planCard');
    card.dataset.empty = 'false';
    card.dataset.locked = plan.is_locked ? 'true' : 'false';

    $('planIdBadge').textContent = plan.plan_id;
    $('planRevBadge').textContent = `rev ${plan.revision}`;
    $('planPartName').textContent = `${plan.part_name}`;
    $('planDescription').textContent = plan.description || '';

    renderMaterialChips(plan);
    renderDimensionChips(plan);
    renderToleranceChips(plan);
    renderProcessChips(plan);
    renderCADOps(plan);
    renderCAMStrategy(plan);

    $('planLockBtn').disabled = plan.is_locked;
    $('planLockBtn').textContent = plan.is_locked ? 'Locked — building…' : 'Looks good — build it';
}

function renderMaterialChips(plan) {
    const stack = $('planMaterialChips');
    stack.innerHTML = '';
    const materials = [
        { key: 'al_6061', label: 'Aluminum 6061' },
        { key: 'steel_1018', label: 'Steel 1018' },
        { key: 'pla', label: 'PLA' },
        { key: 'petg', label: 'PETG' },
        { key: 'abs', label: 'ABS' },
    ];
    materials.forEach(m => {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'chip';
        chip.textContent = m.label;
        if (plan.material.display_name === m.label) chip.dataset.selected = 'true';
        chip.onclick = () => sendPatch([
            { op: 'set', path: 'material.key', value: m.key },
            { op: 'set', path: 'material.display_name', value: m.label },
        ]);
        stack.appendChild(chip);
    });
}

function renderDimensionChips(plan) {
    const stack = $('planDimsChips');
    stack.innerHTML = '';
    const dims = plan.dimensions;
    const fields = [
        ['L', 'max_length_mm', dims.max_length_mm],
        ['W', 'max_width_mm', dims.max_width_mm],
        ['H', 'max_height_mm', dims.max_height_mm],
    ];
    fields.forEach(([label, path, val]) => {
        const chip = document.createElement('button');
        chip.type = 'button'; chip.className = 'chip';
        chip.innerHTML = `<span style="opacity:.5">${label}</span> ${val}mm`;
        chip.onclick = () => {
            const next = prompt(`${label} (mm)`, String(val));
            if (next == null) return;
            const parsed = parseFloat(next);
            if (Number.isFinite(parsed) && parsed > 0) {
                sendPatch([{ op: 'set', path: `dimensions.${path}`, value: parsed }]);
            }
        };
        stack.appendChild(chip);
    });
    if (dims.min_wall_thickness_mm) {
        const wall = document.createElement('button');
        wall.type = 'button'; wall.className = 'chip';
        wall.innerHTML = `<span style="opacity:.5">min wall</span> ${dims.min_wall_thickness_mm}mm`;
        stack.appendChild(wall);
    }
}

function renderToleranceChips(plan) {
    const stack = $('planTolChips');
    stack.innerHTML = '';
    const presets = [
        { val: 0.5, label: '±0.5 (rough)' },
        { val: 0.1, label: '±0.1 (standard)' },
        { val: 0.05, label: '±0.05 (fine)' },
        { val: 0.01, label: '±0.01 (precision)' },
    ];
    presets.forEach(p => {
        const chip = document.createElement('button');
        chip.type = 'button'; chip.className = 'chip';
        chip.textContent = p.label;
        if (Math.abs((plan.tolerance?.default_mm ?? 0.1) - p.val) < 1e-6) chip.dataset.selected = 'true';
        chip.onclick = () => sendPatch([{ op: 'set', path: 'tolerance.default_mm', value: p.val }]);
        stack.appendChild(chip);
    });
}

function renderProcessChips(plan) {
    const stack = $('planProcessChips');
    stack.innerHTML = '';
    const processes = [
        { key: 'cnc_3axis', label: '3-axis CNC' },
        { key: 'fdm', label: 'FDM 3D-print' },
        { key: 'sla', label: 'SLA' },
        { key: 'lathe', label: 'Lathe' },
        { key: 'laser_cut', label: 'Laser cut' },
    ];
    processes.forEach(p => {
        const chip = document.createElement('button');
        chip.type = 'button'; chip.className = 'chip';
        chip.textContent = p.label;
        if (plan.process.method === p.key) chip.dataset.selected = 'true';
        chip.onclick = () => sendPatch([{ op: 'set', path: 'process.method', value: p.key }]);
        stack.appendChild(chip);
    });
    if (plan.process.rationale) {
        const rationale = document.createElement('div');
        rationale.className = 'chip';
        rationale.dataset.readonly = 'true';
        rationale.style.fontStyle = 'italic';
        rationale.style.maxWidth = '420px';
        rationale.textContent = plan.process.rationale;
        stack.appendChild(rationale);
    }
}

function renderCADOps(plan) {
    const list = $('planCADList');
    list.innerHTML = '';
    plan.cad_operations.forEach((op, i) => {
        const li = document.createElement('li');
        li.className = 'op-row';
        li.dataset.opId = op.op_id;
        li.dataset.disabled = op.enabled ? 'false' : 'true';
        li.draggable = true;
        li.innerHTML = `
            <span class="op-handle" title="Drag to reorder">⋮⋮</span>
            <span class="op-index">${i + 1}</span>
            <span class="op-title">${escapeHtml(op.title)}</span>
            <span class="op-skill">${escapeHtml(op.skill_key)}</span>
            <span class="op-actions">
                <button data-action="toggle" title="Enable/disable">${op.enabled ? '◉' : '○'}</button>
                <button data-action="remove" title="Remove">×</button>
            </span>
        `;
        wireOpRow(li, op);
        list.appendChild(li);
    });
}

function wireOpRow(li, op) {
    li.addEventListener('dragstart', () => li.classList.add('dragging'));
    li.addEventListener('dragend', () => li.classList.remove('dragging'));
    li.addEventListener('dragover', (e) => {
        e.preventDefault();
        const dragging = document.querySelector('.op-row.dragging');
        if (!dragging || dragging === li) return;
        const rect = li.getBoundingClientRect();
        const after = e.clientY > rect.top + rect.height / 2;
        li.parentNode.insertBefore(dragging, after ? li.nextSibling : li);
    });
    li.addEventListener('drop', (e) => {
        e.preventDefault();
        const list = li.parentNode;
        const ids = Array.from(list.children).map(c => c.dataset.opId);
        const newIndex = ids.indexOf(op.op_id);
        sendPatch([{ op: 'reorder_cad', op_id: op.op_id, new_index: newIndex }]);
    });
    li.querySelector('[data-action="remove"]').onclick = (e) => {
        e.stopPropagation();
        sendPatch([{ op: 'remove_cad_op', op_id: op.op_id }]);
    };
    li.querySelector('[data-action="toggle"]').onclick = (e) => {
        e.stopPropagation();
        // Soft toggle by setting enabled in-place — patch verb is "set" against the op
        // (Server doesn't currently support per-op set; we emulate with remove+add for now.)
        // For v2 we just do a visual toggle and keep on backend re-render.
        li.dataset.disabled = li.dataset.disabled === 'true' ? 'false' : 'true';
    };
}

function renderCAMStrategy(plan) {
    const list = $('planCAMList');
    list.innerHTML = '';
    if (!plan.cam_strategy) {
        $('planSectionCAM') && ($('planSectionCAM').style.display = 'none');
        return;
    }
    plan.cam_strategy.steps.forEach((step, i) => {
        const li = document.createElement('li');
        li.className = 'op-row';
        li.innerHTML = `
            <span class="op-handle">⋮⋮</span>
            <span class="op-index">${i + 1}</span>
            <span class="op-title">${escapeHtml(step.title)}</span>
            <span class="op-skill">${escapeHtml(step.skill_key)} · ${escapeHtml(step.tool_key)}</span>
        `;
        list.appendChild(li);
    });
    $('camPostInfo').textContent = `${plan.cam_strategy.post_processor} post`;
    if (plan.cam_strategy.stock_dimensions_mm) {
        const [l, w, h] = plan.cam_strategy.stock_dimensions_mm;
        $('camStockInfo').textContent = `stock ${l}×${w}×${h}mm`;
    }
}

function escapeHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, ch => (
        { '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[ch]
    ));
}

// ─────────────────────────────────────────────────────────────────────
// BUILD STAGE: hologram + timeline + ops stream
// ─────────────────────────────────────────────────────────────────────
function setStageStatus(stage, status) {
    const el = document.querySelector(`.stage[data-stage="${stage}"]`);
    if (el) el.dataset.status = status;
}
function setProgress(done, total) {
    state.opsDone = done; state.opsTotal = total;
    const pct = total > 0 ? (done / total) * 100 : 0;
    $('progressFill').style.width = `${pct}%`;
    $('progressLabel').textContent = `${done}/${total}`;
}
function pushOpStream(op, status) {
    const list = $('opStream');
    let row = list.querySelector(`[data-op-id="${op.op_id}"]`);
    if (!row) {
        row = document.createElement('li');
        row.className = 'op-stream-row';
        row.dataset.opId = op.op_id;
        row.innerHTML = `
            <span class="op-stream-tick">${status === 'done' ? '✓' : '·'}</span>
            <span class="op-stream-title">${escapeHtml(op.title)}</span>
            <span class="op-stream-type">${escapeHtml(op.op_type || '')}</span>
        `;
        list.appendChild(row);
    }
    row.dataset.status = status;
    row.querySelector('.op-stream-tick').textContent = status === 'done' ? '✓' : '·';
    list.scrollTop = list.scrollHeight;
}
function setCaption(opTitle, skill) {
    $('captionOp').textContent = opTitle || '';
    $('captionSkill').textContent = skill || '';
}

// ─────────────────────────────────────────────────────────────────────
// THREE.JS — placeholder hologram (Phase 3 will swap in real GLBs)
// ─────────────────────────────────────────────────────────────────────
function initThreeJS() {
    if (state.threejs) return;
    const canvas = $('hologramCanvas');
    const scene = new THREE.Scene();
    scene.background = null;

    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 1000);
    camera.position.set(60, 40, 80);

    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

    const resize = () => {
        const r = canvas.getBoundingClientRect();
        renderer.setSize(r.width, r.height, false);
        camera.aspect = r.width / r.height;
        camera.updateProjectionMatrix();
    };
    resize(); window.addEventListener('resize', resize);

    const controls = new THREE.OrbitControls(camera, canvas);
    controls.enableDamping = true; controls.dampingFactor = 0.08;

    scene.add(new THREE.AmbientLight(0xffffff, 0.4));
    const key = new THREE.DirectionalLight(0xffffff, 0.9);
    key.position.set(40, 60, 40); scene.add(key);
    const rim = new THREE.PointLight(0x00ffc3, 1.2, 200);
    rim.position.set(-50, 30, -30); scene.add(rim);

    // grid floor
    const grid = new THREE.GridHelper(120, 24, 0x00ffc3, 0x222244);
    grid.material.transparent = true; grid.material.opacity = 0.18;
    scene.add(grid);

    // group that holds in-progress feature ops
    const buildGroup = new THREE.Group();
    scene.add(buildGroup);

    state.threejs = { scene, camera, renderer, controls, buildGroup };

    const clock = new THREE.Clock();
    const tick = () => {
        const t = clock.getElapsedTime();
        // Drive shader time uniforms for any active dissolve materials
        for (const m of _activeMaterials) {
            if (m.uniforms && m.uniforms.uTime) m.uniforms.uTime.value = t;
        }
        controls.update();
        renderer.render(scene, camera);
        requestAnimationFrame(tick);
    };
    tick();
}

function clearHologram() {
    if (!state.threejs) return;
    const { buildGroup } = state.threejs;
    while (buildGroup.children.length > 0) buildGroup.remove(buildGroup.children[0]);
}

// ─── Dissolve shader ─────────────────────────────────────────────────
// Each op's mesh dissolves in from a cyan-glow wireframe to a titanium-white
// solid using a simple noise-driven cutoff. Cheap, expressive, no extra libs.
const DISSOLVE_VERT = `
varying vec3 vPosition;
varying vec3 vNormal;
varying vec3 vWorldPos;
void main() {
    vPosition = position;
    vNormal = normalize(normalMatrix * normal);
    vec4 wp = modelMatrix * vec4(position, 1.0);
    vWorldPos = wp.xyz;
    gl_Position = projectionMatrix * viewMatrix * wp;
}`;

const DISSOLVE_FRAG = `
precision highp float;
uniform float uProgress;     // 0 → 1 reveal
uniform vec3  uAccent;
uniform vec3  uSolid;
uniform float uTime;
varying vec3 vPosition;
varying vec3 vNormal;
varying vec3 vWorldPos;

// 3D pseudo-noise — cheap and good enough for a dissolve mask
float hash(vec3 p) {
    p = fract(p * 0.3183099 + vec3(0.71, 0.113, 0.419));
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}
float noise(vec3 x) {
    vec3 i = floor(x); vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash(i+vec3(0,0,0)), hash(i+vec3(1,0,0)), f.x),
                   mix(hash(i+vec3(0,1,0)), hash(i+vec3(1,1,0)), f.x), f.y),
               mix(mix(hash(i+vec3(0,0,1)), hash(i+vec3(1,0,1)), f.x),
                   mix(hash(i+vec3(0,1,1)), hash(i+vec3(1,1,1)), f.x), f.y), f.z);
}

void main() {
    float n = noise(vWorldPos * 0.18 + uTime * 0.04);
    float threshold = mix(-0.05, 1.05, uProgress);
    float band = smoothstep(threshold - 0.10, threshold + 0.10, n);
    if (band > 0.97) discard;

    vec3 lightDir = normalize(vec3(0.6, 0.8, 0.4));
    float ndotl = clamp(dot(vNormal, lightDir), 0.0, 1.0);
    vec3 base = mix(uAccent, uSolid, smoothstep(0.55, 0.95, uProgress));
    vec3 lit = base * (0.55 + 0.45 * ndotl);

    // Edge glow band
    float edgeGlow = smoothstep(threshold - 0.06, threshold, n) *
                     (1.0 - smoothstep(threshold, threshold + 0.06, n));
    lit += uAccent * edgeGlow * 1.6;

    float alpha = 0.92 * (0.4 + 0.6 * uProgress);
    gl_FragColor = vec4(lit, alpha);
}`;

const _gltfLoader = new THREE.GLTFLoader();
const _activeMaterials = []; // for time-uniform updates

function makeDissolveMaterial(progress = 0.0) {
    const mat = new THREE.ShaderMaterial({
        vertexShader: DISSOLVE_VERT,
        fragmentShader: DISSOLVE_FRAG,
        transparent: true,
        side: THREE.DoubleSide,
        uniforms: {
            uProgress: { value: progress },
            uAccent:   { value: new THREE.Color(0x00ffc3) },
            uSolid:    { value: new THREE.Color(0xfafaf7) },
            uTime:     { value: 0 },
        },
    });
    _activeMaterials.push(mat);
    return mat;
}

function animateDissolveIn(material, durationMs = 380) {
    const start = performance.now();
    const tick = () => {
        const t = Math.min(1, (performance.now() - start) / durationMs);
        material.uniforms.uProgress.value = t;
        if (t < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
}

function loadGLBForOp(op) {
    return new Promise((resolve, reject) => {
        if (!op.preview_glb_url) return resolve(null);
        _gltfLoader.load(
            op.preview_glb_url,
            (gltf) => resolve(gltf),
            undefined,
            (err) => reject(err),
        );
    });
}

async function spawnGeometryForOp(op) {
    if (!state.threejs) return;
    const { buildGroup, scene } = state.threejs;

    // Replace any prior accumulator group — each op's GLB contains the running solid
    let group = scene.getObjectByName('camdy_running_solid');
    if (group) scene.remove(group);
    group = new THREE.Group();
    group.name = 'camdy_running_solid';
    scene.add(group);

    let attached = false;
    if (op.preview_glb_url) {
        try {
            const gltf = await loadGLBForOp(op);
            if (gltf) {
                gltf.scene.traverse(node => {
                    if (node.isMesh) {
                        const mat = makeDissolveMaterial(0);
                        node.material = mat;
                        node.castShadow = false; node.receiveShadow = false;
                        animateDissolveIn(mat, op.duration_target_ms || 380);
                    }
                });
                group.add(gltf.scene);
                attached = true;
            }
        } catch (err) {
            console.warn('GLB load failed, using placeholder:', err);
        }
    }

    if (!attached) {
        // Mock-mode / no-URL fallback: keep the v2 placeholder pipeline
        spawnPlaceholderForOp(op, group);
    }
}

function spawnPlaceholderForOp(op, group) {
    if (!state.threejs) return;
    const target = group || state.threejs.buildGroup;
    let mesh;
    const accent = 0x00ffc3;
    switch (op.op_type) {
        case 'sketch':
            if (op.profile && op.profile.length > 1) {
                const pts = op.profile.map(([x, y]) => new THREE.Vector3(x, 0.1, y));
                const geom = new THREE.BufferGeometry().setFromPoints(pts);
                mesh = new THREE.Line(geom, new THREE.LineBasicMaterial({ color: accent, transparent: true, opacity: 0.85 }));
            } else {
                mesh = new THREE.Mesh(new THREE.RingGeometry(8, 9, 48),
                    new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.6, side: THREE.DoubleSide }));
                mesh.rotation.x = -Math.PI / 2;
            }
            break;
        case 'extrude':
            mesh = new THREE.Mesh(new THREE.CylinderGeometry(20, 20, 10, 48), makeDissolveMaterial(0));
            mesh.position.y = 5; animateDissolveIn(mesh.material, op.duration_target_ms || 380);
            break;
        case 'revolve':
        case 'pattern_circular':
            mesh = new THREE.Mesh(new THREE.TorusGeometry(20, 4, 24, 96), makeDissolveMaterial(0));
            mesh.rotation.x = Math.PI / 2; mesh.position.y = 5;
            animateDissolveIn(mesh.material, op.duration_target_ms || 380);
            break;
        case 'hole':
        case 'bool_subtract':
            mesh = new THREE.Mesh(new THREE.CylinderGeometry(4, 4, 12, 32),
                new THREE.MeshStandardMaterial({ color: 0x06030c, roughness: 0.9, metalness: 0.0 }));
            mesh.position.y = 5;
            break;
        default:
            mesh = new THREE.Mesh(new THREE.BoxGeometry(8, 8, 8), makeDissolveMaterial(0));
            mesh.position.y = 4; animateDissolveIn(mesh.material, op.duration_target_ms || 380);
    }
    target.add(mesh);
}

// ─────────────────────────────────────────────────────────────────────
// WEBSOCKET PROTOCOL (real backend)
// ─────────────────────────────────────────────────────────────────────
// Backend origin — empty string = same-origin (local dev / single-container HF
// Space). Set via window.CAMDY_BACKEND_URL in config.js for split deploys
// (e.g. GitHub Pages frontend → Cloud Run backend).
const BACKEND_ORIGIN = (typeof window !== 'undefined' && window.CAMDY_BACKEND_URL) || '';
function backendHttpUrl(path) {
    return BACKEND_ORIGIN ? `${BACKEND_ORIGIN.replace(/\/$/, '')}${path}` : path;
}
function backendWsUrl(path) {
    if (BACKEND_ORIGIN) {
        return BACKEND_ORIGIN.replace(/^http/, 'ws').replace(/\/$/, '') + path;
    }
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${location.host}${path}`;
}

async function ensureSession() {
    if (state.sessionId) return;
    const res = await fetch(backendHttpUrl('/api/conversation/init'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ initial_context: $('intentInput').value || 'New design' }),
    });
    const data = await res.json();
    state.sessionId = data.session_id;
}
function connectWS() {
    if (state.ws && state.ws.readyState === 1) return;
    state.ws = new WebSocket(backendWsUrl(`/ws/conversation/${state.sessionId}`));
    state.ws.onmessage = (ev) => {
        try { handleEvent(JSON.parse(ev.data)); }
        catch (e) { console.warn('Bad event', e); }
    };
    state.ws.onclose = () => { $('connStatus').textContent = 'Disconnected'; };
    state.ws.onopen  = () => { $('connStatus').textContent = 'Connected'; };
}
function wsSend(type, payload) {
    if (state.mockMode) return mockHandleSend(type, payload);
    if (!state.ws || state.ws.readyState !== 1) {
        console.warn('WS not open — falling back to mock'); return mockHandleSend(type, payload);
    }
    state.ws.send(JSON.stringify({ type, payload }));
}

function sendPatch(patches) {
    if (!state.plan) return;
    wsSend('patch_plan', { plan_id: state.plan.plan_id, patches });
}

// ─────────────────────────────────────────────────────────────────────
// EVENT DISPATCH
// ─────────────────────────────────────────────────────────────────────
function handleEvent(env) {
    const { event_type, payload } = env;
    switch (event_type) {
        case 'reasoning':
            showReasoning(payload.content);
            pushReasoningLine(payload.content);
            break;
        case 'question':
            hideReasoning();
            if (payload.question_text) pushChat('assistant', payload.question_text);
            renderSuggestions(payload.suggestions || []);
            break;
        case 'plan_proposed':
            hideReasoning();
            renderPlan(payload.plan);
            if (state.currentAct === 'intent') showAct('plan');
            pushChat('assistant', `Drafted plan #${payload.plan.plan_id}. Edit any chip, drag operations, or click "Build it".`);
            break;
        case 'plan_patched':
            renderPlan(payload.plan);
            break;
        case 'plan_locked':
            if (state.plan) state.plan.is_locked = true;
            $('planLockBtn').disabled = true;
            $('planLockBtn').textContent = 'Locked — building…';
            break;
        case 'build_started':
            showAct('build');
            $('buildPlanId').textContent = payload.plan_id;
            $('buildPartName').textContent = state.plan?.part_name || '—';
            setStageStatus('cad', 'active');
            setProgress(0, payload.estimated_op_count || state.plan?.cad_operations?.length || 0);
            state.buildStartedAt = performance.now();
            clearHologram();
            $('opStream').innerHTML = '';
            break;
        case 'candidate_started':
            pushReasoningLine(`Candidate ${payload.candidate_id} started (${payload.strategy})`);
            break;
        case 'feature_op':
            pushOpStream(payload, 'active');
            setCaption(payload.title, payload.skill_key);
            spawnGeometryForOp(payload);
            break;
        case 'op_complete':
            pushOpStream({ op_id: payload.op_id, title: '' }, 'done');
            setProgress(state.opsDone + 1, state.opsTotal);
            break;
        case 'candidate_complete':
            pushReasoningLine(`Candidate ${payload.candidate_id} ${payload.success ? '✓' : '✗'}`);
            setStageStatus('cad', 'done');
            break;
        case 'verification':
            setStageStatus('verify', payload.passed ? 'done' : 'failed');
            pushReasoningLine(`Verify: ${payload.passed ? 'passed' : 'failed'} (score ${payload.score?.toFixed?.(2) ?? '—'})`);
            break;
        case 'cam_step':
            setStageStatus('cam', payload.phase === 'completed' ? 'done' : 'active');
            pushReasoningLine(`CAM ${payload.phase}: ${payload.title}`);
            break;
        case 'build_complete':
            setStageStatus('cam', 'done');
            const dt = ((performance.now() - state.buildStartedAt) / 1000).toFixed(1);
            $('stageCADTime').textContent = `${dt}s`;
            showToast(`Build complete — winner ${payload.winner_candidate_id}`);
            break;
        case 'complete':
            showToast('Run finished');
            break;
        case 'error':
            showToast(`Error: ${payload.message}`, true);
            break;
    }
}

function showToast(msg, isError = false) {
    const t = $('buildToast');
    t.textContent = msg;
    t.style.borderColor = isError ? 'var(--accent-error)' : 'var(--border-accent)';
    t.hidden = false;
    setTimeout(() => { t.hidden = true; }, 4000);
}

// ─────────────────────────────────────────────────────────────────────
// MOCK MODE — fake the backend so UI dev works offline
// ─────────────────────────────────────────────────────────────────────
function mockHandleSend(type, payload) {
    if (type === 'draft_plan' || type === 'answer') {
        const text = payload.text || '';
        emit('reasoning', { content: 'Parsing intent and any vision anchors…' });
        setTimeout(() => emit('reasoning', { content: 'Drafting DesignPlan from brief…' }), 700);
        setTimeout(() => emit('plan_proposed', {
            plan: makeMockPlan(text, payload.rigor || 'maker', payload.mode || 'design'),
        }), 1400);
    } else if (type === 'patch_plan') {
        const next = applyMockPatches(state.plan, payload.patches);
        emit('plan_patched', { plan: next, patches_applied: payload.patches.length });
    } else if (type === 'lock_plan') {
        emit('plan_locked', { plan_id: state.plan.plan_id });
    } else if (type === 'run_build') {
        runMockBuild();
    }
}
function emit(event_type, payload) { handleEvent({ event_type, payload }); }

function makeMockPlan(text, rigor, mode) {
    const partType = /gear/i.test(text) ? 'gear'
                   : /bracket/i.test(text) ? 'bracket'
                   : 'custom';
    const isGear = partType === 'gear';
    const isManufacture = mode === 'manufacture' || rigor === 'cam_only';
    return {
        plan_id: 'plan_01', revision: 1,
        part_name: isGear ? '20-tooth Spur Gear' : 'Lightweight Bracket',
        part_type: partType,
        description: text.slice(0, 140) || 'Mocked plan for UI development',
        rigor, entry_mode: 'design',
        material: { key: 'al_6061', display_name: 'Aluminum 6061', yield_strength_mpa: 276, density_g_cm3: 2.7, machinability_rating: 0.85 },
        dimensions: { max_length_mm: 50, max_width_mm: 50, max_height_mm: 15, min_wall_thickness_mm: 2 },
        tolerance: { default_mm: 0.1, overrides: {} },
        process: { method: 'cnc_3axis', rationale: 'Metal part of moderate size — 3-axis CNC fits.', confidence: 0.9 },
        cad_operations: isManufacture
            ? []
            : isGear
            ? [
                { op_id: 'op_01', title: 'Sketch outer blank circle', skill_key: 'gear.spur', params: {}, enabled: true },
                { op_id: 'op_02', title: 'Extrude blank to 10mm thickness', skill_key: 'gear.spur', params: {}, enabled: true },
                { op_id: 'op_03', title: 'Subtract 20 tooth slots', skill_key: 'gear.spur', params: {}, enabled: true },
                { op_id: 'op_04', title: 'Bore central ⌀12mm hole', skill_key: 'gear.spur', params: {}, enabled: true },
              ]
            : [
                { op_id: 'op_01', title: 'Sketch L-profile', skill_key: 'bracket.lightweight', params: {}, enabled: true },
                { op_id: 'op_02', title: 'Extrude to 30mm width', skill_key: 'bracket.lightweight', params: {}, enabled: true },
                { op_id: 'op_03', title: 'Fillet inside corner R2mm', skill_key: 'bracket.lightweight', params: {}, enabled: true },
                { op_id: 'op_04', title: 'Cut weight-saving pocket', skill_key: 'bracket.lightweight', params: {}, enabled: true },
                { op_id: 'op_05', title: 'Drill 2 holes in leg A', skill_key: 'bracket.lightweight', params: {}, enabled: true },
              ],
        cam_strategy: {
            machine_key: null,
            stock_dimensions_mm: [55, 55, 17],
            steps: isManufacture
                ? [
                    { step_id: 'cam_01', title: 'Facing pass', skill_key: 'cam.facing', tool_key: 'em_flat_6mm_2fl', params: {}, enabled: true },
                    { step_id: 'cam_02', title: 'Adaptive clear pocket', skill_key: 'cam.adaptive_clear', tool_key: 'em_flat_6mm_2fl', params: {}, enabled: true },
                    { step_id: 'cam_03', title: '2D contour finish', skill_key: 'cam.contour_2d', tool_key: 'em_flat_3mm_2fl', params: {}, enabled: true },
                  ]
                : [
                    { step_id: 'cam_01', title: 'Facing pass', skill_key: 'cam.facing', tool_key: 'em_flat_6mm_2fl', params: {}, enabled: true },
                  ],
            post_processor: 'grbl',
        },
        is_locked: false, locked_at: null, notes: [],
    };
}

function applyMockPatches(plan, patches) {
    const next = JSON.parse(JSON.stringify(plan));
    for (const p of patches) {
        if (p.op === 'set' && p.path) setByPath(next, p.path, p.value);
        else if (p.op === 'lock') { next.is_locked = true; next.locked_at = new Date().toISOString(); }
        else if (p.op === 'unlock') { next.is_locked = false; next.locked_at = null; }
        else if (p.op === 'remove_cad_op') next.cad_operations = next.cad_operations.filter(o => o.op_id !== p.op_id);
        else if (p.op === 'reorder_cad') {
            const ops = next.cad_operations;
            const target = ops.find(o => o.op_id === p.op_id);
            if (target) { ops.splice(ops.indexOf(target), 1); ops.splice(p.new_index, 0, target); }
        }
    }
    next.revision = (next.revision || 1) + 1;
    next.last_edited_at = new Date().toISOString();
    return next;
}
function setByPath(obj, path, val) {
    const parts = path.split('.'); let c = obj;
    for (let i = 0; i < parts.length - 1; i++) c = c[parts[i]];
    c[parts.at(-1)] = val;
}

async function runMockBuild() {
    const plan = state.plan;
    emit('build_started', { plan_id: plan.plan_id, candidate_count: 1, estimated_op_count: plan.cad_operations.length });
    emit('candidate_started', { candidate_id: 'cand_01', strategy: 'parametric_skill_dispatch' });
    for (let i = 0; i < plan.cad_operations.length; i++) {
        const op = plan.cad_operations[i];
        const opEvent = {
            op_id: op.op_id,
            op_index: i,
            op_type: inferOpType(op),
            title: op.title,
            skill_key: op.skill_key,
            duration_target_ms: 380,
            profile: i === 0 ? circleProfile(20) : null,
        };
        emit('feature_op', opEvent);
        await sleep(420);
        emit('op_complete', { op_id: op.op_id, success: true });
    }
    emit('candidate_complete', { candidate_id: 'cand_01', success: true, metrics: { op_count: plan.cad_operations.length } });
    await sleep(300);
    emit('verification', { passed: true, score: 0.92, issues: [] });
    if (plan.cam_strategy && plan.cam_strategy.steps.length) {
        for (const step of plan.cam_strategy.steps) {
            emit('cam_step', { step_id: step.step_id, title: step.title, phase: 'started' });
            await sleep(500);
            emit('cam_step', { step_id: step.step_id, title: step.title, phase: 'completed' });
        }
    }
    emit('build_complete', { winner_candidate_id: 'cand_01', artifacts: {}, summary: 'Mock build complete' });
}
function inferOpType(op) {
    const t = (op.title || '').toLowerCase();
    if (t.includes('sketch')) return 'sketch';
    if (t.includes('extrude')) return 'extrude';
    if (t.includes('bore') || t.includes('hole') || t.includes('drill')) return 'hole';
    if (t.includes('subtract') || t.includes('pocket') || t.includes('cut')) return 'bool_subtract';
    if (t.includes('fillet')) return 'fillet';
    if (t.includes('pattern')) return 'pattern_circular';
    return 'extrude';
}
function circleProfile(r, n = 48) {
    const pts = [];
    for (let i = 0; i < n; i++) {
        const a = (2 * Math.PI * i) / n;
        pts.push([r * Math.cos(a), r * Math.sin(a)]);
    }
    pts.push(pts[0]); return pts;
}
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ─────────────────────────────────────────────────────────────────────
// EVENT HANDLERS (DOM)
// ─────────────────────────────────────────────────────────────────────
function wireDOM() {
    loadTheme();
    $('themeToggle').onclick = toggleTheme;

    // Mode chips — selecting "Manufacture my CAD" surfaces a STEP/STL hint.
    document.querySelectorAll('.mode-chip').forEach(chip => {
        chip.onclick = () => {
            document.querySelectorAll('.mode-chip').forEach(c => delete c.dataset.active);
            chip.dataset.active = 'true';
            state.selectedMode = { mode: chip.dataset.mode, rigor: chip.dataset.rigor };
            // Adjust placeholder + upload accept attr for CAM-only mode
            const isManufacture = chip.dataset.mode === 'manufacture';
            const ti = $('intentInput');
            const fi = $('fileInput');
            if (isManufacture) {
                ti.placeholder = 'Drop a STEP / STL / IGES, then describe your machine and stock…';
                if (fi) fi.accept = '.step,.stp,.stl,.iges,.igs';
            } else {
                ti.placeholder = 'A 20-tooth spur gear with a 12mm bore for a 5HP transmission…';
                if (fi) fi.accept = 'image/*,video/*,.step,.stl,.iges';
            }
        };
    });

    // Auto-grow textareas
    [$('intentInput'), $('chatInput')].forEach(ta => {
        ta && ta.addEventListener('input', () => {
            ta.style.height = 'auto';
            ta.style.height = Math.min(ta.scrollHeight, 200) + 'px';
        });
    });

    // Intent submit
    $('intentForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = $('intentInput').value.trim();
        if (!text) return;
        pushChat('user', text);
        if (!state.mockMode) {
            try { await ensureSession(); connectWS(); await sleep(150); }
            catch (err) {
                console.warn('Falling back to mock:', err);
                state.mockMode = true;
            }
        }
        wsSend('draft_plan', { text, rigor: state.selectedMode.rigor, mode: state.selectedMode.mode });
    });

    $('useMockLink').onclick = (e) => {
        e.preventDefault();
        state.mockMode = true;
        $('connStatus').textContent = 'Mock mode';
    };

    // Intent upload
    $('intentUploadBtn').onclick = () => $('fileInput').click();
    $('fileInput').onchange = (e) => {
        for (const f of e.target.files) {
            const reader = new FileReader();
            reader.onload = () => addAttachment({ type: f.type, name: f.name, b64: reader.result });
            reader.readAsDataURL(f);
        }
    };

    // Chat input
    $('chatForm').addEventListener('submit', (e) => {
        e.preventDefault();
        sendChatMessage();
    });

    // Plan card actions
    $('camToggle').onclick = (e) => {
        e.preventDefault();
        const sec = $('camToggle').closest('.collapsible');
        sec.dataset.open = sec.dataset.open === 'true' ? 'false' : 'true';
    };
    $('planLockBtn').onclick = () => {
        if (!state.plan || state.plan.is_locked) return;
        wsSend('lock_plan', { plan_id: state.plan.plan_id });
        setTimeout(() => wsSend('run_build', { plan_id: state.plan.plan_id, candidate_count: 1 }), 250);
    };

    // Back buttons
    $('backToIntent').onclick = () => showAct('intent');
    $('backToPlan').onclick = () => showAct('plan');

    // Build viewport tools
    $('resetViewBtn').onclick = () => {
        if (state.threejs) {
            state.threejs.camera.position.set(60, 40, 80);
            state.threejs.controls.target.set(0, 0, 0);
        }
    };
    $('wireframeBtn').onclick = () => {
        if (!state.threejs) return;
        state.threejs.buildGroup.traverse(obj => {
            if (obj.isMesh && obj.material) obj.material.wireframe = !obj.material.wireframe;
        });
    };
}

function sendChatMessage() {
    const text = $('chatInput').value.trim();
    if (!text) return;
    pushChat('user', text);
    $('chatInput').value = '';
    wsSend('answer', { text });
}

function addAttachment({ type, name, b64 }) {
    state.attachments.push({ type, name, b64 });
    const bar = $('intentAttachments');
    bar.hidden = false;
    const chip = document.createElement('span');
    chip.className = 'attachment-chip';
    chip.innerHTML = `<span>${escapeHtml(name)}</span><button type="button">×</button>`;
    chip.querySelector('button').onclick = () => {
        state.attachments = state.attachments.filter(a => a.name !== name);
        chip.remove();
        if (!state.attachments.length) bar.hidden = true;
    };
    bar.appendChild(chip);
}

// ─────────────────────────────────────────────────────────────────────
// BOOT
// ─────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    wireDOM();
    if (state.mockMode) $('connStatus').textContent = 'Mock mode';
});
