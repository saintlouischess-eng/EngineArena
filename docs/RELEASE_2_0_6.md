# Engine Arena 2.0.6

## Diagnose a paused tournament

Open Tournament actions → Diagnose tournament, or use the button beside a pause warning. The panel identifies the affected pairing when available, explains the next step, and checks engine failures, file fingerprints, workspace free space, the database, resource limits and scheduling. The support JSON contains counts and diagnostic codes. It excludes player names, paths, IDs, game moves, engine options and raw error text.

## Opening protection

Strict remains the default. Warn pauses for your decision before a repeated assignment. Disabled allows scheduled repeats in this tournament only. You can choose the mode during setup or after draining a tournament. A one-time exception covers a single assignment, including the return color and retries. The next pairing still uses your chosen rules.

For a blocked, unstarted pairing you can supply additional opening positions. Previously played games, the original book and the existing rating ledger stay in place. New fallback positions can replace repeated fixed starts only when explicitly supplied. Decisions and exception counts appear in the tournament report. Repeats are scored normally and can affect ratings.

If an older version paused on an opening, resume once in 2.0.6 to identify the exact pairing. A missing history warning can be resolved by restoring verified opening evidence. Allowing an unchecked game does not restore that evidence. Overrides cannot fix a damaged database, change a played position or bypass storage safeguards.

## Upgrade

Use Pause & drain for every active tournament. Pause queues and events, wait for saves and close all Engine Arena windows. Back up your complete workspaces. Run the 2.0.5 to 2.0.6 updater in the existing installed program folder. Open your usual workspace and resume play. Keep Strict for rating-list testing.
