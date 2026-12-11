# Engine Arena 1.12.11

This Windows release combines the staged clock correction with a new startup option for large workspaces. You can update directly from 1.12.9 or an earlier release.

## Staged time controls

Engine Arena now counts recorded opening moves toward each player's move quota in a staged time control. With 12 recorded moves for each side and 40 moves per period, each engine has 28 moves left before the first refill. If White has played 12 moves and Black has played 11, White has 28 left and Black has 29.

- The correction applies to verified opening histories from PGN and Polyglot books. Preset moves consume no clock time and earn no increment.
- A FEN or EPD position without recorded moves starts with a fresh clock. The fullmove number alone does not establish a move history.
- New tournaments and saved tournaments with no previous start or scheduled games use the corrected rule. Previously started tournaments keep their original convention when resumed, retried or replayed.
- Ordinary Fischer controls such as 3+2 still start with 180 seconds per player and add two seconds after each timed move.
- Tournament reports identify the clock convention. Detailed PGN exports can include the `OpeningClockRule` tag. Rating Center records the convention in the exact conditions for newly scored staged games.

## Faster startup when a routine check is due

If your workspace closed cleanly, has stayed unchanged and its last successful check was at least 24 hours ago, you can choose **Check later** during the routine startup check. This defers it for one launch. Engine Arena offers the check again the next time you open that workspace.

After an unexpected shutdown or a change to the database while closed, Engine Arena requires the integrity check before opening the workspace. The desktop title bar now shows the installed application version.

## Downloads and installation

For Windows 11 x64 on Intel or AMD processors, choose one application download.

- **EngineArenaSetup-1.12.11-win-x64.exe** includes the offline Microsoft WebView2 installer, runtime dependencies and application source.
- **EngineArena-1.12.11-win-x64.zip** is the portable application. It requires Microsoft WebView2 Runtime on the computer. Extract the entire archive into a fresh folder before launching `EngineArena.exe`.
- **EngineArena-1.12.11-source.zip** contains the source tree for this release. The corresponding Git revision is [v1.12.11](https://github.com/saintlouischess-eng/EngineArena/tree/v1.12.11).
- **EngineArena-1.12.11-SHA256SUMS.txt** contains SHA-256 checksums for these three files. On Windows, run `Get-FileHash -Algorithm SHA256` followed by the downloaded file name in PowerShell and compare the result with the matching entry.

Pause play, let active games finish and close Engine Arena before updating. For the installer, select your existing application folder. Both editions use the same default data folder, `%LOCALAPPDATA%\EngineArena\Data`. Existing profiles, games and ratings stay in the workspace. Open a custom workspace with the same `--data` path you used previously.

Engine Arena is unsigned. Both editions include Python and .NET. Supply your own chess engines and opening books.
