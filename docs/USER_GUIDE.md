# Engine Arena 2.0.10 user guide

Build a reproducible test, follow it live and go from a rating difference to the games that produced it. Engine Arena keeps the tournament, its attempts and the rating records together in a local workspace.

Designed by Mark Young. Coding and implementation by OpenAI Codex, under Mark Young’s direction.

## Install or upgrade

Engine Arena runs on Windows 11 x64. The Windows desktop and local worker are included. Bring your own trusted UCI engines, neural networks, books and tablebases.

| What you have | What to open |
| --- | --- |
| A full installation or an older version | `EngineArenaSetup-2.0.10-win-x64.exe` installs or updates the program. Keep the current program folder to upgrade. |
| An extract-and-run ZIP | Extract the entire ZIP into a new program folder. Launch `EngineArena.exe`. Microsoft WebView2 must be available. |
| An existing large tournament | Open **Engine Arena Workspace Manager** from Start or **Workspace Manager.cmd** from the portable folder. Convert a copy before regular use. |
| A new independent rating list | Choose **Start in an empty folder** in Workspace Manager. Select an empty local directory. |

Pause and drain any active games, close Engine Arena and let saving finish before updating. Keep a separate backup of the entire closed workspace. Setup detects an installed WebView2 runtime and includes the offline runtime if needed. The optional CPU sensor driver is separate. The program itself is unsigned. Verify the supplied SHA-256 list before use.

> The installed application and portable ZIP normally open the same data folder. Starting a second program copy alone does not isolate its ratings.

## Combined production

Open the Today counter in the header or choose Tournament actions → Combined production. Each open workspace on this Windows account contributes its official tournament results. Reopening a workspace restores its counts. Use the workspace table to compare 24-hour and seven-day shares. Switch the chart between 7 and 30 calendar days, or export Weekly HTML or Weekly CSV.

The calendar week starts on Sunday. Rolling totals use complete minutes. Today and the current week include all results saved so far. The next 24 hours, 7 days, 30 days and 365 days assume uninterrupted play at the current measured pace. The two calendar forecasts include games already played. For details see the 2.0.10 release notes.

## Keep a marathon intact

1. In the old version, pause play and drain active boards. Pause linked events and the queue. Close the workspace. If it was interrupted, complete recovery first.
2. Open **Engine Arena Workspace Manager**. Setup offers it when a startup preference, a database in the default location or its backup folder is present. Otherwise, finish setup without opening the main app and choose Workspace Manager in the Start menu.
3. Check **Original workspace**. Select the folder containing `arena.sqlite3`. Choose an unused destination outside that folder, preferably on a fast local drive with room for the copy and its backups.
4. Select **Create or resume copy**. The manager builds a separate workspace, checks its data and creates a verified recovery copy. **Stop at checkpoint** lets you resume with the same destination. Changes to the source games or roster require a fresh destination.
5. Select **Open copy**. Compare the official game count, completed opening pairs, standings and Rating Center. Inspect sample games, a diagnostic attempt and a roster revision if available.
6. Reconnect any desired external PGN outputs. The copy deliberately starts with those destinations disconnected.
7. When satisfied, select **Worker & recovery → Use at startup** and confirm. Resume play only in the workspace you intend to keep using.

An alternative route is **Worker & recovery → Make compact copy** inside an already open, idle workspace. Both routes preserve the original folder.

Keep the original if you need to return to 1.x. **A compact workspace requires version 2 or later.** Changes made in separate workspaces do not automatically merge. Always move the whole closed workspace, including records and backups.

The default program folder is `%LOCALAPPDATA%\Programs\Engine Arena`. The default workspace is `%LOCALAPPDATA%\EngineArena\Data`. An explicit data folder overrides the selected startup workspace.

```powershell
.\EngineArena.exe --workspaces
.\EngineArena.exe --data "D:\Chess tests\New rating list"
```

## Run your first match

1. In **Engine library**, add executable files or scan a folder. Check the discovered names and UCI options. Save a separate profile for each version or configuration you want to compare.
2. Use **Quick match** to start from two profiles. Use **New tournament** for full controls. You can choose profiles and gauntlet candidates inside the editor.
3. Review the time control, opening policy, color reversal, resource limits, rules for adjudication, retry settings and game recording. Confirm the scheduled game count.
4. Save paused and check the setup. **Edit setup** is available until the first start. Starting freezes the tournament’s recorded engine and playing conditions.
5. Select **Start / resume**. If you change the concurrent-game limit, the worker applies it as boards become available. A lower limit lets existing games finish.

Name a test so the clock, field and book can be identified later. Keep different engine binaries and networks in separate folders. Replacing an engine file in place can prevent the worker from matching a recorded identity.

