# Engine Arena 1.12.9

This Windows release fixes replacement scheduling in round robins and includes the Rating Center and evaluation bar improvements from 1.12.7 and 1.12.8.

## Replacement scheduling

- Earlier groups of replacement engines keep their catch-up priority when another roster change is made. Catch-up considers all underplayed active entrants and counts games already running.
- Existing tournaments recover each group's scheduling choice from saved roster history. Balanced groups keep alternating with ordinary games, and groups set to play after the existing schedule retain that order.
- Resource-blocked games no longer hide eligible games farther down a replacement queue.
- Saved results, ratings, paired openings and colors are preserved. Reopen and resume the tournament to use the fix. Existing catch-up groups need no manual roster edits or replays.

## Rating Center

- Faster rating refreshes on large lists. On the frozen 53,196-game test ledger, the measured cold first-page calculation dropped from 10.2 seconds to 5.2 seconds.
- Improved page recovery when filtering shrinks the list, and preserved rating history for exact engine configurations in the best-version-per-family view.
- Engine details and history use the selected Elo precision and confidence interval format. All-category CSV exports include game counts and win/draw/loss totals by time category.

## Evaluation bar

Choose horizontal or vertical score text under **Focused game → Eval bar** or **Display & layout → Evaluation bars**. The saved setting applies to the focused board in 2D or 3D and to enabled live game evaluation bars.

## Downloads and updating

- **EngineArenaSetup-1.12.9-win-x64.exe** is the full offline installer.
- **EngineArena-1.12.9-win-x64.zip** is the smaller extract-and-run package with the same application runtime and graphics. It requires WebView2 already installed. Extract the full archive into a new folder.
- **EngineArena-1.12.9-SHA256SUMS.txt** contains download checksums.

For Windows 11 x64. Pause and drain running tournaments, end your stream if broadcasting, and close Engine Arena before updating. You can install over the existing version. Both packages use the same default data folder, so close the other copy before running either one. The installer is unsigned. Engines, opening books and OBS are supplied separately.

The window title can still display **1.12.8** in this build. The sidebar and installed version identify it as **1.12.9**.

## Validation

The scheduling update passed 198 focused tests. The packaged worker completed a 90-game isolated round robin, verified paired coverage, resumed earlier replacements, and preserved the original game and rating records. Earlier replacement groups also resumed play in the ongoing 400-engine marathon after installing this build.

[User guide](https://github.com/saintlouischess-eng/EngineArena/blob/v1.12.9/docs/USER_GUIDE.md) · [Report an issue](https://github.com/saintlouischess-eng/EngineArena/issues)

Designed by Mark Young. Coding and implementation by OpenAI Codex, under Mark's direction.
