/* ─────────────────────────────────────────────────────────────────────
 * Camdy — frontend deploy config
 *
 * window.CAMDY_BACKEND_URL — origin of the Camdy backend (Cloud Run, HF Space,
 * or any FastAPI host running src.server).
 *
 * Leave empty ("") when the frontend is served from the same origin as the
 * backend (local dev, HF Space single-container, etc.). Set it to an absolute
 * URL when the frontend is hosted separately (e.g. GitHub Pages → Cloud Run).
 *
 * Examples:
 *   window.CAMDY_BACKEND_URL = "";                                 // same-origin
 *   window.CAMDY_BACKEND_URL = "https://camdy-engine-xxx.a.run.app"; // split deploy
 * ─────────────────────────────────────────────────────────────────── */
window.CAMDY_BACKEND_URL = "";
