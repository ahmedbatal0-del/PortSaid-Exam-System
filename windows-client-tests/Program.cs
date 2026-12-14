using PortSaid.ScannerClient;

await StopOnFirstFailureStopsLaterPages();
await ContinuePolicyAttemptsLaterPages();
await SuccessfulBatchHasNoFailures();
Console.WriteLine("All ScanBatchUploadPolicy tests passed.");

static async Task StopOnFirstFailureStopsLaterPages()
{
    var items = new[] { "page-1", "page-2", "page-3", "page-4" };
    var attempted = new List<string>();

    var result = await ScanBatchUploadPolicy.ExecuteAsync(
        items,
        (item, _) =>
        {
            attempted.Add(item);
            return item == "page-2"
                ? Task.FromException(new InvalidOperationException("simulated upload failure"))
                : Task.CompletedTask;
        },
        stopOnFirstFailure: true);

    Assert(attempted.SequenceEqual(new[] { "page-1", "page-2" }), "ADF must stop after the first failed page.");
    Assert(result.AcceptedCount == 1, "ADF accepted count should be one.");
    Assert(result.RejectedCount == 1, "ADF rejected count should be one.");
    Assert(result.AttemptedCount == 2, "ADF attempted count should be two.");
    Assert(result.UnattemptedCount == 2, "ADF should leave two later pages unattempted.");
    Assert(result.Failures[0].Index == 1 && result.Failures[0].Item == "page-2", "Failure should identify the failed page.");
}

static async Task ContinuePolicyAttemptsLaterPages()
{
    var items = new[] { "image-1", "image-2", "image-3" };
    var attempted = new List<string>();

    var result = await ScanBatchUploadPolicy.ExecuteAsync(
        items,
        (item, _) =>
        {
            attempted.Add(item);
            return item == "image-2"
                ? Task.FromException(new InvalidOperationException("simulated upload failure"))
                : Task.CompletedTask;
        },
        stopOnFirstFailure: false);

    Assert(attempted.SequenceEqual(items), "Ordinary image upload must continue after a failed image.");
    Assert(result.AcceptedCount == 2 && result.RejectedCount == 1, "Continue policy counts are incorrect.");
    Assert(result.AttemptedCount == 3 && result.UnattemptedCount == 0, "Continue policy should attempt every image.");
}

static async Task SuccessfulBatchHasNoFailures()
{
    var items = new[] { 1, 2, 3 };
    var result = await ScanBatchUploadPolicy.ExecuteAsync(
        items,
        (_, _) => Task.CompletedTask,
        stopOnFirstFailure: true);

    Assert(result.AcceptedCount == 3 && result.RejectedCount == 0, "Successful batch counts are incorrect.");
    Assert(result.AttemptedCount == 3 && result.UnattemptedCount == 0, "Successful batch should attempt every item.");
}

static void Assert(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}
