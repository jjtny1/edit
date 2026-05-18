# Bug: Hidden SPA views render stacked on top of each other

- **Status:** Fixed (2026-05-18)
- **Severity:** High (whole app looks broken)
- **Area:** Frontend — `web/style.css`, `web/index.html`, `web/app.js`
- **Found by:** Chrome browser verification of the upload → pipeline → result flow

## Summary

The SPA has four views — `view-upload`, `view-progress`, `view-result`,
`view-failed` — and `switchView()` in `web/app.js` shows one at a time by
setting the `hidden` attribute on the inactive ones. In practice the progress,
result, and failed panels stayed visually rendered, stacking on top of each
other, so the page showed e.g. a running progress card, a "Your reel is ready"
card, and a "Something went wrong" card simultaneously.

## Root cause

The progress/result/failed sections carry `class="panel panel--centered"`
(`web/index.html` lines 101, 122, 138). The rule `.panel--centered { display:
flex }` is a class selector and lives in the author stylesheet, so it overrides
the user-agent stylesheet's `[hidden] { display: none }`. `switchView()` set the
`hidden` attribute correctly, but it had no visual effect.

Confirmed via `getComputedStyle`: a section with `hidden=true` still reported
`display: flex` and a non-zero height (~677px). The upload view
(`class="panel"`, no `--centered`, no `display` rule) was never affected.

## Reproduction

1. Load the app, start a job, let it finish.
2. Observe the progress card, result card, and failed card all visible at once.

## Fix

Added to `web/style.css`, near the panel/view rules:

```css
[hidden] {
  display: none !important;
}
```

`!important` is required so the `hidden` attribute always wins over
`.panel--centered { display: flex }`.

## Verification

- Live in Chrome: for every `switchView()` target, exactly one view renders
  (non-zero height); the other three report `display: none` / zero height.
- `node tests/test_frontend.js` — 24/24 assertions pass.
- `pytest` — full suite green, no regressions.
