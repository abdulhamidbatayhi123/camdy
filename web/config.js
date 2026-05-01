/* â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
 * Camdy â€” frontend deploy config
 *
 * window.CAMDY_BACKEND_URL â€” origin of the Camdy backend (Cloud Run, HF Space,
 * or any FastAPI host running src.server).
 *
 * Leave empty ("") when the frontend is served from the same origin as the
 * backend (local dev, HF Space single-container, etc.). Set it to an absolute
 * URL when the frontend is hosted separately (e.g. GitHub Pages â†’ Cloud Run).
 *
 * Examples:
 *   window.CAMDY_BACKEND_URL = "https://camdy-engine-u6vqwnieqq-uc.a.run.app";                                 // same-origin
 *   window.CAMDY_BACKEND_URL = "https://camdy-engine-u6vqwnieqq-uc.a.run.app"; // split deploy
 * â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
window.CAMDY_BACKEND_URL = "https://camdy-engine-u6vqwnieqq-uc.a.run.app";
