# Workspace storage and recovery

## Choose a workspace

Engine Arena stores the program and its data separately. The default data folder is `%LOCALAPPDATA%\EngineArena\Data`. A workspace contains the game index, engine library, rating lists, settings, records and recovery copies. Launching the same program from another installation folder does not create a separate rating list.

Use **Engine Arena Workspace Manager** from the Start menu, **Workspace Manager.cmd** from the portable folder, or `EngineArena.exe --workspaces`. Choose an existing folder or start in an empty one. The manager is useful before opening a large legacy database. In an open workspace, **Worker & recovery → Open workspace** opens another folder in a separate window. Only one writer can own a given workspace.

**Use at startup** saves the current choice for ordinary launches after confirmation. An explicit `--data` folder takes precedence. If the saved folder goes offline, check the drive letter and connection. Choosing the original folder opens that separate workspace for the current session. It does not merge the two.

## Convert a large 1.x workspace

1. Stop the queue and any linked event. Pause and drain all tournaments and experiments. Finish or pause Player Arena. Close the original workspace before using the standalone manager.
2. Keep an independent backup of the whole closed workspace. Ensure that the destination drive has room for the new database, history, PGNs and a verified recovery generation. Space estimates are approximate. The original remains in place.
3. Select the source folder and an unused destination outside it. In the manager choose **Create or resume copy**. From inside Engine Arena the equivalent action is **Worker & recovery → Make compact copy**.
4. During conversion, **Stop at checkpoint** allows a later restart. Reuse the same source and destination. Keep the original game and roster data unchanged. Never open the staging folder ending in `.ea-building` as a normal workspace.
5. After validation, open the completed destination. Confirm the official games and pairs, tournament state, standings, rating list, profiles, opening history and representative replays. Run **Verify files** when convenient.
6. Reconnect any optional automatic PGN outputs deliberately. The converter disconnects active output links, remembered destinations, draft output choices and the external Player Arena folder in the copy. This prevents both workspaces from silently appending to the same export.
7. Choose which workspace will be authoritative for future play. Select **Use at startup** from that workspace if desired.

Completed attempts, move history, saved evaluations, clocks, the original PGNs and captured diagnostics are copied. Where earlier retention settings omitted a line, conversion cannot recreate it. External engine executables, neural networks, tablebases and separately exported files are not bundled into a workspace. Keep those paths available.

The converter creates `copy-report.json` with counts and byte totals. Its working-data comparison excludes separate PGNs, recovery generations and optional external files. After the copy, both workspaces occupy space. The application never deletes the original as the last step of conversion.

### Command line

Run the following from the installed or extracted program folder. The source must be closed and the destination must be new.

```powershell
.\worker\ArenaWorker.exe --data "D:\Arena\Legacy" --compact-copy "D:\Arena\Compact" --copy-workers 4
.\EngineArena.exe --data "D:\Arena\Compact"
```

The CLI accepts one through eight conversion workers and emits progress as JSON. The manager chooses up to eight based on processor count. More workers use more memory during conversion. This is independent of the UCI thread setting.

## Recording modes

| Mode | Completed game storage | When to use it |
| --- | --- | --- |
| Automatic | Compact for 10,000 or more games at creation, or in a converted workspace. Otherwise classic. | Ordinary setups |
| Compact archive | Compressed PGN, moves and captured diagnostics in indexed, checked history files | Long tournaments and detailed audits |
| Competition logs | Same move and PGN history, fewer routine protocol messages for successful original attempts | Long runs where full search chatter is unnecessary |
| Classic storage | SQLite move and compressed diagnostic tables | Small events or established database-only workflows |

Automatic mode resolves when the tournament is prepared. Extending the roster later does not silently change its recording policy. An explicit compact copy migrates already saved attempts. A user-selected recording policy still governs future play.

Competition logs omit routine position, search and evaluation chatter for successful first attempts. They retain recorded move evaluations, clock measurements and the final PV where provided. Standard fault cases, interruptions and diagnostic or replacement attempts keep the captured messages. The omission counter records policy filtering. This choice is irreversible for discarded messages.

Live capture is bounded independently of recording mode. Per engine, the move buffer retains up to 256 lines, giving priority to protocol replies and diagnostics over routine info messages. The captured copy of each line is limited to 4,096 characters. The protocol parser still processes the original accepted message. A capture notice records clipping and queue loss. The pipe reader separately enforces a 65,536-byte line limit and a bounded queue. No setting promises an unbounded raw pipe transcript.

## What each file does

