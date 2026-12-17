# Engine Arena 2.0.3

## Opening history

Engine Arena now remembers opening positions across engine tournaments in the same workspace. Two builds can use a position once at a given time control, including the return game with colors reversed. A different opponent or clock can still use the same opening.

The scheduler checks the final board position even when the moves or book names differ. If a candidate has already been used, it looks for a fresh position in the selected pool and records the change for both colors. This may override a shared opening assignment for that particular matchup. A fixed position stays fixed. If there is no usable position, play pauses with an explanation.

The first upgrade indexes saved games, including withdrawn entries. Earlier results stay intact. Rating records from previously deleted tournaments can lack opening evidence. The affected opponents and clock are held until that evidence is recovered. Other pairings can continue in separate events.

Pause and drain running games, close every Engine Arena window and back up each workspace before installing. Keep each rating series in its own continuing workspace. No results or engine ratings are moved between workspaces.
