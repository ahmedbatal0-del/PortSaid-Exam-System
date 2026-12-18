namespace PortSaid.ScannerClient;

internal static class WiaAdfAcquisitionRunner
{
    public static Task<IReadOnlyList<string>?> AcquireAsync(
        string destinationDirectory,
        int expectedPages,
        CancellationToken cancellationToken,
        IProgress<int>? progress = null)
    {
        return StaThreadRunner.RunAsync(
            () => WiaAdfBatchAcquisition.Acquire(destinationDirectory, expectedPages, cancellationToken, progress));
    }
}