| File or directory | Purpose |
| --- | --- |
| `arena.sqlite3` | Authoritative index, active moves, results, clock and rating records |
| `arena.sqlite3-wal` and `arena.sqlite3-shm` | SQLite journal and coordination files. Leave them with the database. |
| `records\*.eag` | Compressed history referenced by committed offsets. A new file normally starts after the previous one reaches 64 MiB. |
| `games.pgn` | Automatic journal of completed attempts, including retries and historical results |
| `interrupted.pgn` | Automatic journal of incomplete attempts |
| `backups\recovery-N.sqlite3` | Verified recovery index for one rotating generation |
| `backups\recovery-N.records` | Independent history files for that recovery index |
| `backups\recovery-N.session` | Optional checksummed update of activity, display choices and the unsaved setup draft for that exact generation |
| `deletions.sqlite3` | Durable deletion and rating-cleanup decisions that also apply after restoration |
| `clean-shutdown.json` | Single-use startup hint after a successful close |
| `report-cache` | Disposable completed reports and technical summaries |

Keep these files together. Close the app before moving or backing up a workspace. Copy the entire folder to another location. Separate storage on another physical device protects against losing the original drive.

## What happens on a move

The worker records a move before starting the next search on that board. Independent boards may share a transaction. Engine thinking time stops at the captured reply timestamp. Waiting for the move to commit happens outside that search.

When a compact attempt ends, the worker appends checked blocks and flushes the record file before committing its offsets, result, official pointer and output journal in SQLite. Only committed offsets are readable. Uncommitted tails cannot appear as games. The next writer avoids reusing a failed partial record. Making a new compact copy copies committed history.

The automatic PGN writer flushes bytes before advancing its saved cursor. A partial append can be replayed after restart. A missing or shorter-than-committed PGN is rebuilt into a sibling temporary file and replaced only when complete. The automatic files are application-owned journals. Do not edit them or choose them as manual export targets.

## Backup cadence and drive limits

**Worker & recovery** shows working data, history, recovery files, PGNs, the journal, free drive space and the worker’s resident memory. Engine processes, the window and WebView2 use additional memory.

The default is three rotating backups. You may retain two through ten and choose a minimum interval from one through sixty minutes. The default minimum is five minutes. Long backups increase the effective interval, capped at one hour. Measurements are taken from completion of the previous copy. Changes committed during a copy remain pending for another backup.

A full recovery generation uses a private SQLite copy, full integrity checking, checked history files, disk flushes and atomic publication. Unchanged history files already verified in that slot can be reused. A new slot requires its own physical copies. This costs space but keeps one missing or damaged history file from destroying every generation.

When only activity, display preferences or an unsaved draft changed, the worker can save a small compressed update against the verified database generation. Its identifier and SHA-256 must match. Missing or unreadable updates cannot overwrite game results. A changed profile, game, tournament condition or rating still requires the full backup path. Closing after play can therefore take longer than closing after browsing.

The storage forecast uses recorded bytes and game counters after 100 official games. Engine mix, game length, log verbosity, invalidated results and conditional schedules can change actual usage. External exports and files retained for damage diagnosis require additional space.

**Pause tournaments below (GiB)** defaults to 0, which disables the limit. When enabled, the worker periodically checks free space on the workspace volume. At low space or if it cannot measure the drive, it holds the queue and events, stops new tournament assignments and lets active games finish. Allow enough room for those games, the next recovery copy and other writers. This is a soft threshold. It cannot reserve space against other applications or protect external PGNs on another drive. Resolve the cause, then resume manually.

## Reopening and failure recovery

After a clean close the worker compares database and WAL signatures and checks the history against its committed manifest. A matching receipt allows a recent successful database check to be reused. After 24 hours, **Check later** can defer a routine check for one launch. A missing or stale receipt after unexpected termination requires verification.

If a primary history file is damaged, a recovery file with a matching committed checksum can repair it. If the database itself is missing or damaged, the worker looks for a verified recovery generation. Inspect the recovery notice before resuming. Results newer than a restored backup may be absent. Damaged originals are retained for diagnosis. A records folder with no usable database must never be treated as an empty workspace.

Interrupted games are retained as attempts. The next run starts those games from their recorded openings. Completed results stay committed. The queue, linked events and recovered tournaments require an explicit resume.

**Verify files** performs a read-only audit of the database, archived attempt references, roster history, recovery generations and file checksums. It is an integrity check. It does not independently replay the chess rules for every game or validate engine strength.

If a write fails, scheduling stops. Free disk space or restore access, then use **Retry saving**. Do not discard the WAL, records or backups. For an interrupted conversion, resume from the original folder.

## Deletion and storage maintenance

Deleting a tournament applies the requested removal to its game records, managed PGNs and recovery generations. Choose the desired rating retention policy at confirmation. Unrelated tournaments and external PGNs remain separate. The durable deletion ledger prevents an old backup from bringing deleted records back.

Freed SQLite pages can be reused. **Reclaim disk space** compacts database files and packs older logs. It can take time and requires free scratch space. If your goal is to move game history out of a large classic database, use **Make compact copy**.

[Return to the guide](USER_GUIDE.md) · [Validation procedure](SCALE_TESTING.md)
