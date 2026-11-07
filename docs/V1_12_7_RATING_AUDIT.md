# Engine Arena 1.12.7 — Rating Center audit fixes

Local maintenance update for installation and testing. No public release is implied.

- Speed up large rating refreshes by reading opening-pair evidence once and
  reusing a bounded matrix factor for repeated confidence calculations. On a
  frozen 53,196-game marathon ledger, a cold first-page calculation fell from
  10.2 to 5.2 seconds in the measured comparison. This is a workload-specific
  measurement, not a guarantee for every computer or rating list.
- Recover the last available ratings page when the result set shrinks. A stale
  page no longer says there is no rating evidence while other pages still exist.
  The page indicator and anchor picker follow the corrected page.
- Preserve an exact configuration's historical ratings when viewing the best
  version of each family. A different version leading at an earlier stage no
  longer makes that configuration's history disappear. Evidence filters still apply.
- Include game counts and win/draw/loss totals for each time category in the
  all-category CSV export, matching the corresponding single-category export.
  Categories without games show zero counts and no invented rating.
- Apply selected rating precision and confidence-interval formatting to engine
  detail and history views, including asymmetric plus/minus intervals.
- Clear the previous list's exact-condition filter when switching rating lists,
  alongside the existing hardware-filter reset.

These are performance, presentation and export corrections. The rating model, official
results, configuration identities, anchors, retained history, clocks, tournament
scheduling and broadcast settings are unchanged. No database migration is needed.

Validation used synthetic games and disposable databases: 147 rating, roster,
retention, replacement, PGN and report tests; 65 broadcast, clock-receipt,
recovery and OBS-launch tests; and 132 JavaScript tests. Browser workflow checks
covered history, filters, anchors, contributions, exports, custom lists,
exclusions, responsive layouts and all eight languages. Regression cases first
reproduced the missing history, empty page and incomplete CSV problems.
Additional numerical regressions cover sparse-solver equivalence, memory bounds,
residual verification and fallback. The frozen marathon comparison preserved all
input evidence and point ratings exactly; CI differences were below 1e-7 Elo.
Large and sparse lists keep the existing sparse solver. The optimized factor is
limited to 128–512 connected configurations and is discarded if its numerical
residual fails verification. No new numerical runtime dependency is added.

Pause and drain active tournaments, stop streaming, and close Engine Arena
before installing. This update does not need an immediate interruption of a run.
It does not certify statistical publication readiness; continue the separate
rating-list validation and coverage plan before launching the website.