![The tournament workspace showing standings, clocks, the focused board and 28 active games. The example uses scripted test engines.](arena-workspace.png)

## Navigate the desktop

The tournament header shows the active setup and state. The summary shows official games, active boards, opening pairs, White wins, draws and Black wins. The result bar shows each count and its percentage of official games in this tournament. Each draw counts once. Percentages update as results are recorded and are rounded independently to one decimal place. A dash means there are no official games yet. The board count is a display choice. The concurrent-game setting controls how many games can actually run.

| Control | Action |
| --- | --- |
| **Ctrl+K** | Find a screen or jump to a game by number. |
| **Ctrl+G** | Open Game Finder for the selected tournament. |
| **Standings** | Sort columns, inspect the uncertainty method and open a head-to-head record. |
| **Games** | Browse attempts and inspect saved clocks. |
| **Live boards** | Follow several games at once. Select a board to focus it. |
| **Engine search** | Examine the current search, best-move changes, PV and reported measurements. |
| **Game moves** | Follow the live score sheet or step back without pausing play. |
| **Custom layout** | Arrange, float, hide, expand and resize panels. Add graphs and reload saved layouts. |
| **Saved** | Game records are committed to the workspace. Recovery copies update separately. |
| **Protected** | The current game data has a verified recovery generation. |

### Open a favorite layout every time

1. Arrange the tournament view. Use any tab, including **Custom layout**, and adjust the panels, clocks, live boards and search statistics.
2. Open **Display & layout** and select **Saved layouts**. Enter a name, check **Use at startup** and choose whether to **Open maximized**.
3. Click **Save layout**. You can switch tabs or move panels during play. Next time you open this workspace, the saved arrangement returns.

Choose a different **Startup layout** to switch presets, or choose **Last used layout** to stop restoring a fixed view. These choices save immediately. **Load** applies a layout once. Reusing a name asks before replacing it. Deleting the startup layout returns to the last used view.

Each workspace has its own layouts. Opening a layout does not start a tournament or change engine settings, ratings or clocks. The desk adjusts to the available screen space. The live board grid appears during play.

Use the sidebar toggle to give the board and tables more room. Appearance controls change theme, text size, boards, pieces, camera and panel preferences. Minimizing the desktop lowers the web interface’s memory target. Games and clocks continue in the worker.

## Configure engines and clocks

Use explicit positive thread counts. A profile clone keeps its own UCI options, resource allocation and time-control overrides. Bulk settings apply only supported choices. Review the preview, especially for profiles without a Threads or Hash option. An override on one profile can produce a time handicap.

Open **Time controls & presets** to create a reusable clock or save a starting position. **Use in setup** applies the selected preset or position to the tournament editor. Check any restored draft and the final resource preview before saving.

| Clock | Interpretation |
| --- | --- |
| `1s + 0s` | One second for the game per side, with no increment. |
| `3m + 2s` | Three minutes per side, with two seconds credited after each completed move. |
| `40 / 8:11 · repeat` | Forty moves in eight minutes and eleven seconds. The last stage repeats. |
| Staged or repeating | Each stage has its own moves, time and increment. Newer setups count verified opening moves toward the first stage. |
| Delay or Bronstein | The referee applies the selected delay. UCI has no separate delay command. |
| Nodes or depth | The engine receives a search limit. These modes do not have a chess clock. The hang watchdog still applies. |

A verified opening with twelve moves for each side leaves twenty-eight moves to the refill in a forty-move stage. An opening supplied only as a FEN has no verified move sequence. Started tournaments retain their original convention. See [staged clock details](RELEASE_1_12_11.md).

The engine receives integer milliseconds. The referee uses its own high-resolution elapsed time. Tolerance bounds cumulative overrun. It does not replenish at every move. A new increment or stage can replenish the actual clock. Move overhead is separate. The time spent saving the previous move is outside the next search.

For a terminal timeout, inspect **Clock audit** in replay. A late reply has a receipt timestamp. A deadline with no reply records how long the worker waited. Handling after receipt is shown separately where available. Older attempts may have only the rounded termination text.

## Opening history

Engine Arena checks the two engine builds, their exact time controls and the position where engine play begins. A transposition counts as the same opening. Move counters are ignored. Side to move, castling rights and legal en passant rights matter. A pairing can play both colors. A different opponent or time control can reuse the position.

The desktop reserves the opening for both colors before either game starts. In Strict mode, Engine Arena checks the remaining book in order if a position has been used. This can override the shared round or suite for a particular matchup. A fixed opening is never silently replaced. When there are no suitable positions left, the affected tournament drains and pauses. A retry keeps its recorded opening and cannot contribute a second official result.

