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
WiaErrorMessagesIdentifyEmptyFeeder();
WiaErrorMessagesIdentifyBusyDevice();
WiaErrorMessagesPreserveUnknownHResult();
WiaErrorMessagesFindNestedComException();
PreflightAcceptsValidPngAndJpeg();
PreflightRejectsDuplicateContent();
PreflightRejectsExtensionMismatch();
PreflightRejectsOversizedFile();
PreflightRejectsMissingFile();
Console.WriteLine("All scanner client policy, preflight, BMP validation, progress, WIA error mapping, and STA runner tests passed.");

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

static void WiaErrorMessagesIdentifyEmptyFeeder()
{
    var ex = new System.Runtime.InteropServices.COMException("driver error", unchecked((int)0x80210003));
    var message = WiaErrorMessages.Describe(ex);
    Assert(message.Contains("وحدة التغذية ADF فارغة", StringComparison.Ordinal),
        "WIA empty-feeder HRESULT must produce actionable Arabic guidance.");
}

static void WiaErrorMessagesIdentifyBusyDevice()
{
    var ex = new System.Runtime.InteropServices.COMException("driver error", unchecked((int)0x80210006));
    var message = WiaErrorMessages.Describe(ex);
    Assert(message.Contains("الماسح مشغول", StringComparison.Ordinal),
        "WIA busy-device HRESULT must produce actionable Arabic guidance.");
}

static void WiaErrorMessagesPreserveUnknownHResult()
{
    var ex = new System.Runtime.InteropServices.COMException("unknown driver error", unchecked((int)0x81234567));
    var message = WiaErrorMessages.Describe(ex);
    Assert(message.Contains("unknown driver error", StringComparison.Ordinal)
        && message.Contains("0x81234567", StringComparison.Ordinal),
        "Unknown WIA HRESULT must retain the original message and hexadecimal code.");
}

static void WiaErrorMessagesFindNestedComException()
{
    var com = new System.Runtime.InteropServices.COMException("driver error", unchecked((int)0x80210005));
    var ex = new InvalidOperationException("acquisition failed", com);
    var message = WiaErrorMessages.Describe(ex);
    Assert(message.Contains("الماسح غير متصل", StringComparison.Ordinal),
        "WIA mapping must find COM exceptions nested inside wrapper exceptions.");
}



static void PreflightAcceptsValidPngAndJpeg()
{
    var png = CreateTempImage(".png", [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x01]);
    var jpg = CreateTempImage(".jpg", [0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46]);
    try
    {
        var prepared = ScanBatchPreflight.Prepare([png, jpg]);
        Assert(prepared.Count == 2, "Preflight should accept one valid PNG and one valid JPEG.");
        Assert(prepared[0].MediaType == "image/png" && prepared[1].MediaType == "image/jpeg",
            "Preflight should assign the correct media types.");
        Assert(prepared.All(x => x.Sha256.Length == 64 && x.Length > 0),
            "Preflight should calculate SHA-256 and file lengths.");
    }
    finally { File.Delete(png); File.Delete(jpg); }
}

static void PreflightRejectsDuplicateContent()
{
    var first = CreateTempImage(".png", [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x01]);
    var second = CreateTempImage(".png", [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x01]);
    try
    {
        var rejected = false;
        try { ScanBatchPreflight.Prepare([first, second]); }
        catch (InvalidDataException ex) when (ex.Message.Contains("مكررة", StringComparison.Ordinal)) { rejected = true; }
        Assert(rejected, "Preflight must reject duplicate image content before upload.");
    }
    finally { File.Delete(first); File.Delete(second); }
}

static void PreflightRejectsExtensionMismatch()
{
    var path = CreateTempImage(".png", [0xFF, 0xD8, 0xFF, 0x01, 0x02]);
    try
    {
        var rejected = false;
        try { ScanBatchPreflight.Prepare([path]); }
        catch (InvalidDataException) { rejected = true; }
        Assert(rejected, "Preflight must reject an image whose signature does not match its extension.");
    }
    finally { File.Delete(path); }
}

static void PreflightRejectsOversizedFile()
{
    var path = CreateTempImage(".png", [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x01]);
    try
    {
        var rejected = false;
        try { ScanBatchPreflight.Prepare([path], maxBytes: 8); }
        catch (InvalidDataException) { rejected = true; }
        Assert(rejected, "Preflight must reject files larger than the configured limit.");
    }
    finally { File.Delete(path); }
}

static void PreflightRejectsMissingFile()
{
    var path = Path.Combine(Path.GetTempPath(), $"missing-{Guid.NewGuid():N}.png");
    var rejected = false;
    try { ScanBatchPreflight.Prepare([path]); }
    catch (FileNotFoundException) { rejected = true; }
    Assert(rejected, "Preflight must reject missing files before upload.");
}

static string CreateTempImage(string extension, byte[] bytes)
{
    var path = Path.Combine(Path.GetTempPath(), $"portsaid-preflight-{Guid.NewGuid():N}{extension}");
    File.WriteAllBytes(path, bytes);
    return path;
}

sealed class InlineProgress<T>(Action<T> report) : IProgress<T>
{
    public void Report(T value) => report(value);
}
