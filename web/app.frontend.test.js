import { describe, it, expect, beforeEach, vi } from 'vitest';

function buildDom() {
  document.body.innerHTML = `
    <div id="chatMessages"></div>
    <textarea id="promptInput"></textarea>
    <button id="sendBtn"></button>
    <button id="uploadBtn"></button>
    <input id="imageUpload" type="file" />
    <div id="imagePreview" class="hidden"></div>
    <img id="previewImg" />
    <button id="clearImgBtn"></button>
    <button id="generateBtn"></button>

    <div id="progressPanel"></div>
    <div id="progressTimeline"></div>
    <div id="iterBadge"></div>
    <div id="resultsSummary" class="hidden"></div>
    <div id="resultsGrid"></div>
    <div id="viewerPlaceholder"></div>
    <canvas id="threejsCanvas"></canvas>
    <div id="downloadSection" class="hidden"></div>
    <a id="downloadSTEP"></a>
    <a id="downloadSTL"></a>
    <a id="downloadGCode"></a>
    <button id="resetViewBtn"></button>
    <button id="wireframeBtn"></button>
    <div id="viewerContainer" style="width: 400px; height: 300px;"></div>
  `;
}

describe('Frontend CAM strategy smoke + websocket integration', () => {
  beforeEach(async () => {
    vi.resetModules();
    buildDom();

    global.fetch = vi.fn();

    // Import app script after DOM is prepared so top-level element lookups bind correctly.
    await import('./app.js');
  });

  it('renders safety status and operation rows from /api/runs/{run_id}', async () => {
    vi.useFakeTimers();

    const api = window.__CAMCAD_APP_TEST_API__;
    const loadSTLModel = vi.fn();
    const setupDownloads = vi.fn();

    api.__setTestHooks({
      loadSTLModel,
      setupDownloads,
    });

    fetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'completed',
        part_name: 'Demo Bracket',
        total_cad_iterations: 2,
        total_time: 12.4,
        converged: true,
        toolpath_strategy: {
          safety_check_passed: true,
          estimated_machining_time_min: 5.25,
          operations: [
            { operation_type: 'profile', tool_id: 'T1', target_depth_mm: -2.5 },
            { operation_type: 'pocket', tool_id: 'T2', target_depth_mm: -1.0 },
          ],
        },
        output_files: {},
      }),
    });

    api.pollRunStatus('run_abc123');
    await vi.advanceTimersByTimeAsync(2100);

    expect(fetch).toHaveBeenCalledWith('/api/runs/run_abc123');

    const summary = document.getElementById('resultsSummary');
    const grid = document.getElementById('resultsGrid');

    expect(summary.classList.contains('hidden')).toBe(false);
    expect(grid.textContent).toContain('Flow CAM Strategy');
    expect(grid.textContent).toContain('Safety Check:');
    expect(grid.textContent).toContain('Passed');
    expect(grid.textContent).toContain('profile');
    expect(grid.textContent).toContain('pocket');
    expect(grid.textContent).toContain('T1');
    expect(grid.textContent).toContain('T2');

    expect(loadSTLModel).toHaveBeenCalledWith('run_abc123');
    expect(setupDownloads).toHaveBeenCalledWith('run_abc123', {});

    vi.useRealTimers();
  });

  it('handles websocket cam_strategy stage events without breaking timeline flow', () => {
    const api = window.__CAMCAD_APP_TEST_API__;

    const wsInstances = [];
    class FakeWebSocket {
      static OPEN = 1;

      constructor(url) {
        this.url = url;
        this.readyState = FakeWebSocket.OPEN;
        this.send = vi.fn();
        this.close = vi.fn();
        this.onopen = null;
        this.onmessage = null;
        this.onclose = null;
        this.onerror = null;
        wsInstances.push(this);
      }
    }

    global.WebSocket = FakeWebSocket;

    const intervalSpy = vi.spyOn(global, 'setInterval').mockImplementation(() => 1);

    api.addProgressItem('generating', 'Generating CAD candidate...', true);
    api.connectWebSocket('run_ws001');

    expect(wsInstances).toHaveLength(1);
    expect(wsInstances[0].url).toContain('/ws/run_ws001');

    wsInstances[0].onmessage({
      data: JSON.stringify({
        stage: 'cam_strategy',
        message: 'Flow CAM strategy complete',
        iteration: 2,
      }),
    });

    const iterBadge = document.getElementById('iterBadge');
    const timeline = document.getElementById('progressTimeline');

    expect(iterBadge.textContent).toBe('Iteration 2');
    expect(timeline.textContent).toContain('Generating CAD candidate...');
    expect(timeline.textContent).toContain('Flow CAM strategy complete');

    const activeItemsAfterCam = timeline.querySelectorAll('.progress-item.active');
    expect(activeItemsAfterCam).toHaveLength(1);

    wsInstances[0].onmessage({
      data: JSON.stringify({
        stage: 'done',
        message: 'Pipeline finished',
        iteration: 2,
      }),
    });

    const activeItemsAfterDone = timeline.querySelectorAll('.progress-item.active');
    expect(activeItemsAfterDone).toHaveLength(0);
    expect(timeline.textContent).toContain('Pipeline finished');

    intervalSpy.mockRestore();
  });
});