Choose **Opening repeat protection** in New tournament. Strict is the default. Warn pauses on a repeat before trying an alternative. Disabled plays repeated positions as scheduled, even if earlier records lack opening evidence. All modes track history. Changes affect only the selected tournament. Repeat assignments are scored normally, so use Strict for rating lists.

Open **Tournament actions → Diagnose tournament** after play pauses. Check the two builds, clock and position. If you upgraded with an existing pause message, try resuming once to identify the exact pairing. To approve a single exception choose **Allow this pair once** or **Allow this game once**. This permission follows that assignment through its return color and retries. It does not change the default for the next pairing. You can also change the mode for future games. Confirm the decision and choose whether to resume now or stay paused. For queued tournaments or event stages, resume through the queue or event controls.

To keep repeat protection on, choose **Supply additional openings** for an unstarted repeated pairing. Pick a PGN, EPD, FEN or Polyglot file. Set the maximum opening length in plies for PGN or Polyglot. The additional positions become fallbacks for this tournament, including repeated fixed starts. This selects Strict and leaves the original schedule and completed games in place. A started pair cannot be reassigned. Open the tournament report to see mode changes, one-time approvals and exception totals.

Engine Arena uses saved executable and network fingerprints, launcher arguments and engine personalities. It falls back to the recorded engine path or profile if fingerprints are unavailable. Renaming a verified build or changing its thread count does not clear history. Each workspace has a separate history. Keep future tests in the same workspace to preserve coverage.

In **New tournament**, expand **Opening history** by the opening preset to check the workspace totals. To restore missing positions, choose **Restore missing positions** and open verified local JSON keyed by the saved game ID. Each record needs the original tournament ID (`tid`), attempt ID (`aid`), zero-based opening pair number (`pair`), `result`, ordered UCI `moves`, and final `fen`. Include `start_fen` for a nonstandard start. The worker checks each retained record and replays the moves before accepting a position. This command never adds game results.

Upgrading indexes saved engine tournaments once. Existing games and ratings are preserved. When old tournaments were removed and only ratings survive, Strict pauses at an affected matchup and clock. An explicit exception allows an unchecked assignment without filling the missing records. Unrelated workspaces, independent PGNs and human games are outside this history.

## Plan large or fast tournaments

### Games per hour and completion time

Select **Pace** beside the estimated time remaining to see games per hour for the last 10 minutes, 1 hour, 3 hours and 24 hours of active play. Each row shows its actual coverage and official games. A short row means the full window is not available yet. The forecast uses up to three hours at the current tournament concurrency and CPU budget. A limit change starts a fresh forecast while retaining the historical rows. A schedule change updates the remaining workload. The daily projection and local finish time assume continuous play. A knockout can grow and an SPRT can end early.

The worker samples about every ten seconds independently of the visible screen. It excludes paused and offline periods, skips observation gaps over a minute and keeps recent measurements in the workspace. On first upgrade, collection starts with active play. After at least two new results over ten observed seconds, an initial estimate appears. Allow time for early fluctuations to settle. When paused, the panel keeps history and suspends the finish date until play resumes. A restored backup may have older timing samples.


Use **New tournament → Resources & recording**. The number of entrants, the number of boards shown and the concurrent-game limit are independent. A paired round robin with 450 entrants and five cycles schedules 1,010,250 games.

A game normally launches two engines. At 28 games with 1 GiB of hash per engine, the requested hash alone can reach 56 GiB. Leave room for networks, executable memory, the desktop, Windows and backups. With pondering enabled both engines can search at once. Give GPU engines a shared GPU group and a realistic limit.

| Recording mode | Behavior |
| --- | --- |
| **Automatic** | Selects compact history for new schedules of at least 10,000 games and in a converted workspace. |
| **Compact archive** | Keeps the captured diagnostics, moves, scores, clocks and PGNs in checked history blocks. |
| **Competition logs** | Reduces routine protocol chatter from successful first attempts. Discarded messages cannot be recovered. Fault evidence and recorded move measurements are retained. |
| **Classic storage** | Keeps move history and captured diagnostic data in SQLite. |

Fresh processes are the default. For two-engine CPU matches, **Reuse engine processes between games** is available with pondering off. Both engines must support Clear Hash to reuse the pair. The worker clears the hash, starts a new game and checks readiness. It can fall back to a fresh process. Reuse is identified in reports and testing PGNs, and has its own rating configuration. For comparable measurements keep the policy consistent.

