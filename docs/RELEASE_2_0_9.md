# Engine Arena 2.0.9

## Tournament performance

Select **Pace** beside the estimated time remaining to see games per hour for the last 10 minutes, 1 hour, 3 hours and 24 hours of active play. Each row shows its actual coverage and official games. A short row means the full window is not available yet. The forecast uses up to three hours at the current tournament concurrency and CPU budget. A limit change starts a fresh forecast while retaining the historical rows. A schedule change updates the remaining workload. The daily projection and local finish time assume continuous play. A knockout can grow and an SPRT can end early.

The worker samples about every ten seconds independently of the visible screen. It excludes paused and offline periods, skips observation gaps over a minute and keeps recent measurements in the workspace. On first upgrade, collection starts with active play. After at least two new results over ten observed seconds, an initial estimate appears. Allow time for early fluctuations to settle. When paused, the panel keeps history and suspends the finish date until play resumes. A restored backup may have older timing samples.

The display uses compact indexed counters. It does not scan game scores, change ratings, allocate CPUs or change the playing schedule. Keep a full workspace backup and close every Engine Arena instance before updating from 2.0.8.
