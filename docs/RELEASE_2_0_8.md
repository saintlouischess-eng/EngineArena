# Engine Arena 2.0.8

## Shared CPU allocation

Open Tournament actions → CPU allocation, or use the gear by Running now. Each Windows user has one shared pool across running 2.0.8 workspaces on the same computer. The panel shows the local and other workspaces, processor IDs, headroom, current games and each engine's assigned CPUs.

- Strict CPU affinity starts enabled on Windows x64 with a single processor group. Engine Arena sets the job and process masks on a suspended process, reads back the result and then starts the engine. A placement failure stops the affected tournament for review and requeues the interrupted game without a rated loss.
- With pondering off, both colors can share the same CPUs. With pondering on, the two sides get disjoint CPU sets. Each engine gets only its configured thread count in usable processors. A manual CPU list narrows the choices. Disjoint manual lists can require more processors than the usual shared estimate.
- Physical cores come first. By default, reserve one physical core per eight, with a minimum of one on systems with four or more cores and a maximum of four. SMT siblings are optional. Reserving zero allows the engine pool to use all cores. Windows can still schedule other work on any core.
- Change Concurrent games and CPU budget in the relevant windows during play. For example, lower Blitz from 22 to 16, then raise Bullet from 6 to 12. Six finishing games free six single-thread slots. Existing games do not change their assignments. Memory limits, local CPU budgets and parallel queues still apply.
- On 32 physical cores with four reserved, two engines at 14 threads each fit twice with pondering off, or once with pondering on. On eight physical cores with one reserved, seven single-thread boards fit with pondering off. When the pool is full the next board waits without starting its clock.
- The optional ordinary-pages setting removes large-page allocation privileges only from new engine processes. It starts off. Drain every workspace before switching this setting or strict affinity. Record memory-policy changes when comparing results.
- The CPU allocation panel samples Windows affinity for local tournament engines every two seconds. Review CPU affinity at launch on a saved game or in the tournament report. Dynamic assignments do not create new engine identities. Previous games retain their original evidence.

## Scope and recovery

A stopped worker's reservations are reclaimed on the next pool operation. The pool does not manage older Arena versions, separate Windows accounts or unrelated programs. Strict mode limits CPU placement, not the creation of internal threads. It cannot eliminate memory pressure, driver delays or Windows scheduling interruptions. Systems spanning multiple Windows processor groups keep Windows scheduling and display a limitation in the panel.

To update, drain and close every workspace, keep a backup and apply the update to the existing 2.0.7 program folder. Leave tournament data in its current location.