**Worker & recovery → Storage planning estimate** uses saved history to estimate growth. The forecast can change with the engines, time control, books and log settings. Configure **Pause tournaments below (GiB)** to stop assigning new games if available space on the workspace drive falls below a reserve. The default is 0, which disables it. Leave room for active games, the next backup and unrelated writes. Resume manually.

## Manage a field

For an eligible standalone round robin, open **Tournament actions** beside **Results & exports**. Review the roster, additions, withdrawals and the effect on existing results. A new catch-up group gets a prompt opening turn. Later turns are shared according to how many members of each group are still behind. When possible the scheduler gives the return color the next slot. Completed and running games both count. A blocked engine yields to other playable games. Keep backups before a large roster change and review the recorded revisions afterward.

To extend a completed standalone round robin, choose **Add engines…** and review the number of additional games. **Save extension paused** keeps earlier results and adds games for the newcomers. Existing conditions and cycles remain in force. This action is unavailable for event stages, Swiss or knockout tournaments.

In **Results & exports → Field coverage**, the map shows a window of entrants ordered by tournament points. In a paired event, a matchup counts as covered once a reversed opening pair is complete. In an unpaired event, one official game suffices. Select a square to see the games between those two profiles.

![Coverage of 101,025 possible matchups in a synthetic 450-entry test. Each square shows the number of complete pairs in the selected window.](arena-coverage.png)

**Engine coverage** shows games, W/D/L, opponents and connected group size. **Catch-up** lists newcomer scheduling and the moving average used for each earlier group. Active games count toward the scheduling target. A shortfall is a current estimate, not a fixed number of additional games. The **Failures** tab separates official losses from all failed competitive attempts.

The possible matchup count includes all pairs of active engines. Some formats intentionally play only a subset. Coverage does not determine schedule completion or imply that a rating is precise.

## Find and replay a game

Use **Ctrl+G** to filter by engine, opponent, color, result, termination or number. For an exact participant slot enter `#` followed by the slot number in the name filter. The list shows the highest game numbers first. If engines play concurrently, a higher number does not necessarily mean a later finish.

Select a game number to inspect the official attempt. Use the attempt selector to open an older result, diagnostic or replacement. Private bookmarks and notes stay with the selected attempt. A replacement does not move your note to the new game.

| Replay control | Action |
| --- | --- |
| **←** and **→** | Step one half-move. |
| **Home** and **End** | Jump to the first or last position. |
| **Play** and the speed selector | Play the recorded moves at a chosen viewing speed. |
| Move slider or graph | Seek to a position. The graph selector changes the measurement. |
| **Engine line** | When a PV was recorded, examine it on a second board from the position before the move. Only legal moves are shown. |
| **Copy FEN** | Copy the current game position. |
| **Export attempt PGN** | Export only the selected finished attempt. Check `OfficialAtExport` before including it in a rating study. |

Recorded opening moves appear before the engine’s moves when they lead to the saved starting FEN. Otherwise replay begins at the FEN. The score display is in pawns from White’s perspective. The evaluation graph uses centipawns. A score of −0.07 pawns equals −7 cp.

Click the opening pair number to see the two final diagrams with colors reversed. The pair score is from the first game’s White engine’s perspective. **Export both games** writes a testing PGN when both legs have official results.

![A reversed opening pair with the two final positions, scores and separate replay controls. The example uses scripted test games.](arena-pair.png)

## Judge ratings and uncertainty

Tournament standings describe the opposition each engine actually faced. Pool ratings adjust for the field and the selected reference. Choose a time category in **Rating Center**. Review the list, source tournaments, hardware, clock and conditions before comparing estimates. A common time category can contain different clocks or books.

Use **Compare engines** to see a rating difference with uncertainty, raw direct W/D/L, the independent direct samples and shared opponents. Each completed opening pair counts as one sample. A separate unpaired game also counts as one. An incomplete pair can already contribute to the standings while its sample is still unavailable for a paired estimate.

**Without direct games** refits after excluding meetings between the selected engines. If the remaining field does not connect them in a finite estimate, the comparison is unavailable. The saved anchor stays unchanged. Common opponents receive equal weight in the descriptive comparison, regardless of how often each opponent was played. See [the statistical methods](STATISTICS.md).

A narrow interval depends on the model assumptions. Repeated positions, related engine versions, hardware changes or adaptive scheduling may affect interpretation. LOS compares against the specified reference. It is not the probability of winning the tournament.

## Export results

Open **Results & exports** for tournament reports, openings, comparison tables and PGNs. Its **Standings** group saves the full field as text, CSV or JSON from any tournament tab. Technical reports may take longer because they inspect recorded measurements. Text exports are available for sharing. Check for private paths and launch arguments before distributing files.

