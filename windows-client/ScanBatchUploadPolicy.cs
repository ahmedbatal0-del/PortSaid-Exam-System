namespace PortSaid.ScannerClient;

internal sealed record ScanBatchUploadFailure<T>(int Index, T Item, Exception Error);

internal sealed record ScanBatchUploadResult<T>(
    int AcceptedCount,
    IReadOnlyList<ScanBatchUploadFailure<T>> Failures,
    int AttemptedCount,
    int UnattemptedCount)
{
    public int RejectedCount => Failures.Count;
}

/// <summary>
/// Executes a preflighted upload batch in order and makes the stop/continue policy explicit.
/// A failed item is recorded; already accepted server-side items are never rolled back here.
/// </summary>
internal static class ScanBatchUploadPolicy
{
    public static async Task<ScanBatchUploadResult<T>> ExecuteAsync<T>(
        IReadOnlyList<T> items,
        Func<T, int, Task> upload,
        bool stopOnFirstFailure)
    {
        ArgumentNullException.ThrowIfNull(items);
        ArgumentNullException.ThrowIfNull(upload);

        var accepted = 0;
        var attempted = 0;
        var failures = new List<ScanBatchUploadFailure<T>>();

        for (var index = 0; index < items.Count; index++)
        {
            attempted++;
            try
            {
                await upload(items[index], index);
                accepted++;
            }
            catch (OperationCanceledException)
            {
                // Cancellation is not a rejected page; stop immediately and preserve cancellation semantics.
                throw;
            }
            catch (Exception ex)
            {
                failures.Add(new ScanBatchUploadFailure<T>(index, items[index], ex));
                if (stopOnFirstFailure)
                    break;
            }
        }

        return new ScanBatchUploadResult<T>(
            accepted,
            failures,
            attempted,
            items.Count - attempted);
    }
}
