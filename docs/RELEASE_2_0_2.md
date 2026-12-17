# Engine Arena 2.0.2

## More reliable live Elo estimates

During a tournament, some ratings could briefly disappear even though Engine Arena had recorded the games correctly. A floating-point rounding error near the end of the calculation could cause the rating solver to reject an improvement. This update evaluates small rating changes more accurately. It keeps the convergence threshold, rating model, reference and opening-pair rules unchanged.

Early results can still leave a build without enough evidence for a finite rating. More completed pairs against a wider field can help. The update does not invent results, replace losses or carry ratings from one version to another.

## Updating from 2.0.1

Let active games finish using Pause & drain. Close every Engine Arena window and back up each workspace. Run the update in the existing program folder. Reopen the same workspaces and resume the tournaments. The current data format is unchanged. No game replay, rating reset or conversion is needed.
