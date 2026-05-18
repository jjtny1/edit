/*
 * Beat-Synced Video Editor — frontend SPA logic (WS-10).
 *
 * Plain vanilla JS, no build step, no framework. Talks to the frozen REST
 * contract in docs/DESIGN.md: POST /jobs, GET /jobs/{id}, GET /jobs/{id}/output.
 *
 * The top section is PURE functions (no DOM, no network) so they can be unit
 * tested under plain `node` — see tests/test_frontend.js. The bottom section
 * (guarded by `typeof document`) wires those functions to the DOM.
 */
'use strict';

/* ----------------------------------------------------------------------- *
 * Pure logic — testable without a DOM or network.
 * ----------------------------------------------------------------------- */

// Bounds mirror app/config.py; kept in sync with the backend's own validation.
var MIN_VIDEOS = 1;
var MAX_VIDEOS = 10;
var MIN_TARGET_DURATION = 5;
var MAX_TARGET_DURATION = 120;
var MIN_BEAT_CADENCE = 1;
var DEFAULT_TARGET_DURATION = 30;
var DEFAULT_BEAT_CADENCE = 2;
var POLL_INTERVAL_MS = 1500;

// Human-readable labels for the five pipeline stages (DESIGN.md).
var STAGE_LABELS = {
  ingest: 'Ingesting source footage',
  beats: 'Detecting musical beats',
  candidates: 'Slicing clip candidates',
  score: 'Scoring frames for visual interest',
  assemble: 'Assembling the beat-cut reel'
};

/**
 * Validate the upload form fields client-side, mirroring the backend rules.
 *
 * @param {{videoCount:number, hasAudio:boolean, targetDuration:*,
 *          beatCadence:*}} values
 * @returns {{valid:boolean, errors:Object}} per-field error messages keyed by
 *          field name; `valid` is true only when `errors` is empty.
 */
function validateForm(values) {
  var errors = {};
  var v = values || {};

  var count = Number(v.videoCount) || 0;
  if (count < MIN_VIDEOS) {
    errors.videos = 'Add at least one video file.';
  } else if (count > MAX_VIDEOS) {
    errors.videos = 'A maximum of ' + MAX_VIDEOS + ' videos is allowed.';
  }

  if (!v.hasAudio) {
    errors.audio = 'Choose one audio track.';
  }

  var duration = Number(v.targetDuration);
  if (v.targetDuration === '' || v.targetDuration === null ||
      v.targetDuration === undefined || isNaN(duration)) {
    errors.targetDuration = 'Enter a target duration.';
  } else if (duration < MIN_TARGET_DURATION || duration > MAX_TARGET_DURATION) {
    errors.targetDuration = 'Duration must be between ' + MIN_TARGET_DURATION +
      ' and ' + MAX_TARGET_DURATION + ' seconds.';
  }

  // beat_cadence is optional; only an explicitly-supplied bad value fails.
  if (v.beatCadence !== '' && v.beatCadence !== null &&
      v.beatCadence !== undefined) {
    var cadence = Number(v.beatCadence);
    if (isNaN(cadence) || !Number.isInteger(cadence) ||
        cadence < MIN_BEAT_CADENCE) {
      errors.beatCadence = 'Cadence must be a whole number of 1 or more.';
    }
  }

  return { valid: Object.keys(errors).length === 0, errors: errors };
}

/**
 * Build the output URL for a finished job. Mirrors GET /jobs/{id}/output.
 * @param {string} jobId
 * @returns {string}
 */
function buildOutputUrl(jobId) {
  return '/jobs/' + jobId + '/output';
}

/**
 * Decide whether status polling should stop. Polling halts once the job
 * reaches a terminal state (`done` or `failed`).
 * @param {{status:string}} status — a GET /jobs/{id} payload
 * @returns {boolean}
 */
function shouldStopPolling(status) {
  if (!status || !status.status) {
    return false;
  }
  return status.status === 'done' || status.status === 'failed';
}

