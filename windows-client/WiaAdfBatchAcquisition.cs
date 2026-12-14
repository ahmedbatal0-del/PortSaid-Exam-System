using System.Runtime.InteropServices;

namespace PortSaid.ScannerClient;

/// <summary>
/// ADF is intentionally blocked until the client uses a single WIA 2.0 IWiaTransfer.Download
/// operation with IWiaTransferCallback.GetNextStream for each page.
/// The previous repeated ShowTransfer loop was not a valid multipage-transfer guarantee.
/// </summary>
internal static class WiaAdfBatchAcquisition
{
    public static IReadOnlyList<string>? Acquire(string destinationDirectory, int expectedPages)
    {
        if (expectedPages is < 1 or > 500)
            throw new ArgumentOutOfRangeException(nameof(expectedPages), "عدد الصفحات يجب أن يكون من 1 إلى 500.");

        throw new NotSupportedException(
            "تم إيقاف مسح ADF مؤقتًا لحين استكمال مسار WIA 2.0 متعدد الصفحات باستخدام IWiaTransfer وGetNextStream. " +
            "يمكن حاليًا مسح الأوراق ببرنامج الماسح الأصلي ثم اختيار ملفات PNG/JPEG ورفعها من العميل.");
    }
}
