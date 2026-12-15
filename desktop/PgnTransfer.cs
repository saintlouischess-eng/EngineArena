using System.Diagnostics;
using System.IO;

namespace EngineArena;

/// <summary>Write the complete response to a sibling file before replacing the target.
/// The cancellation and progress hooks are per download. Never hold a PGN in the UI heap.</summary>
internal static class PgnTransfer
{
    internal static bool Reserved(string workspace, string destination)
    {
        if (string.IsNullOrWhiteSpace(workspace)) return false;
        var local = Path.GetRelativePath(workspace, destination).Replace('\\', '/');
        if (local.StartsWith("../", StringComparison.Ordinal) || Path.IsPathRooted(local)) return false;
        var top = local.Split('/', 2)[0].TrimEnd('.', ' ').ToLowerInvariant();
        return top is "records" or "backups" or "pieces" or "playerarena" or "games.pgn"
            or "interrupted.pgn" or "writer.lock" or "webview2" or "deletions.sqlite3"
            or "clean-shutdown.json" or "worker-ready.json"
            || top.StartsWith("arena.sqlite3", StringComparison.Ordinal)
            || top.EndsWith(".rebuild", StringComparison.Ordinal);
    }

    internal static async Task SaveAsync(Stream input, string destination, Action<long> progress, CancellationToken cancel)
    {
        string temporary = Path.Combine(Path.GetDirectoryName(destination)!, $".ea-pgn-{Guid.NewGuid():N}.tmp");
        bool created = false;
        try
        {
            await using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write,
                FileShare.None, 128 * 1024, FileOptions.Asynchronous | FileOptions.SequentialScan))
            {
                created = true;
                var buffer = new byte[128 * 1024];
                var timer = Stopwatch.StartNew();
                long total = 0;
                progress(0);
                while (true)
                {
                    int read = await input.ReadAsync(buffer.AsMemory(), cancel).ConfigureAwait(false);
                    if (read == 0) break;
                    await output.WriteAsync(buffer.AsMemory(0, read), cancel).ConfigureAwait(false);
                    total += read;
                    if (timer.ElapsedMilliseconds >= 500)
                    {
                        progress(total);
                        timer.Restart();
                    }
                }
                await output.FlushAsync(cancel).ConfigureAwait(false);
                output.Flush(flushToDisk: true);
                progress(total);
            }
            cancel.ThrowIfCancellationRequested();
            File.Move(temporary, destination, true);
            created = false;
        }
        finally
        {
            if (created) try { File.Delete(temporary); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }
}
