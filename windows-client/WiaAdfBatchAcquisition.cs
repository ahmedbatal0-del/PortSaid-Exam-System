using System.Runtime.InteropServices;

namespace PortSaid.ScannerClient;

/// <summary>
/// Experimental WIA 2.0 ADF acquisition. Requests one simplex page per ShowTransfer call.
/// Microsoft defines WIA_IPS_PAGES as the page count to acquire from the feeder in the scan session;
/// repeated one-page ShowTransfer calls are not guaranteed to advance consistently across all drivers.
/// Any incomplete acquisition fails the whole local batch; hardware/driver behavior must be verified.
/// </summary>
internal static class WiaAdfBatchAcquisition
{
    private const int WiaScannerDeviceType = 1;
    private const int WiaIpaItemCategory = 412;
    private const int WiaIpsDocumentHandlingSelect = 3088;
    private const int WiaIpsPages = 3096;
    private const int WiaFrontOnly = 0x00000020;
    private const string PngFormatId = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}";
    private static readonly Guid FeederCategory = new("FE131934-F84C-42AD-8DA4-6129CDDD7288");

    /// <summary>
    /// Returns null when the user cancels device selection. Otherwise returns exactly
    /// expectedPages PNG files, or throws and removes all partial output.
    /// </summary>
    public static IReadOnlyList<string>? Acquire(string destinationDirectory, int expectedPages)
    {
        if (expectedPages is < 1 or > 500)
            throw new ArgumentOutOfRangeException(nameof(expectedPages), "عدد الصفحات يجب أن يكون من 1 إلى 500.");

        Directory.CreateDirectory(destinationDirectory);
        var createdFiles = new List<string>();
        object? selectDialogObject = null;
        object? deviceObject = null;
        object? itemsObject = null;
        object? feederItemObject = null;

        try
        {
            var dialogType = Type.GetTypeFromProgID("WIA.CommonDialog")
                ?? throw new InvalidOperationException("مكوّن WIA CommonDialog غير متاح على هذا الجهاز.");
            selectDialogObject = Activator.CreateInstance(dialogType)
                ?? throw new InvalidOperationException("تعذر تهيئة نافذة اختيار الماسح.");

            dynamic selectDialog = selectDialogObject;
            deviceObject = selectDialog.ShowSelectDevice(WiaScannerDeviceType, true, false);
            if (deviceObject is null)
                return null;

            dynamic device = deviceObject;
            itemsObject = device.Items;
            dynamic items = itemsObject;
            var itemCount = (int)items.Count;

            for (var index = 1; index <= itemCount; index++)
            {
                object? candidateObject = null;
                object? propertiesObject = null;
                object? categoryPropertyObject = null;
                try
                {
                    candidateObject = items.Item(index);
                    dynamic candidate = candidateObject;
                    propertiesObject = candidate.Properties;
                    dynamic properties = propertiesObject;
                    categoryPropertyObject = properties.Item(WiaIpaItemCategory);
                    dynamic categoryProperty = categoryPropertyObject;
                    object? categoryValue = categoryProperty.Value;
                    if (TryReadGuid(categoryValue, out Guid category) && category == FeederCategory)
                    {
                        feederItemObject = candidateObject;
                        candidateObject = null; // ownership retained until transfer completes
                        break;
                    }
                }
                catch (COMException)
                {
                    // A non-feeder item or a driver without readable category metadata is skipped.
                }
                finally
                {
                    ReleaseComObject(categoryPropertyObject);
                    ReleaseComObject(propertiesObject);
                    ReleaseComObject(candidateObject);
                }
            }

            if (feederItemObject is null)
                throw new InvalidOperationException("لم يعثر البرنامج على عنصر WIA_CATEGORY_FEEDER. لن يحاول استخدام المسطح بدلًا منه.");

            dynamic feederItem = feederItemObject;
            object? feederPropertiesObject = feederItem.Properties;
            try
            {
                dynamic feederProperties = feederPropertiesObject;
                // The selected WIA item is already the FEEDER item. In WIA 2.0 this
                // property selects the side/mode; FRONT_ONLY is the WIA 2.0 front-side-only flag (0x20); the legacy FEEDER source flag is not used on this FEEDER item.
                SetWiaProperty(feederProperties, WiaIpsDocumentHandlingSelect, WiaFrontOnly);
            }
            finally
            {
                ReleaseComObject(feederPropertiesObject);
            }

            for (var pageIndex = 1; pageIndex <= expectedPages; pageIndex++)
            {
                object? transferDialogObject = null;
                object? imageObject = null;
                try
                {
                    // Request exactly one simplex page per transfer. WIA_IPS_PAGES is the
                    // maximum page count for the current WIA transfer session, not the
                    // total number of separate ShowTransfer calls made by this loop.
                    object? pagePropertiesObject = feederItem.Properties;
                    try
                    {
                        dynamic pageProperties = pagePropertiesObject;
                        SetWiaProperty(pageProperties, WiaIpsPages, 1);
                    }
                    finally
                    {
                        ReleaseComObject(pagePropertiesObject);
                    }

                    // A fresh CommonDialog per transfer avoids stale dialog state in some WIA drivers.
                    transferDialogObject = Activator.CreateInstance(dialogType)
                        ?? throw new InvalidOperationException("تعذر تهيئة عملية نقل صورة WIA.");

                    dynamic transferDialog = transferDialogObject;
                    imageObject = transferDialog.ShowTransfer(feederItem, PngFormatId, false);
                    if (imageObject is null)
                        throw new InvalidOperationException($"توقفت عملية المسح قبل اكتمال الدفعة عند الصفحة {pageIndex} من {expectedPages}.");

                    var path = Path.Combine(destinationDirectory, $"page-{pageIndex:D4}.png");
                    dynamic image = imageObject;
                    image.SaveFile(path);

                    var info = new FileInfo(path);
                    if (!info.Exists || info.Length < 8)
                        throw new IOException($"لم ينتج الماسح ملف PNG صالحًا للصفحة {pageIndex}.");

                    createdFiles.Add(path);
                }
                catch (COMException ex)
                {
                    throw new InvalidOperationException(
                        $"فشل نقل الصفحة {pageIndex} من {expectedPages}. لم تُرسل أي صفحة إلى الخادم. رمز WIA: 0x{unchecked((uint)ex.ErrorCode):X8}.",
                        ex);
                }
                finally
                {
                    ReleaseComObject(imageObject);
                    ReleaseComObject(transferDialogObject);
                }
            }

            if (createdFiles.Count != expectedPages)
                throw new InvalidOperationException("عدد الصفحات الناتجة لا يطابق العدد المطلوب؛ أُوقفت الدفعة.");

            return createdFiles.ToArray();
        }
        catch
        {
            foreach (var path in createdFiles)
            {
                try { File.Delete(path); } catch (IOException) { }
            }
            throw;
        }
        finally
        {
            ReleaseComObject(feederItemObject);
            ReleaseComObject(itemsObject);
            ReleaseComObject(deviceObject);
            ReleaseComObject(selectDialogObject);
        }
    }

    private static void SetWiaProperty(dynamic properties, int propertyId, int value)
    {
        object? propertyObject = null;
        try
        {
            propertyObject = properties.Item(propertyId);
            if (propertyObject is null)
                throw new InvalidOperationException($"برنامج تشغيل الماسح لا يعلن خاصية WIA المطلوبة رقم {propertyId}.");

            dynamic property = propertyObject;
            property.Value = value;
        }
        catch (COMException ex)
        {
            throw new InvalidOperationException(
                $"تعذر ضبط خاصية WIA رقم {propertyId}. قد لا يدعمها تعريف الماسح أو قد يرفض عدد الصفحات المحدد.",
                ex);
        }
        finally
        {
            ReleaseComObject(propertyObject);
        }
    }

    private static bool TryReadGuid(object? value, out Guid guid)
    {
        if (value is Guid parsed)
        {
            guid = parsed;
            return true;
        }
        return Guid.TryParse(Convert.ToString(value), out guid);
    }

    private static void ReleaseComObject(object? value)
    {
        if (value is not null && Marshal.IsComObject(value))
            Marshal.FinalReleaseComObject(value);
    }
}
