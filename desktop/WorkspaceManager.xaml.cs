using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace EngineArena;

/// <summary>
/// Pre-launch workspace selection and offline conversion. Reading the file
/// sizes does not start the worker or open the original SQLite file for write.
/// </summary>
public partial class WorkspaceManager : Window
{
    private readonly string stopRequest = Path.Combine(Path.GetTempPath(), "ArenaCopy-" + Guid.NewGuid().ToString("N") + ".stop");
    private bool copying, closeOnStop, requested;
    private long sourceBytes;
    private string? completed;
    private int selection;
    private readonly Stopwatch elapsed = new();
    private readonly System.Windows.Threading.DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private string counts = "";

    internal static ImageSource Badge()
    {
        var uri = new Uri("pack://application:,,,/assets/engine-arena.ico", UriKind.Absolute);
        var decoder = new System.Windows.Media.Imaging.IconBitmapDecoder(uri,
            System.Windows.Media.Imaging.BitmapCreateOptions.PreservePixelFormat, System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
        return decoder.Frames.MaxBy(frame => frame.PixelWidth)!;
    }

    public WorkspaceManager()
    {
        InitializeComponent();
        Mark.Source = Badge();
        Width = Math.Min(Width, SystemParameters.WorkArea.Width - 20);
        Height = Math.Min(Height, SystemParameters.WorkArea.Height - 18);
        L.LoadFromArguments();
        Title = "Engine Arena  ·  " + L.T("Workspace manager");
        Heading.Text = L.T("Workspace manager");
        SourceLabel.Text = L.T("Original workspace");
        TargetLabel.Text = L.T("New workspace folder");
        Original.Content = L.T("Default folder");
        Browse.Content = L.T("Browse…");
        CopyHeading.Text = L.T("Make a compact copy");
        CopyHint.Text = L.T("Close the original workspace first. Your games, ratings and diagnostics stay intact. You can pause and resume using the same destination.");
        ParentFolder.Content = L.T("Choose parent folder");
        Copy.Content = L.T("Create or resume copy");
        OpenSource.Content = L.T("Open workspace");
        OpenCopy.Content = L.T("Open copy");
        Fresh.Content = L.T("Start in an empty folder");
        CloseManager.Content = L.T("Close");
        Pause.Content = L.T("Stop at checkpoint");
        timer.Tick += (_, _) => UpdateTime();
        Closing += OnClosing;
        Loaded += async (_, _) =>
        {
            string data = WorkspaceChoice.Original;
            var args = Environment.GetCommandLineArgs();
            var index = Array.IndexOf(args, "--data");
            if (index >= 0 && index + 1 < args.Length) data = args[index + 1];
            else
            {
                try { data = WorkspaceChoice.Read(WorkspaceChoice.Preference, data); }
                catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException)
                {
                    Idle(L.T("The saved workspace selection could not be read."), e.Message, true);
                    return;
                }
            }
            await SelectFolder(data);
        };
    }

    private static string Bytes(long size)
    {
        string[] units = ["B", "KiB", "MiB", "GiB", "TiB"];
        double count = size;
        int unit = 0;
        while (count >= 1024 && unit + 1 < units.Length) { unit++; count /= 1024; }
        return count.ToString(unit == 0 ? "N0" : "N2", CultureInfo.GetCultureInfo(L.Language)) + " " + units[unit];
    }

    private static long Measure(string folder)
    {
        long total = 0;
        foreach (var file in new[] { "arena.sqlite3", "arena.sqlite3-wal", "games.pgn", "interrupted.pgn" })
        {
            var info = new FileInfo(Path.Combine(folder, file));
            if (info.Exists) total += info.Length;
        }
        var records = new DirectoryInfo(Path.Combine(folder, "records"));
        if (records.Exists && !records.Attributes.HasFlag(FileAttributes.ReparsePoint))
            foreach (var f in records.EnumerateFiles("*.eag"))
                if (!f.Attributes.HasFlag(FileAttributes.ReparsePoint)) total += f.Length;
        return total;
    }

