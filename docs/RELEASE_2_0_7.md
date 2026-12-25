# Engine Arena 2.0.7

## Timing review

Open Tournament actions → Diagnose tournament → Timing review. Select a game to inspect the search, side, overlap and UTC timestamp. Older games retain their original clock evidence. They do not have retrospective monitor data.

One worker thread, a separate process and the tournament event loop sample a monotonic timer every 50 ms. An interval of 250 ms or more generates a gap. The first scheduled 50 ms is excluded when measuring overlap. A shared delay requires the worker thread and independent process to miss at least 100 ms together during the same search. The event loop alone cannot trigger that classification. The separate process reads no tournament files.

The review records time forfeits and watchdogs with timed searches, plus games where a worker or independent probe gap overlapped a search. The list shows 100 current official games per page, with time losses and watchdogs first. Individual attempts retain up to 16 priority observations. Incomplete coverage is identified if the probe was unavailable or the bounded history rolled over. Probe failures do not block play.

A missed wake can reflect scheduling, sleep or resource pressure. It does not prove a computer fault or that a move was on time. Only the original clock rules and pipe receipts decide results. No change to tolerance, ratings, pairings or automatic replay. The private review is excluded from PGNs and support exports.

For a deadline expiry, the clock audit also shows the quit command and any later observed pipe receipt when available, measured from search start. Quitting can prompt a move. These timestamps are kept separate from the referee decision.
