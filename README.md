# Engine Arena 2.0.10

Engine Arena runs chess-engine matches and tournaments on Windows 11 x64. It records clocks, opening pairs, engine settings and game results so you can examine individual decisions and compare engines across a field.

Designed by Mark Young. Coding and implementation by OpenAI Codex, under Mark Young’s direction.

[User guide](docs/USER_GUIDE.md) · [Changes in 2.0.10](docs/RELEASE_2_0_10.md) · [Storage and recovery](docs/STORAGE.md) · [Build from source](docs/BUILDING.md) · [Report an issue](https://github.com/saintlouischess-eng/EngineArena/issues)

## Combined production

Select the Today counter in the header to see all open workspaces, daily and weekly production, CPU usage and projected game volume. Export the weekly comparison as an offline web page or CSV. Reopen a workspace to restore its totals from its official game history.

## Tournament pace

Select **Pace** beside the estimated time remaining to see games per hour for the last 10 minutes, 1 hour, 3 hours and 24 hours of active play. Each row shows its actual coverage and official games. A short row means the full window is not available yet. The forecast uses up to three hours at the current tournament concurrency and CPU budget. A limit change starts a fresh forecast while retaining the historical rows. A schedule change updates the remaining workload. The daily projection and local finish time assume continuous play. A knockout can grow and an SPRT can end early.

The worker samples about every ten seconds independently of the visible screen. It excludes paused and offline periods, skips observation gaps over a minute and keeps recent measurements in the workspace. On first upgrade, collection starts with active play. After at least two new results over ten observed seconds, an initial estimate appears. Allow time for early fluctuations to settle. When paused, the panel keeps history and suspends the finish date until play resumes. A restored backup may have older timing samples.

## Tournament diagnostics and opening protection

Open **Tournament actions → Diagnose tournament** for the reason play stopped, recovery choices and an exportable support summary. Strict repeat protection stays on by default. To run intentional repeats, choose Warn or Disabled for that tournament, or allow just the blocked pairing. Previously scored games stay intact.

## Live result percentages

White wins, draws and Black wins now show both counts and percentages on the tournament result bar. The display adjusts to the available space.

## Catch-up across roster changes

New catch-up groups get a prompt first turn. Groups then share turns by the number of underplayed entries. Existing schedules pick up this change automatically.

## Start with an existing marathon

1. In your current version, pause and drain play, then close every Engine Arena window. Keep the entire original workspace.
2. Run `EngineArenaSetup-2.0.10-win-x64.exe` in the existing program folder, or extract `EngineArena-2.0.10-win-x64.zip` to a new program folder. The installer includes the WebView2 prerequisite and matching source. The portable ZIP uses an existing WebView2 runtime.
3. Open **Engine Arena Workspace Manager** from the last setup screen or the Start menu. With the ZIP, start **Workspace Manager.cmd**. You can also run `EngineArena.exe --workspaces`.
4. Choose the original workspace and a new destination on a drive with enough room. Select **Create or resume copy**. You can stop at a checkpoint and use the same destination later. Keep games and the roster unchanged until you finish the copy.
5. Open the copy. Check the official game count, completed pairs, standings, Rating Center and a few replays. In **Worker & recovery**, select **Use at startup** if you want this copy to be your usual workspace. Reconnect any external PGN output you want to continue.

Keep databases, record files and backups together. Use Engine Arena 2 or later for compact workspaces. The converter leaves the original directory in place for comparison and rollback. Games played in different workspaces stay separate.

The default workspace is `%LOCALAPPDATA%\EngineArena\Data`. To start with an empty rating list, use the manager or supply a fresh folder.

```powershell
.\EngineArena.exe --data "D:\Engine Tests\New list"
```

## Run a test

Add trusted UCI executables in **Engine library**. Inspect the reported engine identity and supported options. Engines, networks, opening books and tablebases are supplied by the tester.

Choose **Quick match** for a pair of engines or **New tournament** for a larger field. Review the clock, opening set, color reversal, resource limits, adjudication, retry policy and recording mode. Save the setup paused. Start it when the conditions are right.

For new events with at least 10,000 scheduled games, automatic recording moves completed history into checked, compressed files. Smaller new events also use compact recording in converted workspaces. A separate competition setting can discard routine search messages from successful first attempts. The default keeps the recorded diagnostics.

## Explore the results

- In the tournament workspace, switch between standings, games, boards, search information and moves. **Custom layout** keeps the configurable panels, graphs and saved layouts. Use **Ctrl+K** to find screens or jump to a game.
- **Ctrl+G** opens Game Finder. Filter by opponent, color, result, termination, game number, opening pair or saved note. Inspect the two legs side by side or export the pair.
- **Results & exports → Field coverage** shows which engines have met, whether completed pairs connect the field, newcomer catch-up targets and failures. Open the games behind any matchup.
- **Rating Center → Compare engines** estimates the difference between two configurations, then refits the remaining field without their direct meetings. Check common opponents, eligible samples and uncertainty. The saved anchor stays in place.
- **Export PGN → As recorded** streams the original score sheets for the current official games. Use **Engine testing** for customized tagged measurements. You can also save `.pgn.gz`.
- **Worker & recovery** shows the database, archive, backup and PGN sizes separately. Verify the files, review activity and set an optional free-space reserve for tournament play.

## Features and reference

Matches, round robins, gauntlets, Swiss, knockouts, double elimination, ladders, self-play, custom matchups and SPRT are available. The tournament manager supports sequential and simultaneous events with shared CPU, memory and GPU limits. Linked stages support qualifications and continuing league seasons.

Use staged and repeating clocks, increments, delay, Bronstein, fixed move time, node or depth limits and per-engine handicaps. Reversed opening pairs, opening inventories and per-engine move books support reproducible tests. Started tournaments retain their recorded clock convention.

Player Arena supports games against installed engines, sounds and clock controls. Follow tournaments on 2D or 3D boards. The broadcast designer supplies a separate viewer-facing output for OBS. Hardware readings depend on the machine and available drivers. The elevated CPU reader is optional.

The interface includes English, Spanish, French, German, Portuguese, Italian, Dutch and Polish.

[Tournament manager](docs/SIMULTANEOUS_TOURNAMENTS.md) · [Knockouts](docs/KNOCKOUT.md) · [Events](docs/EVENTS.md) · [SPRT](docs/SPRT.md) · [Engine books and time forfeits](docs/ENGINE_BOOKS_AND_TF.md) · [PGN exports](docs/PGN_EXPORTS.md) · [Statistics](docs/STATISTICS.md) · [Hardware](docs/HARDWARE.md)

## Verification and source

Use the SHA-256 list supplied with the build to check the files. Engine Arena itself is unsigned. The desktop uses WPF, .NET 10 and WebView2. A Python 3.12 worker handles UCI communication and durable recording. The optional native rating kernel includes a Python fallback.

Application source and original artwork use GPL-3.0-or-later. Bundled components retain their respective licenses. See [LICENSE](LICENSE), [NOTICE](NOTICE), [third-party notices](docs/THIRD_PARTY.md) and [credits](CREDITS.md).