/**
 * Map a raw GET /jobs/{id} status payload to a flat display state the view
 * layer can render directly.
 *
 * @param {Object} status — a job status payload from the backend
 * @returns {{view:string, statusLabel:string, stageLabel:string,
 *            percent:number, warnings:string[], error:?string,
 *            outputUrl:?string, polling:boolean}}
 */
function mapStatusToView(status) {
  var s = status || {};
  var clamped = clampProgress(s.progress);
  var view = 'progress';
  if (s.status === 'done') {
    view = 'done';
  } else if (s.status === 'failed') {
    view = 'failed';
  }

  var stageLabel = STAGE_LABELS[s.stage] || (s.stage ? s.stage : 'Queued');
  if (s.status === 'queued') {
    stageLabel = 'Waiting in queue';
  }

  var outputUrl = null;
  if (s.status === 'done') {
    // Prefer the server-provided URL; fall back to building it from the id.
    outputUrl = s.output_url || (s.id ? buildOutputUrl(s.id) : null);
  }

  return {
    view: view,
    statusLabel: s.status || 'unknown',
    stageLabel: stageLabel,
    percent: Math.round(clamped * 100),
    warnings: Array.isArray(s.warnings) ? s.warnings : [],
    error: s.error || null,
    outputUrl: outputUrl,
    polling: !shouldStopPolling(s)
  };
}

/**
 * Clamp a raw progress value into the [0, 1] range, treating missing or
 * non-numeric input as 0.
 * @param {*} progress
 * @returns {number}
 */
function clampProgress(progress) {
  var n = Number(progress);
  if (isNaN(n)) {
    return 0;
  }
  if (n < 0) {
    return 0;
  }
  if (n > 1) {
    return 1;
  }
  return n;
}

/* ----------------------------------------------------------------------- *
 * Exports — for Node-based unit tests (no DOM required).
 * ----------------------------------------------------------------------- */
if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    validateForm: validateForm,
    buildOutputUrl: buildOutputUrl,
    shouldStopPolling: shouldStopPolling,
    mapStatusToView: mapStatusToView,
    clampProgress: clampProgress,
    STAGE_LABELS: STAGE_LABELS,
    POLL_INTERVAL_MS: POLL_INTERVAL_MS,
    DEFAULT_TARGET_DURATION: DEFAULT_TARGET_DURATION,
    DEFAULT_BEAT_CADENCE: DEFAULT_BEAT_CADENCE
  };
}

/* ----------------------------------------------------------------------- *
 * DOM wiring — only runs in a browser. Skipped entirely under `node`.
 * ----------------------------------------------------------------------- */
if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', function () {
    initApp();
  });
}

