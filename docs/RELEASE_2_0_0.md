# Engine Arena 2.0.0

This release focuses on running large tournaments, preserving the evidence behind a rating and getting back to a saved game quickly.

Designed by Mark Young. Coding and implementation by OpenAI Codex, under Mark Young’s direction.

## Upgrade an existing workspace

Pause and drain play, close Engine Arena and keep the whole data folder. Install over the existing program or extract the portable ZIP to a fresh program folder. The installer and ZIP contain the same worker and desktop interface.

For a large tournament, launch **Engine Arena Workspace Manager** from the final setup screen or the Start menu, **Workspace Manager.cmd** from the ZIP or `EngineArena.exe --workspaces`. Setup offers the manager when it detects a saved workspace. Select the original folder and a new destination, then choose **Create or resume copy**. Keep the original closed while copying. You can pause at a checkpoint and resume using the same destination. New results or a roster change in the original require a fresh destination.

Open the verified copy and compare game counts, pairs, ratings, saved conditions and replays. External PGN destinations are disconnected in a copy to prevent two workspaces writing the same files. Reconnect them deliberately. Choose **Worker & recovery → Use at startup** only after deciding which workspace to use going forward.

**Keep the original if you may need to return to 1.x.** New compact data needs Engine Arena 2 or later. Moving a workspace requires copying its entire directory while the app is closed. A single SQLite file is insufficient. The converter does not remove or merge workspaces.

## Game storage and recovery

- Large new tournaments use compressed completed-game files automatically at 10,000 scheduled games. You can choose the recording mode in setup. Existing tournaments keep their original recording policy until explicitly converted.
- The working database holds the schedule, ratings, recovery information, game index and unfinished moves. Independent blocks let the worker retrieve one score sheet, a move list or the most recent diagnostics without loading a whole tournament.
- Every archive block has a length and checksum. Recovery checks the committed file contents against SHA-256. Individual recovery copies have independent history files. The worker reuses unchanged files within each recovery slot.
- Viewing an unchanged tournament can save activity, display preferences and draft changes in a small verified update tied to the current backup. Game and rating changes still require the ordinary verified backup path.
- A missing primary database now triggers recovery when a backup is present. A damaged game-history file can be repaired from a matching recovery copy. The program preserves the damaged original for diagnosis.
- Automatic PGNs that are missing or shorter than the committed journal are rebuilt in full. The replacement is flushed before it takes the original filename.
- Worker & recovery shows storage by type, saved diagnostic counts and the worker’s memory use. An optional disk-space reserve pauses new tournament assignments while active games finish. It is disabled by default.

## High-throughput play

In standalone round robins the scheduler can reserve several boards and their initial clocks in one transaction. It checks processor, memory and GPU limits for every game. Catch-up scheduling includes reservations already made in that group when it checks the field average. A short limit on each scheduling turn gives pause requests, backups and PGN output a chance to run even if new games finish as fast as they start.

The writer groups independent moves and results into durable transactions. Each board waits for its previous move to commit before the next timed search. The worker avoids repeatedly loading large opening lists, transmitting complete engine option catalogs to live boards or recomputing every search position from scratch.

Fresh engine processes remain the default. An optional two-engine CPU match mode reuses eligible processes, clears hash, sends `ucinewgame` and checks readiness. Pondering must be off. The worker retires a pair after at most 64 games per process. Unsupported or stale engines use fresh processes. Clear Hash cannot guarantee that all engine-specific state is reset. Rating identities, testing PGNs and reports distinguish this policy.

The live clock uses the captured UCI reply timestamp. The previous staged-clock convention is preserved for existing tournaments. New controls display the actual stages and fractional seconds.

## Desktop and analysis

- The tournament workspace brings progress, White wins, draws, Black wins, active boards, clock settings and completed pairs together. Switch among standings, games, live boards, searches and moves. **Custom layout** retains the configurable panels and graphs.
- **Ctrl+K** finds screens and games. **Ctrl+G** opens Game Finder. Search by engine, opponent, color, ending, score, pair or number. An indexed search skips ranges that cannot match and confirms results against the official attempt.
- Replay starts with verified book moves where available. Step through positions with the arrow keys, use the graph or the move slider, or play at a chosen speed. Replay shows both clocks and any recorded timing evidence. A saved principal variation can be played on a second board. Export one attempt as a PGN with its status at export time.
- A time forfeit now shows the clock at receipt of the engine reply. Older records can lack this evidence. The result rule already used the receipt timestamp.
- Save private notes on a specific attempt. A replacement keeps the old note with the original attempt. The final-game action opens the official result even if a diagnostic game was played later.
- **Field coverage** shows the field’s comparison groups, completed matchups, catch-up targets and failures. Click a square to inspect its games. Coverage and tournament completion are separate measures.
- **Compare engines** reports the rating difference, direct games, eligible samples and common opponents. A second fit excludes their direct games and checks whether the remaining field supports a finite estimate. Neither fit changes the saved anchor.
- The standard tournament report now shares work across its result, color, attempt and timing sections. Compact recordings include optional technical summaries for longer games. The report can still read original moves when a summary is unavailable.
- **As recorded** streams current official score sheets in game-number order. The existing clean, annotated, engine-testing and complete archive presets remain available. Save compressed PGNs directly with **Save .pgn.gz…**. Cancelling an export leaves a pre-existing destination intact.
- Engine profiles, time presets, saved positions, events, experiments and the broadcast entry screen have updated controls. All eight language catalogs include the new screens.

## Reports and saved settings

- Results & exports now offers full standings in text, CSV and JSON. The tournament preview renders immediately when its report arrives, including after text-size and performance changes.
- Opening and color reports group official games in one pass. If the whole opening list is already on screen, exports can reuse it at the same results revision. A partial page always triggers a complete export.
- The first-50 technical report counts only games in its scope. A completed full-field scan can supply those measurements without a second pass. The program checks cached reports before reuse and rebuilds damaged entries.
- Head-to-head, failure details and rating source counts run on separate read-only database connections. Failure details use the issue index and skip the game scan when the count is zero.
- Drafts retain unpaired play and the selected shuffle seed. Custom matchups refresh their opening count when edited. Reopening an engine profile preserves saved UCI button selections such as Clear Hash.
- The large-text layout makes room for time controls, game counts, the concurrency control and final scores.

## Limits and validation

Storage depends on move count, diagnostic volume, opening data, the number of independent backups and optional external PGNs. A first conversion and the first snapshot in a new recovery slot need temporary free space. A full verification after interrupted work can take considerably longer than a clean reopen.

Ultra-bullet performance also depends on engine launch time, thinking time, load, memory bandwidth and storage latency. The included `scripts/scale_proof.py` and `scripts/scale_fixture.c` exercise scheduling and saving with short, deterministic games and external UCI processes. They cannot measure engine strength. See [large tournament checks](SCALE_TESTING.md) for procedures and limitations.

[User guide](USER_GUIDE.md) · [Storage and recovery](STORAGE.md) · [PGN choices](PGN_EXPORTS.md) · [Statistics](STATISTICS.md) · [Build instructions](BUILDING.md)
