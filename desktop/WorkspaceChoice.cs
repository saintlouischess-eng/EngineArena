using System.IO;
using System.Text.Json;

namespace EngineArena;

/// <summary>
/// A startup selection is opt-in, machine-local and independent of the
/// tournament databases. An explicit --data path always takes precedence.
/// </summary>
internal static class WorkspaceChoice
{
    internal static string Root => Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "EngineArena");
    internal static string Original => Path.Combine(Root, "Data");
    internal static string Preference => Path.Combine(Root, "startup-workspace.json");

    internal static string Validate(string directory)
    {
        if (string.IsNullOrWhiteSpace(directory) || !Path.IsPathFullyQualified(directory))
            throw new InvalidDataException(L.T("Choose an existing Engine Arena workspace folder."));
        var folder = Path.TrimEndingDirectorySeparator(Path.GetFullPath(directory));
        if (File.Exists(Path.Combine(folder, ".copy-in-progress.json")))
            throw new InvalidDataException(L.T("This workspace copy is unfinished. Resume copying from the original workspace."));
        var backups = Path.Combine(folder, "backups");
        if (Directory.Exists(backups) && Directory.EnumerateFiles(backups, "recovery-*.sqlite3").Any())
            return folder; // A damaged primary file can still be recovered by the worker.
        using var db = new FileStream(Path.Combine(folder, "arena.sqlite3"), FileMode.Open, FileAccess.Read,
            FileShare.ReadWrite | FileShare.Delete);
        Span<byte> header = stackalloc byte[16];
        if (db.Read(header) != header.Length || !header.SequenceEqual("SQLite format 3\0"u8))
            throw new InvalidDataException(L.T("The selected folder does not contain a readable workspace."));
        return folder;
    }

    internal static string Read(string preference, string fallback)
    {
        if (!File.Exists(preference)) return fallback;
        using var saved = JsonDocument.Parse(File.ReadAllBytes(preference));
        if (!saved.RootElement.TryGetProperty("workspace", out var property) ||
            property.ValueKind != JsonValueKind.String)
            throw new InvalidDataException(L.T("The saved workspace selection could not be read."));
        return Validate(property.GetString() ?? "");
    }

    internal static void Save(string preference, string directory)
    {
        var workspace = Validate(directory);
        Directory.CreateDirectory(Path.GetDirectoryName(preference)!);
        var temp = preference + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(stream, new { workspace });
                stream.Flush(flushToDisk: true);
            }
            File.Move(temp, preference, true);
        }
        finally
        {
            try { File.Delete(temp); } catch (IOException) { }
        }
    }
}