function initApp() {
  var els = {
    uploadView: document.getElementById('view-upload'),
    progressView: document.getElementById('view-progress'),
    resultView: document.getElementById('view-result'),
    form: document.getElementById('upload-form'),
    videoInput: document.getElementById('videos'),
    audioInput: document.getElementById('audio'),
    durationInput: document.getElementById('target_duration'),
    cadenceInput: document.getElementById('beat_cadence'),
    videoDrop: document.getElementById('drop-videos'),
    audioDrop: document.getElementById('drop-audio'),
    videoSummary: document.getElementById('videos-summary'),
    audioSummary: document.getElementById('audio-summary'),
    videoError: document.getElementById('videos-error'),
    audioError: document.getElementById('audio-error'),
    durationError: document.getElementById('target_duration-error'),
    cadenceError: document.getElementById('beat_cadence-error'),
    submitBtn: document.getElementById('submit-btn'),
    formError: document.getElementById('form-error'),
    progressBar: document.getElementById('progress-bar'),
    progressPercent: document.getElementById('progress-percent'),
    stageLabel: document.getElementById('stage-label'),
    statusBadge: document.getElementById('status-badge'),
    warnings: document.getElementById('warnings'),
    player: document.getElementById('result-player'),
    downloadLink: document.getElementById('download-link'),
    resultWarnings: document.getElementById('result-warnings'),
    failView: document.getElementById('view-failed'),
    failMessage: document.getElementById('fail-message'),
    restartButtons: document.querySelectorAll('[data-action="restart"]')
  };

  var pollTimer = null;

  function readFormValues() {
    return {
      videoCount: els.videoInput.files.length,
      hasAudio: els.audioInput.files.length > 0,
      targetDuration: els.durationInput.value,
      beatCadence: els.cadenceInput.value
    };
  }

  function showError(node, message) {
    if (!node) {
      return;
    }
    node.textContent = message || '';
    node.classList.toggle('is-visible', !!message);
  }

  function refreshValidation() {
    var result = validateForm(readFormValues());
    showError(els.videoError, result.errors.videos);
    showError(els.audioError, result.errors.audio);
    showError(els.durationError, result.errors.targetDuration);
    showError(els.cadenceError, result.errors.beatCadence);
    els.submitBtn.disabled = !result.valid;
    return result;
  }

  function describeFiles(files) {
    if (!files || files.length === 0) {
      return '';
    }
    var names = [];
    for (var i = 0; i < files.length; i++) {
      names.push(files[i].name);
    }
    if (files.length === 1) {
      return names[0];
    }
    return files.length + ' files — ' + names.join(', ');
  }

  function syncFileSummaries() {
    var vCount = els.videoInput.files.length;
    els.videoSummary.textContent = vCount
      ? describeFiles(els.videoInput.files)
      : 'No videos selected yet';
    els.videoSummary.classList.toggle('has-files', vCount > 0);

    var aCount = els.audioInput.files.length;
    els.audioSummary.textContent = aCount
      ? describeFiles(els.audioInput.files)
      : 'No audio selected yet';
    els.audioSummary.classList.toggle('has-files', aCount > 0);
  }

  function wireDropZone(zone, input) {
    if (!zone) {
      return;
    }
    zone.addEventListener('click', function () {
      input.click();
    });
    zone.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        input.click();
      }
    });
    ['dragenter', 'dragover'].forEach(function (evt) {
      zone.addEventListener(evt, function (e) {
        e.preventDefault();
        zone.classList.add('is-dragover');
      });
    });
    ['dragleave', 'drop'].forEach(function (evt) {
      zone.addEventListener(evt, function (e) {
        e.preventDefault();
        zone.classList.remove('is-dragover');
      });
    });
    zone.addEventListener('drop', function (e) {
      if (e.dataTransfer && e.dataTransfer.files.length) {
        input.files = e.dataTransfer.files;
        syncFileSummaries();
        refreshValidation();
      }
    });
  }

  function switchView(name) {
    [els.uploadView, els.progressView, els.resultView, els.failView]
      .forEach(function (v) {
        if (v) {
          v.hidden = true;
        }
      });
    var target = {
      upload: els.uploadView,
      progress: els.progressView,
      result: els.resultView,
      failed: els.failView
    }[name];
    if (target) {
      target.hidden = false;
      // Restart the entrance animation.
      target.classList.remove('view-enter');
      void target.offsetWidth;
      target.classList.add('view-enter');
    }
  }

  function renderWarnings(container, warnings) {
    container.innerHTML = '';
    if (!warnings || !warnings.length) {
      container.hidden = true;
      return;
    }
    container.hidden = false;
    warnings.forEach(function (text) {
      var li = document.createElement('li');
      li.textContent = text;
      container.appendChild(li);
    });
  }

  function renderProgress(viewState) {
    els.progressBar.style.width = viewState.percent + '%';
    els.progressBar.setAttribute('aria-valuenow', String(viewState.percent));
    els.progressPercent.textContent = viewState.percent + '%';
    els.stageLabel.textContent = viewState.stageLabel;
    els.statusBadge.textContent = viewState.statusLabel;
    els.statusBadge.className = 'badge badge--' + viewState.statusLabel;
    renderWarnings(els.warnings, viewState.warnings);
  }

  function renderResult(viewState) {
    if (viewState.outputUrl) {
      els.player.src = viewState.outputUrl;
      els.downloadLink.href = viewState.outputUrl;
    }
    renderWarnings(els.resultWarnings, viewState.warnings);
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function pollOnce(jobId) {
    fetch('/jobs/' + jobId)
      .then(function (res) {
        return res.json().then(function (body) {
          return { ok: res.ok, body: body };
        });
      })
      .then(function (payload) {
        if (!payload.ok) {
          throw new Error(payload.body.error || 'Could not reach the job.');
        }
        var viewState = mapStatusToView(payload.body);
        if (viewState.view === 'done') {
          stopPolling();
          renderResult(viewState);
          switchView('result');
        } else if (viewState.view === 'failed') {
          stopPolling();
          els.failMessage.textContent =
            viewState.error || 'The job failed for an unknown reason.';
          switchView('failed');
        } else {
          renderProgress(viewState);
          pollTimer = setTimeout(function () {
            pollOnce(jobId);
          }, POLL_INTERVAL_MS);
        }
      })
      .catch(function (err) {
        stopPolling();
        els.failMessage.textContent = err.message;
        switchView('failed');
      });
  }

  function startPolling(jobId) {
    switchView('progress');
    renderProgress(mapStatusToView({ status: 'queued', progress: 0 }));
    pollOnce(jobId);
  }

  function submitForm(e) {
    e.preventDefault();
    var result = refreshValidation();
    if (!result.valid) {
      return;
    }
    els.submitBtn.disabled = true;
    els.submitBtn.classList.add('is-loading');
    showError(els.formError, '');

    var data = new FormData();
    for (var i = 0; i < els.videoInput.files.length; i++) {
      data.append('videos', els.videoInput.files[i]);
    }
    data.append('audio', els.audioInput.files[0]);
    data.append('target_duration', els.durationInput.value);
    data.append('beat_cadence',
      els.cadenceInput.value || String(DEFAULT_BEAT_CADENCE));

    fetch('/jobs', { method: 'POST', body: data })
      .then(function (res) {
        return res.json().then(function (body) {
          return { status: res.status, body: body };
        });
      })
      .then(function (payload) {
        if (payload.status === 201 && payload.body.id) {
          startPolling(payload.body.id);
        } else {
          showError(els.formError,
            payload.body.error || 'The upload was rejected.');
          els.submitBtn.disabled = false;
          els.submitBtn.classList.remove('is-loading');
        }
      })
      .catch(function () {
        showError(els.formError,
          'Could not reach the server. Is the app running?');
        els.submitBtn.disabled = false;
        els.submitBtn.classList.remove('is-loading');
      });
  }

  function restart() {
    stopPolling();
    els.form.reset();
    els.submitBtn.classList.remove('is-loading');
    syncFileSummaries();
    refreshValidation();
    showError(els.formError, '');
    if (els.player) {
      els.player.removeAttribute('src');
      els.player.load();
    }
    switchView('upload');
  }

  // --- Event wiring -------------------------------------------------------
  els.videoInput.addEventListener('change', function () {
    syncFileSummaries();
    refreshValidation();
  });
  els.audioInput.addEventListener('change', function () {
    syncFileSummaries();
    refreshValidation();
  });
  els.durationInput.addEventListener('input', refreshValidation);
  els.cadenceInput.addEventListener('input', refreshValidation);
  wireDropZone(els.videoDrop, els.videoInput);
  wireDropZone(els.audioDrop, els.audioInput);
  els.form.addEventListener('submit', submitForm);
  els.restartButtons.forEach(function (btn) {
    btn.addEventListener('click', restart);
  });

  // --- Initial state ------------------------------------------------------
  els.durationInput.value = els.durationInput.value ||
    String(DEFAULT_TARGET_DURATION);
  els.cadenceInput.value = els.cadenceInput.value ||
    String(DEFAULT_BEAT_CADENCE);
  syncFileSummaries();
  refreshValidation();
  switchView('upload');
}
