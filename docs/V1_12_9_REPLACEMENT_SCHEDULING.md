# Engine Arena 1.12.9: Replacement scheduling

Earlier replacement engines could stop receiving games after another roster
change. The newest group kept catch-up priority, but previous groups waited for
their appended schedules behind the original tournament schedule.

All replacement groups now retain their admission policy. Catch-up gives
priority to underplayed entrants, including earlier groups, and counts games
already running when deciding which entrants need more games. Groups with
equal priority rotate. Resource-blocked pending games cannot indefinitely hide
eligible games farther down a group's queue.

Existing tournaments recover earlier admission choices from their saved roster
history automatically when reopened. Future additions save the choice with the
extension itself. Balanced admissions continue alternating with ordinary games;
after-existing admissions keep their requested order. Unknown legacy policies
are left in ordinary order rather than silently changing the user's choice.

The update changes selection priority only. It preserves existing game and
attempt identities, completed results, ratings, paired openings, colors and the
final round-robin coverage. Withdrawn entrants stay excluded from new games.
No manual roster revision, result replay or ratings reset is needed.

Before installing, pause and drain the tournament, end the live broadcast if
its helper is in use, and close Engine Arena. Install 1.12.9 over the existing
installation, reopen the saved tournament and resume it. Earlier catch-up
entrants will receive priority automatically. The usual resource limits still
apply; no engine settings or clock tolerances are changed by this update.
