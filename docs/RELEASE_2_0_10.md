# Engine Arena 2.0.10

## Combined production

Select the chart and Today counter in the header or choose Combined production under Tournament actions. Every open 2.0.10 desktop workspace under the same Windows account contributes to the dashboard. Leave this page or restart the program whenever you like. There is no additional server to start.

- Today, yesterday, this week, month, year and all time count official tournament games in the open workspaces. Days use your PC's clock. Weeks start on Sunday. Last 60 minutes, last 24 hours and last 7 days use complete minutes.
- The chart shows 7 or 30 calendar days, including today so far. Point to a bar, click it or use the keyboard to see each workspace's count. Records use completed calendar days and completed clock hours.
- Open workspaces shows boards in play, assigned CPU threads, speed, actual counts and each workspace's share. Choose 24 hours or 7 days to switch the contribution and forecast columns.
- Weekly CSV and Weekly HTML save the seven chart days, current counts, individual workspace totals, records and forecasts. The HTML file opens offline. Review workspace names before sharing.
- Clocks, ratings, opening history, CPU policy and game scheduling remain separate and unchanged. No online services or special drivers are required for this dashboard.

## Reading forecasts

Games per hour adds the rates of currently playing tournaments. Each uses up to three hours of measured active play at its present concurrency and CPU budget. After a change, allow time for at least two new results and ten observed seconds. Early estimates fluctuate. Idle, paused and draining tournaments contribute no projected games. Draining games still count as they finish.

Next 24 hours, 7 days, 30 days and 365 days show additional production at this pace. By midnight and By week end include games already completed in those calendar periods. Estimates assume uninterrupted play and sufficient remaining games. They do not predict future pauses or roster changes. Games per CPU-hour divides the current projected hourly pace by the currently allocated tournament threads. CPU load measures the entire PC.

## History and installation

The original game database is authoritative. Each worker rebuilds hourly totals in the background on startup, then tracks committed changes. Only the current official result of a valid game counts. Replacements move to their new finish time. Diagnostic attempts, pending or invalidated games and imported rating-only records do not add games. Deleting a tournament removes its production history. A restored backup reflects that backup's contents.

Workers share only local aggregate information. Two open copies with the same saved workspace identity count once. Pausing retains the counts. Closing a workspace removes it from the combined view until reopened. Allow a few seconds for changes to appear. A missing heartbeat expires after 45 seconds.

For the Windows x64 update, drain the tournaments, close all Engine Arena windows and back up each workspace. Run the updater against a complete 2.0.9 installation. Reopen both workspaces. No new tournaments or imports are needed.
