namespace PortSaid.ScannerClient;

/// <summary>
/// Normalizes WIA page progress and suppresses duplicate updates before forwarding
/// them to an IProgress implementation (typically captured by the WinForms UI thread).
/// </summary>
internal sealed class WiaProgressReporter
{
    private readonly IProgress<int>? _progress;
    private int _lastReported = -1;

    public WiaProgressReporter(IProgress<int>? progress) => _progress = progress;

    public void Report(int percent)
    {
        var normalized = Math.Clamp(percent, 0, 100);
        if (Interlocked.Exchange(ref _lastReported, normalized) != normalized)
            _progress?.Report(normalized);
    }
}
