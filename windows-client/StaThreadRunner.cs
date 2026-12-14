namespace PortSaid.ScannerClient;

/// <summary>
/// Runs COM scanner acquisition on a dedicated STA thread. The WIA device, item,
/// transfer interface and callback are all created and used inside that apartment.
/// </summary>
internal static class StaThreadRunner
{
    public static Task<T> RunAsync<T>(Func<T> operation, string threadName = "PortSaid WIA acquisition")
    {
        ArgumentNullException.ThrowIfNull(operation);
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("WIA STA acquisition is supported only on Windows.");
        var completion = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            try
            {
                completion.TrySetResult(operation());
            }
            catch (Exception ex)
            {
                completion.TrySetException(ex);
            }
        })
        {
            IsBackground = true,
            Name = threadName
        };

        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return completion.Task;
    }
}

internal static class WiaAdfAcquisitionRunner
{
    public static Task<IReadOnlyList<string>?> AcquireAsync(
        string destinationDirectory,
        int expectedPages,
        CancellationToken cancellationToken)
    {
        return StaThreadRunner.RunAsync(
            () => WiaAdfBatchAcquisition.Acquire(destinationDirectory, expectedPages, cancellationToken));
    }
}