    private void Idle(string headline, string text, bool error = false)
    {
        Phase.Text = headline;
        Phase.Foreground = error ? new SolidColorBrush(Color.FromRgb(255, 164, 146)) : (Brush)FindResource("Accent");
        Detail.Text = text;
        Meter.Visibility = Visibility.Collapsed;
    }
    private void UpdateTime()
    {
        Detail.Text = elapsed.Elapsed.ToString(@"hh\:mm\:ss") + (string.IsNullOrEmpty(counts) ? "" : "   ·   " + counts);
    }
    private void SetBusy(bool busy)
    {
        copying = busy;
        foreach (var control in new Control[] { Browse, Original, Fresh, OpenSource, Copy, ParentFolder })
            control.IsEnabled = !busy;
        Destination.IsReadOnly = busy;
        Pause.IsEnabled = busy;
        Pause.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
        CloseManager.IsEnabled = !busy;
        if (busy)
        {
            requested = false;
            completed = null;
            counts = "";
            Meter.IsIndeterminate = true;
            Meter.Visibility = Visibility.Visible;
            OpenCopy.Visibility = Visibility.Collapsed;
            elapsed.Restart();
            UpdateTime();
            timer.Start();
        }
        else { timer.Stop(); elapsed.Stop(); }
    }
    private async Task SelectFolder(string folder)
    {
        int id = ++selection;
        completed = null;
        Copy.Visibility = Visibility.Visible;
        OpenCopy.Visibility = Visibility.Collapsed;
        Copy.IsEnabled = OpenSource.IsEnabled = false;
        SourceSummary.Text = "";
        sourceBytes = 0;
        Destination.Text = "";
        try
        {
            SourcePath.Text = Path.TrimEndingDirectorySeparator(Path.GetFullPath(folder));
            SourcePath.ToolTip = SourcePath.Text;
            SourcePath.ScrollToEnd();
            var selected = SourcePath.Text;
            var value = await Task.Run(() =>
            {
                WorkspaceChoice.Validate(selected);
                return Measure(selected);
            });
            if (id != selection) return;
            sourceBytes = value;
            SourceSummary.Text = L.T("Database, game history and PGNs") + "   ·   " + Bytes(value);
            var destination = selected + "-Compact";
            Destination.Text = destination;
            OpenSource.IsEnabled = true;
            Copy.IsEnabled = File.Exists(Path.Combine(selected, "arena.sqlite3"));
            if (File.Exists(Path.Combine(destination, "copy-report.json")))
            {
                Idle(L.T("A copy already exists."), L.T("Choose a new folder to make another copy, or browse to the existing workspace."));
                return;
            }
            Idle(L.T("Your original stays in place."), L.T("Open the new folder with Engine Arena 2 or later. External PGN destinations must be reconnected in the copy."));
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        {
            if (id != selection) return;
            Idle(L.T("Choose an existing Engine Arena workspace folder."), L.T("To begin a separate rating list, start in an empty folder."), true);
        }
    }
    private void DestinationChanged(object sender, TextChangedEventArgs args)
    {
        if (!IsInitialized || TargetInfo == null || copying) return;
        completed = null;
        Copy.Visibility = Visibility.Visible;
        OpenCopy.Visibility = Visibility.Collapsed;
        var target = Destination.Text.Trim();
        Destination.ToolTip = target;
        if (string.IsNullOrWhiteSpace(target)) { TargetInfo.Text = ""; return; }
        TargetInfo.Text = L.F($"Allow about {Bytes((long)(sourceBytes * 2.35) + 536870912)} of temporary free space. Actual needs depend on the saved games and may differ.");
        try
        {
            var drive = Path.GetPathRoot(target);
            if (drive?.Length == 3 && new DriveInfo(drive) is { DriveType: DriveType.Fixed, IsReady: true } info)
                TargetInfo.Text += "   ·   " + L.T("Free drive space") + "   " + Bytes(info.AvailableFreeSpace);
        }
        catch (Exception e) when (e is IOException or ArgumentException or UnauthorizedAccessException) { }
    }
    private string? Pick(string title)
    {
        var dialog = new OpenFolderDialog { Title = title, Multiselect = false };
        var start = Path.GetDirectoryName(SourcePath.Text);
        if (start is not null && Directory.Exists(start)) dialog.InitialDirectory = start;
        return dialog.ShowDialog(this) == true ? dialog.FolderName : null;
    }
    private async void BrowseClick(object sender, RoutedEventArgs args)
    {
        if (Pick(L.T("Open workspace")) is string folder) await SelectFolder(folder);
    }
    private void BrowseParentClick(object sender, RoutedEventArgs args)
    {
        if (Pick(L.T("Choose parent folder")) is not string folder) return;
        var name = Path.GetFileName(Path.TrimEndingDirectorySeparator(Destination.Text.Trim()));
        Destination.Text = Path.Combine(folder, string.IsNullOrWhiteSpace(name) ? "EngineArena-Compact" : name);
    }
    private async void OriginalClick(object sender, RoutedEventArgs args) => await SelectFolder(WorkspaceChoice.Original);
    private void OpenSourceClick(object sender, RoutedEventArgs args) => Launch(SourcePath.Text);
    private void OpenCopyClick(object sender, RoutedEventArgs args) { if (completed != null) Launch(completed); }
    private void CloseClick(object sender, RoutedEventArgs args) => Close();
    private void FreshClick(object sender, RoutedEventArgs args)
    {
        if (Pick(L.T("Start in an empty folder")) is string empty) Launch(empty, true);
    }
    private void Launch(string folder, bool fresh = false)
    {
        try
        {
            if (!fresh) folder = WorkspaceChoice.Validate(folder);
            else if (!Directory.Exists(folder) || Directory.EnumerateFileSystemEntries(folder).Any())
                throw new InvalidDataException(L.T("Choose an empty folder to keep the new workspace separate."));
            var start = new ProcessStartInfo(Path.Combine(AppContext.BaseDirectory, "EngineArena.exe"))
                { UseShellExecute = false, WorkingDirectory = AppContext.BaseDirectory };
            start.ArgumentList.Add("--data");
            start.ArgumentList.Add(folder);
            if (Process.Start(start) is not { } next) throw new IOException(L.T("Engine Arena executable not found."));
            next.Dispose();
            Close();
        }
        catch (Exception e) { Idle(L.T("Operation stopped"), e.Message, true); }
    }

    private void OnClosing(object? sender, CancelEventArgs e)
    {
        if (!copying) return;
        e.Cancel = true;
        closeOnStop = true;
        StopCopy();
    }
    private void PauseClick(object sender, RoutedEventArgs args) => StopCopy();
    private void StopCopy()
    {
        if (!copying || requested) return;
        try
        {
            using (File.Open(stopRequest, FileMode.CreateNew, FileAccess.Write, FileShare.Read)) { }
            Pause.IsEnabled = false;
            requested = true;
            Phase.Text = L.T("Finishing the current checkpoint…");
        }
        catch (Exception e) { Phase.Text = e.Message; closeOnStop = false; }
    }

    private async void CopyClick(object sender, RoutedEventArgs args)
    {
        if (copying) return;
        var dest = Destination.Text.Trim();
        if (string.IsNullOrWhiteSpace(dest) || !Path.IsPathFullyQualified(dest) || Directory.Exists(dest) || File.Exists(dest))
        {
            Idle(L.T("Select a new destination folder."), L.T("Choose a new folder outside this workspace. To resume an interrupted copy, use the same destination."), true);
            return;
        }
        SetBusy(true);
        Phase.Text = L.T("Preparing workspace");
        Phase.Foreground = (Brush)FindResource("Accent");
        try
        {
            var exe = Path.Combine(AppContext.BaseDirectory, "worker", "ArenaWorker.exe");
            var start = new ProcessStartInfo(exe)
            {
                WorkingDirectory = AppContext.BaseDirectory, UseShellExecute = false,
                RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            start.Environment["PYTHONUTF8"] = "1";
            start.ArgumentList.Add("--data"); start.ArgumentList.Add(SourcePath.Text);
            start.ArgumentList.Add("--compact-copy"); start.ArgumentList.Add(dest);
            start.ArgumentList.Add("--copy-workers");
            start.ArgumentList.Add(Math.Clamp(Environment.ProcessorCount / 4, 1, 8).ToString(CultureInfo.InvariantCulture));
            start.ArgumentList.Add("--copy-stop-file"); start.ArgumentList.Add(stopRequest);
            using var worker = Process.Start(start) ?? throw new IOException(L.T("Engine Arena executable not found."));
            Task<string> errors = worker.StandardError.ReadToEndAsync();
            string error = "";
            while (await worker.StandardOutput.ReadLineAsync() is string line)
            {
                if (requested) continue;
                try
                {
                    using var doc = JsonDocument.Parse(line);
                    var data = doc.RootElement;
                    if (data.TryGetProperty("error", out var err)) { error = err.GetString() ?? ""; continue; }
                    if (data.TryGetProperty("phase", out var phase)) Phase.Text = L.T(phase.GetString() ?? "");
                    if (data.TryGetProperty("percent", out var pct) && pct.ValueKind == JsonValueKind.Number && pct.TryGetDouble(out var value))
                    {
                        Meter.IsIndeterminate = false; Meter.Value = Math.Clamp(value, 0, 100);
                    }
                    else Meter.IsIndeterminate = true;
                    counts = data.TryGetProperty("attempts", out var total) && data.TryGetProperty("copied", out var copied)
                        ? L.F($"{copied.GetInt64().ToString("N0")} of {total.GetInt64().ToString("N0")} attempts") : "";
                    UpdateTime();
                }
                catch (Exception e) when (e is JsonException or InvalidOperationException or FormatException) { }
            }
            await worker.WaitForExitAsync();
            var reason = (await errors).Trim().Split('\n').LastOrDefault() ?? "";
            if (worker.ExitCode == 3 && requested)
            {
                Idle(L.T("Copy paused"), L.T("Choose the same destination to resume. The original is unchanged."));
            }
            else if (worker.ExitCode != 0)
            {
                Idle(L.T("Operation stopped"), string.IsNullOrEmpty(error) ? reason : L.T(error), true);
            }
            else
            {
                var path = WorkspaceChoice.Validate(dest);
                using var report = JsonDocument.Parse(await File.ReadAllBytesAsync(Path.Combine(path, "copy-report.json")));
                var r = report.RootElement;
                var original = r.GetProperty("original_bytes").GetInt64();
                var packed = r.GetProperty("database_bytes").GetInt64() + r.GetProperty("records_bytes").GetInt64();
                var count = r.GetProperty("counts").GetProperty("attempts").GetInt64();
                completed = path;
                Copy.Visibility = Visibility.Collapsed;
                OpenCopy.Visibility = Visibility.Visible;
                var note = r.GetProperty("external_outputs_disconnected").GetBoolean()
                    ? "   ·   " + L.T("External PGN output is disconnected in the copy.") : "";
                Idle(L.T("Compact copy ready"), L.F($"{count.ToString("N0")} attempts") + $"   ·   {Bytes(original)}  →  {Bytes(packed)}" + note);
            }
        }
        catch (Exception e) { Idle(L.T("Operation stopped"), e.Message, true); }
        finally
        {
            SetBusy(false);
            if (requested) try { File.Delete(stopRequest); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            if (closeOnStop) Close();
        }
    }
}
