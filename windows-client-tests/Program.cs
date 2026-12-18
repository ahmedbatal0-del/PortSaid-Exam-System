using PortSaid.ScannerClient;

await StopOnFirstFailureStopsLaterPages();
await ContinuePolicyAttemptsLaterPages();
await SuccessfulBatchHasNoFailures();
await EmptyBatchHasZeroCounts();
await CancellationStopsImmediately();
await StaRunnerUsesStaApartment();
await StaRunnerPropagatesExceptions();
BmpValidationAcceptsValidHeader();
BmpValidationRejectsShortFile();
BmpValidationRejectsWrongSignature();
ProgressReporterClampsAndDeduplicates();
WiaErrorMessagesIdentifyPaperJam();
Console.WriteLine("All scanner client policy, BMP validation, progress, WIA error mapping, and STA runner tests passed.");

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

static async Task EmptyBatchHasZeroCounts()
{
    var result = await ScanBatchUploadPolicy.ExecuteAsync(
        Array.Empty<string>(),
        (_, _) => Task.CompletedTask,
        stopOnFirstFailure: true);

    Assert(result.AcceptedCount == 0 && result.RejectedCount == 0, "Empty batch should have zero accepted and rejected items.");
    Assert(result.AttemptedCount == 0 && result.UnattemptedCount == 0, "Empty batch should have zero attempted and unattempted items.");
}

static async Task CancellationStopsImmediately()
{
    var items = new[] { "page-1", "page-2", "page-3" };
    var attempted = new List<string>();
    var cancelled = false;

    try
    {
        await ScanBatchUploadPolicy.ExecuteAsync(
            items,
            (item, _) =>
            {
                attempted.Add(item);
                return item == "page-2"
                    ? Task.FromException(new OperationCanceledException("simulated cancellation"))
                    : Task.CompletedTask;
            },
            stopOnFirstFailure: false);
    }
    catch (OperationCanceledException)
    {
        cancelled = true;
    }

    Assert(cancelled, "Cancellation must propagate to the caller.");
    Assert(attempted.SequenceEqual(new[] { "page-1", "page-2" }), "Cancellation must stop before subsequent pages.");
}

static async Task StaRunnerUsesStaApartment()
{
    var apartment = await StaThreadRunner.RunAsync(() => Thread.CurrentThread.GetApartmentState());
    Assert(apartment == ApartmentState.STA, "WIA acquisition runner must execute on a dedicated STA thread.");
}

static async Task StaRunnerPropagatesExceptions()
{
    var propagated = false;
    try
    {
        await StaThreadRunner.RunAsync<int>(() => throw new InvalidOperationException("simulated STA failure"));
    }
    catch (InvalidOperationException ex) when (ex.Message == "simulated STA failure")
    {
        propagated = true;
    }
    Assert(propagated, "STA runner must propagate worker exceptions to the caller.");
}

static void BmpValidationAcceptsValidHeader()
{
    var path = CreateTempBmp([0x42, 0x4D, 0x0E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x36, 0x00, 0x00, 0x00]);
    try { WiaBmpFileValidation.EnsureBmpFile(path, 1); }
    finally { File.Delete(path); }
}

static void BmpValidationRejectsShortFile()
{
    var path = CreateTempBmp([0x42, 0x4D, 0x00]);
    try
    {
        var rejected = false;
        try { WiaBmpFileValidation.EnsureBmpFile(path, 2); }
        catch (InvalidDataException) { rejected = true; }
        Assert(rejected, "BMP validation must reject a file shorter than the minimum header.");
    }
    finally { File.Delete(path); }
}

static void BmpValidationRejectsWrongSignature()
{
    var path = CreateTempBmp([0x50, 0x4E, 0x47, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]);
    try
    {
        var rejected = false;
        try { WiaBmpFileValidation.EnsureBmpFile(path, 3); }
        catch (InvalidDataException) { rejected = true; }
        Assert(rejected, "BMP validation must reject a non-BMP signature.");
    }
    finally { File.Delete(path); }
}

static string CreateTempBmp(byte[] bytes)
{
    var path = Path.Combine(Path.GetTempPath(), $"portsaid-bmp-test-{Guid.NewGuid():N}.bmp");
    File.WriteAllBytes(path, bytes);
    return path;
}

static void ProgressReporterClampsAndDeduplicates()
{
    var values = new List<int>();
    var reporter = new WiaProgressReporter(new InlineProgress<int>(values.Add));
    reporter.Report(-10);
    reporter.Report(0);
    reporter.Report(45);
    reporter.Report(45);
    reporter.Report(140);
    Assert(values.SequenceEqual(new[] { 0, 45, 100 }), "Progress must be clamped and duplicate percentages suppressed.");
}

static void WiaErrorMessagesIdentifyPaperJam()
{
    var ex = new System.Runtime.InteropServices.COMException("driver error", unchecked((int)0x80210002));
    var message = WiaErrorMessages.Describe(ex);
    Assert(message.Contains("انحشار ورق", StringComparison.Ordinal), "WIA paper-jam HRESULT must produce an actionable Arabic message.");
}

sealed class InlineProgress<T>(Action<T> report) : IProgress<T>
{
    public void Report(T value) => report(value);
}
