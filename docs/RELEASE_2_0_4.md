# Engine Arena 2.0.4

## Catch-up for successive additions

Previously the group with the largest absolute gap could take every catch-up turn. An engine added later could wait for thousands of starts even with no recorded games.

- A newly added catch-up group gets an opening turn as soon as a suitable board is available. A paired tournament gives its reversed-color game the next opportunity when the entrant is still behind and both sides fit the limits.
- Later turns are shared in proportion to how many active entrants in each group still need games. A group with one entrant gets a share alongside a much larger group. Games already in play count toward each group's target.
- This works with existing rosters. A restart checks the outstanding games and skips past the previously created stretch of the pairing schedule. The scan wraps around to revisit any gaps. Resource restrictions, withdrawals, opening history and ordinary game eligibility still apply.

The update changes the order of future starts. It keeps existing opponents, scheduled pair identities, openings, results, clocks, ratings and saved layouts. Balanced and after-existing selections retain their own policies.

## Updating

Pause and drain the games, keep a backup of each workspace and close Engine Arena, including any active broadcast helper. Apply the 2.0.3 to 2.0.4 update to the existing program folder. Open your usual workspace and resume play. There is no need to add an engine a second time or reset a rating list.