**As recorded · fast export** streams the original saved score sheets for current official games in order. Choose **Engine testing** for detailed tagged moves, measurements and identifiers. **Save .pgn.gz…** compresses the export as it is written. A cancelled desktop export leaves the previous destination intact.

The workspace file `games.pgn` can include earlier attempts and multiple tournaments. Use an official export to prepare a rating dataset. The **Complete archive** preset can contain local paths and encoded settings. Base64 is not encryption. See [PGN options](PGN_EXPORTS.md).

## Pause, resume and recover

**Diagnose tournament** checks the saved pause message, queue and dependencies, resource budgets for up to 64 pending games, free space, engine failures, recorded file fingerprints and SQLite quick check. This runs on demand. Missing files and modified fingerprints require review. Choose **Export support report** to save a JSON summary without paths, names, IDs, moves, raw logs or engine options. You decide whether to share it. Use **Verify files** for a complete game archive and recovery check.

**Pause & drain** allows games already in play to finish. **Stop active games** archives interrupted attempts and puts those games back into the queue from their recorded openings. A diagnostic replay is separate from official scoring. Replacing an official result changes the standings. Later Swiss, knockout or event dependencies may need explicit review.

A normal close lets the worker finish durable saving. New games, a first recovery generation or a full integrity check can take longer. A clean reopening can reuse a recent successful check. **Check later** applies only to a routine check. After an unexpected shutdown, let recovery finish before resuming.

Use **Worker & recovery → Verify files** to check stored references, game history and recovery copies. If a save fails, restore free space and drive access before **Retry saving**. If the worker restores an older generation, inspect the message and game counts before resuming. Recent results beyond that backup may be absent. Do not remove journal files manually.

After deletion SQLite can reuse released pages. **Reclaim disk space** shrinks database files. It is separate from making a compact copy. Keep external exports you wish to retain. See [storage and recovery](STORAGE.md).

## Other workspaces

- **Tournament manager** can run events one at a time or together. Shared CPU, memory, GPU and board limits apply within that workspace. Other workspaces do not share those budgets.
- **Events & leagues** creates qualifying groups, divisions, seasons and custom stages. Use a saved tournament for the field and conditions. Review the advancement policy, roster and schedule before running. See [events](EVENTS.md) and [seasons](V1_4_SEASONS.md).
- **Suites & benchmarks** runs EPD best- and avoid-move cases or repeated thread-scaling tests with the selected profiles. They wait for the tournament worker.
- **Player Arena** lets you play a registered engine in a single game or a series. Configure clocks, analysis, sound and personal ratings. Check the casual or rated setting before play.
- **Broadcast** opens a separate designer with a private preview. Select a scene and apply it when the viewer-facing output is ready. Use the output in OBS.
- **Appearance** controls boards, pieces and graphics. Use the wheel to zoom and right-drag to look around a 3D board. Shift and right-drag change camera height. Photos use their own view. Lower the animation budget or select a still room when testing under load.
- **Hardware** offers CPU, memory, storage and supported GPU readings. Supported CPU temperatures and core clocks require the optional elevated reader and driver. A missing reading is shown as unavailable.

## Troubleshooting

If the selected workspace appears empty, check the full path in **Worker & recovery** and return to the original or converted folder. Confirm the correct rating list, time category, filters and version display. If a game cannot start, check its immutable executable, network and book paths, supported UCI options and available resources.

For a reproducible issue, record the application version, Windows version, engine identities, time control, opening policy, concurrency and exact steps. Check any shared screenshot or sample PGN for personal paths. Engine Arena sends no feedback automatically.

For the previous interface, see the [archived 1.12.11 guide](USER_GUIDE_1_12_11.md). It covers earlier controls for cameras, seasons, hardware and bulk editing. Use the current guide for storage and upgrades.

**CPU allocation.** Open Tournament actions or the Running now gear. The shared pool assigns CPUs before engine startup. Lower the board limit in one workspace and raise it in the other. In-flight games keep their assignments. See [CPU allocation](RELEASE_2_0_8.md) for pondering, SMT and memory options.

**Timing review.** Open Diagnose tournament to see which games overlapped a scheduling delay. Select a game for the affected side, ply and UTC time. A shared delay means two independent probes were late together. A flag never changes a clock, rating or result. See [Timing review](RELEASE_2_0_8.md) for thresholds and limitations.

[Release notes](RELEASE_2_0_8.md) · [Large tournament checks](SCALE_TESTING.md) · [Engine books and time forfeits](ENGINE_BOOKS_AND_TF.md) · [Hardware](HARDWARE.md) · [Build instructions](BUILDING.md)
