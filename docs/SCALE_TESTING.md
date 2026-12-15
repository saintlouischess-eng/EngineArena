# Large tournament checks

These checks separate the cost of storing a large history from the cost of running engines. A schedule with one million unplayed games says very little about either.

## Packaged UCI test

The fixture is a small, deterministic UCI program in `scripts/scale_fixture.c`. It recognizes three starting positions and supplies a fixed legal sequence. The sequences end in a Black checkmate, a White checkmate or a threefold repetition after four, five or eight additional half-moves. Both colors play each position. The known outcomes allow an exact database check after shutdown.

Build on Windows x64 with a C compiler and a Python environment containing the development requirements. Run from the source tree. Substitute your actual program location and a fresh, disposable workspace.

```powershell
gcc -std=c11 -O2 -Wall -Wextra scripts\scale_fixture.c -o scale-fixture.exe
.\.venv\Scripts\python.exe scripts\prove_package.py "$env:LOCALAPPDATA\Programs\Engine Arena\worker\ArenaWorker.exe" ".\scale-fixture.exe" "D:\Arena QA\Trial-01" --games 600 --boards 28 --interval 5 --reuse
```

For the endurance test use a new folder, `--games 1000002 --boards 28 --interval 45 --reuse`. Use an even game count. The fixture’s three-position cycle and color reversal divide 1,000,002 games into 500,001 opening pairs and exactly 333,334 games of each result. The clock is one second per side, zero increment, zero configured overhead and zero time tolerance. The worker records full compact history. Omit `--reuse` for a separate fresh-process run.

The script starts the specified packaged worker on localhost and uses its normal authenticated API to discover the test profiles, create the event, start the worker and sample its progress. It does not inject game rows. It reports the worker and fixture hashes, clock, settings, memory, handle count, observed concurrency, commit queues, database and archive sizes. It checks the field, ratings, shutdown and reopening, seeks the last game, then verifies the completed results, opening assignments and reversed colors against the expected sequence. The output `verified.json` is written only after the checks finish.

Create a file named `pause-after-drain` in the test workspace to request a clean pause. Remove it and add `--resume` to the same command to continue. The identity marker must match. A resumed run reports the number already played separately. Keep the temporary worker log and readiness files private.

## Large field with fresh processes

For a full 450-profile round robin, omit `--reuse`. The packaged API registers distinct fixture profiles, each with a different argument and advertised identity. The same compiled UCI peer supplies their fixed replies. Each game starts two fresh processes. The five double round robins contain 1,010,250 games, 505,125 opening pairs and 101,025 distinct matchups. Each profile plays 4,490 games.

```powershell
.\.venv\Scripts\python.exe scripts\prove_package.py "$env:LOCALAPPDATA\Programs\Engine Arena\worker\ArenaWorker.exe" ".\scale-fixture.exe" "D:\Arena QA\Field-01" --engines 450 --games 1010250 --boards 28 --interval 45
```

The `--engines` option accepts 2 to 1,000 profiles. Choose a game count divisible by N × (N − 1), where N is the number of profiles. For a small check use `--engines 25 --games 600`. The driver checks all rating pages and every participant’s number of distinct opponents after play.

## Source-worker test

```powershell
.\.venv\Scripts\python.exe scripts\scale_proof.py ".\scale-fixture.exe" "D:\Arena QA\Source-01" --games 1000002 --boards 28 --interval 30 --reuse
```

This path uses the source worker and real UCI subprocesses. Never point either script at a production workspace. Run the smaller case first and allow space for the database, PGNs, independent backups, temporary files and hardware-specific overhead.

## Independent record check

After the worker and test script have closed, run the following on a completed proof. Keep the files together. The checker expects the supplied UCI fixture, uninterrupted play, full compact recording, whole paired cycles and a multiple of six games. It accepts two-player matches and larger round robins. It reads a closed snapshot and never launches an engine.

```powershell
.\.venv\Scripts\python.exe scripts\verify_scale_records.py "D:\Arena QA\Trial-01"
```

This separate reader uses Python, python-chess and Zstandard without importing Engine Arena modules. It reconstructs the three legal lines, then checks every attempt against the expected line. It verifies the PGN stream byte by byte, saved positions and clocks, the engine protocol, process evidence, color reversals, rating links, matchup counts and archive checksums. The 1,000,002-game match should produce 500,001 pairs, 5,666,678 half-moves and 333,334 games of each outcome. The 1,010,250-game field should produce 5,724,750 half-moves and 336,750 games of each outcome. The checker targets this particular fixture. General workspaces have their own **Verify files** action.

## Stored-history stress test

A separate development test populated a 450-entry round robin with five paired cycles. It reused 56 previously played and replayed engine score sheets, with generated identities, scheduling records and test diagnostics. This is synthetic storage data. The field’s standings have no chess-strength interpretation.

| Measure | Verified value |
| --- | ---: |
| Official game records | 1,010,250 |
| Complete opening pairs | 505,125 |
| Distinct engine matchups | 101,025 |
| Opponents per entry | 449 |
| Games per entry | 4,490 |
| Recorded half-moves | 103,406,305 |
| Working SQLite index including the search indexes | About 3.15 GB |
| Checked game history | 10.81 GB |
| Separate automatic PGN | 3.80 GB |
| Compressed PGN after round-trip verification | 1.05 GB |

Sizes are decimal and exclude the independent recovery generations. The application’s storage display uses binary units. There is no single reliable size per game. Long principal variations, engine output and hardware evidence change the numbers considerably.

Separate read-only SQL checks counted every game result, verified the opening and reversed colors of every pair and rebuilt the comparison groups. The rating projection agreed with the full SQL calculation for all observations, including removals, new arrivals, replacement and rollback. A deterministic random sample of 200 games was replayed from the stored FENs and move notation. The complete ordered PGN matched the original stream after compression and decompression.

For a recovery drill, a disposable copy had a damaged main database, no primary history and a truncated PGN. A verified recovery generation restored the tournament. Thirteen data-table digests, activity and settings, official results, pair counts and the complete PGN digest matched. A separate one-byte change in an archive file was detected and repaired. The damaged file was retained.

## Interpreting scale results

The UCI peer is a test instrument. Short forced lines exercise dispatch, protocol handling, clocks, durable writes and game finalization at high frequency. They cannot measure the speed or strength of a normal chess engine. Repeated traces exercise record size, queries, exports and recovery. Neither test promises an identical completion time, memory footprint or disk requirement on another machine.

For realistic testing, start with a smaller representative run using the intended engine binaries, networks, opening policy, time controls, hash, threads and number of active games. Inspect time forfeits, diagnostic logs, storage growth and the effective games per hour. Do not silently change the time allowance, adjudication policy or process reuse between comparisons.
