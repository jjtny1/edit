/*
 * Unit tests for the frontend pure logic in web/app.js (WS-10).
 *
 * No test framework — a plain assert-based script. Exits 0 on success,
 * non-zero on the first failure.
 *
 *   Run from the repo root:   node tests/test_frontend.js
 */
'use strict';

var assert = require('assert');
var path = require('path');
var app = require(path.join(__dirname, '..', 'web', 'app.js'));

var passed = 0;

function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log('  ok  - ' + name);
  } catch (err) {
    console.error('  FAIL - ' + name);
    console.error('         ' + (err && err.message ? err.message : err));
    process.exitCode = 1;
    throw err;
  }
}

/* --------------------------- validateForm ------------------------------- */

test('validateForm accepts a fully valid form', function () {
  var r = app.validateForm({
    videoCount: 3, hasAudio: true, targetDuration: 30, beatCadence: 2
  });
  assert.strictEqual(r.valid, true);
  assert.deepStrictEqual(r.errors, {});
});

test('validateForm rejects zero videos', function () {
  var r = app.validateForm({
    videoCount: 0, hasAudio: true, targetDuration: 30, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.videos, 'expected a videos error');
});

test('validateForm rejects more than 10 videos', function () {
  var r = app.validateForm({
    videoCount: 11, hasAudio: true, targetDuration: 30, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.videos, 'expected a videos error');
});

test('validateForm accepts exactly 10 videos (upper bound)', function () {
  var r = app.validateForm({
    videoCount: 10, hasAudio: true, targetDuration: 30, beatCadence: 2
  });
  assert.strictEqual(r.valid, true);
});

test('validateForm requires an audio file', function () {
  var r = app.validateForm({
    videoCount: 2, hasAudio: false, targetDuration: 30, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.audio, 'expected an audio error');
});

test('validateForm rejects a missing target_duration', function () {
  var r = app.validateForm({
    videoCount: 2, hasAudio: true, targetDuration: '', beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.targetDuration, 'expected a targetDuration error');
});

test('validateForm rejects target_duration below 5', function () {
  var r = app.validateForm({
    videoCount: 2, hasAudio: true, targetDuration: 4, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.targetDuration);
});

test('validateForm rejects target_duration above 120', function () {
  var r = app.validateForm({
    videoCount: 2, hasAudio: true, targetDuration: 121, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.ok(r.errors.targetDuration);
});

test('validateForm accepts the boundary durations 5 and 120', function () {
  assert.strictEqual(app.validateForm({
    videoCount: 1, hasAudio: true, targetDuration: 5, beatCadence: 2
  }).valid, true);
  assert.strictEqual(app.validateForm({
    videoCount: 1, hasAudio: true, targetDuration: 120, beatCadence: 2
  }).valid, true);
});

test('validateForm treats an empty beat_cadence as valid (optional)', function () {
  var r = app.validateForm({
    videoCount: 1, hasAudio: true, targetDuration: 30, beatCadence: ''
  });
  assert.strictEqual(r.valid, true);
});

test('validateForm rejects a non-integer or sub-1 beat_cadence', function () {
  assert.ok(!app.validateForm({
    videoCount: 1, hasAudio: true, targetDuration: 30, beatCadence: 0
  }).valid);
  assert.ok(!app.validateForm({
    videoCount: 1, hasAudio: true, targetDuration: 30, beatCadence: 2.5
  }).valid);
});

test('validateForm reports multiple errors at once', function () {
  var r = app.validateForm({
    videoCount: 0, hasAudio: false, targetDuration: 999, beatCadence: 2
  });
  assert.strictEqual(r.valid, false);
  assert.strictEqual(Object.keys(r.errors).length, 3);
});

/* --------------------------- buildOutputUrl ----------------------------- */

test('buildOutputUrl matches the frozen output route', function () {
  assert.strictEqual(app.buildOutputUrl('abc-123'), '/jobs/abc-123/output');
});

/* -------------------------- shouldStopPolling --------------------------- */

test('shouldStopPolling is false while queued or running', function () {
  assert.strictEqual(app.shouldStopPolling({ status: 'queued' }), false);
  assert.strictEqual(app.shouldStopPolling({ status: 'running' }), false);
});

test('shouldStopPolling is true on a terminal state', function () {
  assert.strictEqual(app.shouldStopPolling({ status: 'done' }), true);
  assert.strictEqual(app.shouldStopPolling({ status: 'failed' }), true);
});

test('shouldStopPolling is false for a missing/garbage payload', function () {
  assert.strictEqual(app.shouldStopPolling(null), false);
  assert.strictEqual(app.shouldStopPolling({}), false);
});

/* --------------------------- clampProgress ------------------------------ */

test('clampProgress clamps into [0,1] and defaults to 0', function () {
  assert.strictEqual(app.clampProgress(-0.5), 0);
  assert.strictEqual(app.clampProgress(2), 1);
  assert.strictEqual(app.clampProgress(0.62), 0.62);
  assert.strictEqual(app.clampProgress(undefined), 0);
  assert.strictEqual(app.clampProgress('not-a-number'), 0);
});

/* --------------------------- mapStatusToView ---------------------------- */

test('mapStatusToView maps a running job to the progress view', function () {
  var vs = app.mapStatusToView({
    id: 'j1', status: 'running', stage: 'score', progress: 0.62,
    warnings: [], error: null, output_url: null
  });
  assert.strictEqual(vs.view, 'progress');
  assert.strictEqual(vs.percent, 62);
  assert.strictEqual(vs.polling, true);
  assert.strictEqual(vs.stageLabel, app.STAGE_LABELS.score);
  assert.strictEqual(vs.outputUrl, null);
});

test('mapStatusToView maps a queued job with a waiting label', function () {
  var vs = app.mapStatusToView({ id: 'j1', status: 'queued', progress: 0 });
  assert.strictEqual(vs.view, 'progress');
  assert.strictEqual(vs.stageLabel, 'Waiting in queue');
  assert.strictEqual(vs.percent, 0);
  assert.strictEqual(vs.polling, true);
});

test('mapStatusToView maps a done job and prefers the server URL', function () {
  var vs = app.mapStatusToView({
    id: 'j9', status: 'done', stage: 'assemble', progress: 1,
    warnings: [], error: null, output_url: '/jobs/j9/output'
  });
  assert.strictEqual(vs.view, 'done');
  assert.strictEqual(vs.percent, 100);
  assert.strictEqual(vs.polling, false);
  assert.strictEqual(vs.outputUrl, '/jobs/j9/output');
});

test('mapStatusToView builds the output URL when the server omits it', function () {
  var vs = app.mapStatusToView({ id: 'j9', status: 'done', progress: 1 });
  assert.strictEqual(vs.outputUrl, '/jobs/j9/output');
});

test('mapStatusToView maps a failed job and surfaces the error', function () {
  var vs = app.mapStatusToView({
    id: 'j2', status: 'failed', stage: 'beats', progress: 0.3,
    warnings: [], error: 'ffmpeg blew up'
  });
  assert.strictEqual(vs.view, 'failed');
  assert.strictEqual(vs.error, 'ffmpeg blew up');
  assert.strictEqual(vs.polling, false);
  assert.strictEqual(vs.outputUrl, null);
});

test('mapStatusToView passes through warnings', function () {
  var notice = 'Not enough distinct footage; clips were reused to fill the target duration.';
  var vs = app.mapStatusToView({
    id: 'j3', status: 'running', stage: 'assemble', progress: 0.5,
    warnings: [notice]
  });
  assert.deepStrictEqual(vs.warnings, [notice]);
});

test('mapStatusToView tolerates a missing warnings field', function () {
  var vs = app.mapStatusToView({ id: 'j4', status: 'running', progress: 0.1 });
  assert.deepStrictEqual(vs.warnings, []);
});

console.log('\n' + passed + ' assertions passed.');
