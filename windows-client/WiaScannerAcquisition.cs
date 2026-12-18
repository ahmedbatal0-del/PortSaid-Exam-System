using System.Runtime.InteropServices;

namespace PortSaid.ScannerClient;

/// <summary>
/// Windows Image Acquisition adapter for the standard single-page acquisition dialog.
/// This adapter does not claim ADF, duplex, DPI, color-mode, or TWAIN support.
/// </summary>
internal sealed class WiaScannerAcquisition : IScannerAcquisition
{
    private const string PngFormatId = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}";

    public string DisplayName => "Windows Image Acquisition (WIA)";

    public bool TryAcquireSinglePage(string destinationPath)
    {
        if (string.IsNullOrWhiteSpace(destinationPath))
            throw new ArgumentException("يجب تحديد مسار حفظ الصورة.", nameof(destinationPath));

        var dialogType = Type.GetTypeFromProgID("WIA.CommonDialog");
        if (dialogType is null)
            throw new InvalidOperationException("مكوّن Windows Image Acquisition (WIA) غير متاح على هذا الجهاز.");

        object? dialogObject = null;
        object? imageObject = null;
        try
        {
            dialogObject = Activator.CreateInstance(dialogType)
                ?? throw new InvalidOperationException("تعذر تهيئة واجهة WIA.");

            dynamic dialog = dialogObject;
            imageObject = dialog.ShowAcquireImage(
                1, 1, 0, PngFormatId, true, true, false);

            if (imageObject is null)
                return false;

            dynamic image = imageObject;
            image.SaveFile(destinationPath);

            var info = new FileInfo(destinationPath);
            if (!info.Exists || info.Length == 0)
                throw new IOException("لم ينتج الماسح ملف صورة صالحًا.");

            return true;
        }
        finally
        {
            ReleaseComObject(imageObject);
            ReleaseComObject(dialogObject);
        }
    }

    private static void ReleaseComObject(object? value)
    {
        if (value is not null && Marshal.IsComObject(value))
            Marshal.FinalReleaseComObject(value);
    }
}
