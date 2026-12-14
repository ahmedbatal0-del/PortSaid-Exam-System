using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

namespace PortSaid.ScannerClient;

/// <summary>
/// WIA 2.0 ADF acquisition using one IWiaTransfer.Download call and one callback stream per page.
/// This implementation still requires validation with each target scanner/driver.
/// </summary>
internal static class WiaAdfBatchAcquisition
{
    private const int WiaScannerDeviceType = 1;
    private const int WiaIpaItemCategory = 412;
    private const int WiaIpaFormat = 4106;
    private const int WiaIpsDocumentHandlingSelect = 3088;
    private const int WiaIpsPages = 3096;
    private const int WiaFrontOnly = 0x00000020;
    private const int WiaTransferMsgStatus = 1;
    private const int WiaTransferMsgEndOfTransfer = 3;
    private static readonly Guid FeederCategory = new("FE131934-F84C-42AD-8DA4-6129CDDD7288");

    /// <summary>
    /// Returns null when the operator cancels device selection. Otherwise returns exactly
    /// expectedPages PNG files, or throws and removes all partial output.
    /// </summary>
    public static IReadOnlyList<string>? Acquire(string destinationDirectory, int expectedPages, CancellationToken cancellationToken, IProgress<int>? progress = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (expectedPages is < 1 or > 500)
            throw new ArgumentOutOfRangeException(nameof(expectedPages), "عدد الصفحات يجب أن يكون من 1 إلى 500.");

        Directory.CreateDirectory(destinationDirectory);
        var createdPngFiles = new List<string>();
        var temporaryBmpFiles = new List<string>();
        object? selectDialogObject = null;
        object? deviceObject = null;
        object? itemsObject = null;
        object? feederItemObject = null;
        IWiaTransfer? transfer = null;
        WiaTransferCallback? callback = null;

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
            cancellationToken.ThrowIfCancellationRequested();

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
                    if (TryReadGuid(categoryProperty.Value, out Guid category) && category == FeederCategory)
                    {
                        feederItemObject = candidateObject;
                        candidateObject = null;
                        break;
                    }
                }
                catch (COMException)
                {
                    // Skip items whose category metadata is unavailable.
                }
                finally
                {
                    ReleaseComObject(categoryPropertyObject);
                    ReleaseComObject(propertiesObject);
                    ReleaseComObject(candidateObject);
                }
            }

            if (feederItemObject is null)
                throw new InvalidOperationException("لم يعثر البرنامج على عنصر WIA_CATEGORY_FEEDER. لن يستخدم المسطح بدلًا منه.");

            dynamic feederItem = feederItemObject;
            object? feederPropertiesObject = feederItem.Properties;
            try
            {
                dynamic feederProperties = feederPropertiesObject;
                SetWiaIntegerProperty(feederProperties, WiaIpsDocumentHandlingSelect, WiaFrontOnly);
                SetWiaIntegerProperty(feederProperties, WiaIpsPages, expectedPages);
                EnsureWiaGuidProperty(feederProperties, WiaIpaFormat, new Guid("B96B3CAB-0728-11D3-9D7B-0000F81EF32E"));
            }
            finally
            {
                ReleaseComObject(feederPropertiesObject);
            }

            // QueryInterface for IWiaTransfer on the selected WIA feeder item.
            var unknown = Marshal.GetIUnknownForObject(feederItemObject);
            try
            {
                transfer = (IWiaTransfer?)Marshal.GetTypedObjectForIUnknown(unknown, typeof(IWiaTransfer));
            }
            finally
            {
                Marshal.Release(unknown);
            }

            if (transfer is null)
                throw new InvalidOperationException("تعذر الحصول على IWiaTransfer من عنصر ADF.");

            cancellationToken.ThrowIfCancellationRequested();
            callback = new WiaTransferCallback(destinationDirectory, expectedPages, transfer, cancellationToken, progress);
            var transferHresult = transfer.Download(0, callback);
            if (callback.CancelFailureHresult != 0)
                throw new COMException(
                    $"فشل طلب إلغاء نقل WIA. HRESULT: 0x{unchecked((uint)callback.CancelFailureHresult):X8}.",
                    callback.CancelFailureHresult);
            if (transferHresult == 1 || cancellationToken.IsCancellationRequested)
                throw new OperationCanceledException("ألغى المشغل عملية مسح ADF.", cancellationToken);
            if (transferHresult != 0)
                throw new COMException(
                    $"فشل نقل WIA متعدد الصفحات. HRESULT: 0x{unchecked((uint)transferHresult):X8}.",
                    transferHresult);

            // Download has returned. Release our stream references before reopening
            // the completed BMP files for conversion.
            callback.CloseStreams();
            cancellationToken.ThrowIfCancellationRequested();

            if (!callback.TransferCompleted)
                throw new InvalidOperationException("انتهى استدعاء WIA دون إشعار نهاية النقل.");

            temporaryBmpFiles.AddRange(callback.PageFiles);
            if (temporaryBmpFiles.Count != expectedPages)
                throw new InvalidOperationException(
                    $"عدد الصفحات المستلمة ({temporaryBmpFiles.Count}) لا يطابق العدد المطلوب ({expectedPages}).");

            for (var index = 0; index < temporaryBmpFiles.Count; index++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var bmpPath = temporaryBmpFiles[index];
                var pngPath = Path.Combine(destinationDirectory, $"page-{index + 1:D4}.png");
                WiaBmpFileValidation.EnsureBmpFile(bmpPath, index + 1);
                using (var bitmap = new Bitmap(bmpPath))
                    bitmap.Save(pngPath, ImageFormat.Png);

                var info = new FileInfo(pngPath);
                if (!info.Exists || info.Length < 8)
                    throw new IOException($"لم ينتج ملف PNG صالح للصفحة {index + 1}.");

                createdPngFiles.Add(pngPath);
            }

            cancellationToken.ThrowIfCancellationRequested();
            if (createdPngFiles.Count != expectedPages)
                throw new InvalidOperationException("عدد صور PNG الناتجة لا يطابق العدد المطلوب.");

            return createdPngFiles.ToArray();
        }
        catch
        {
            foreach (var path in createdPngFiles.Concat(temporaryBmpFiles))
            {
                try { File.Delete(path); } catch (IOException) { }
            }
            if (callback is not null)
            {
                foreach (var path in callback.PageFiles)
                {
                    try { File.Delete(path); } catch (IOException) { }
                }
            }
            throw;
        }
        finally
        {
            callback?.Dispose();
            if (transfer is not null)
                ReleaseComObject(transfer);
            ReleaseComObject(feederItemObject);
            ReleaseComObject(itemsObject);
            ReleaseComObject(deviceObject);
            ReleaseComObject(selectDialogObject);
        }
    }

    private static void SetWiaIntegerProperty(dynamic properties, int propertyId, int value)
    {
        object? propertyObject = null;
        try
        {
            propertyObject = properties.Item(propertyId);
            dynamic property = propertyObject;
            property.Value = value;
        }
        catch (COMException ex)
        {
            throw new InvalidOperationException($"تعذر ضبط خاصية WIA رقم {propertyId}.", ex);
        }
        finally
        {
            ReleaseComObject(propertyObject);
        }
    }

    private static void EnsureWiaGuidProperty(dynamic properties, int propertyId, Guid expectedValue)
    {
        object? propertyObject = null;
        try
        {
            propertyObject = properties.Item(propertyId);
            dynamic property = propertyObject;
            object? rawValue = property.Value;
            Guid currentValue;
            if (!TryReadGuid(rawValue, out currentValue))
                throw new InvalidOperationException(
                    $"تعذر قراءة قيمة GUID لخاصية WIA رقم {propertyId}.");

            if (currentValue != expectedValue)
                throw new InvalidOperationException(
                    $"صيغة الصورة الحالية للماسح ليست BMP (WIA property {propertyId}). أوقف البرنامج المسح بدلًا من حفظ بيانات بصيغة غير متوقعة.");
        }
        catch (COMException ex)
        {
            throw new InvalidOperationException(
                $"تعذر التحقق من صيغة BMP في خاصية WIA رقم {propertyId}.",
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

    [ComImport]
    [Guid("C39D6942-2F4E-4D04-92FE-4EF4D3A1DE5A")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IWiaTransfer
    {
        [PreserveSig]
        int Download(int flags, [MarshalAs(UnmanagedType.Interface)] IWiaTransferCallback callback);

        [PreserveSig]
        int Upload(int flags, [MarshalAs(UnmanagedType.Interface)] IStream source,
            [MarshalAs(UnmanagedType.Interface)] IWiaTransferCallback callback);

        [PreserveSig]
        int Cancel();

        [PreserveSig]
        int EnumWIA_FORMAT_INFO(out IntPtr formatInfoEnumerator);
    }

    [ComVisible(true)]
    [Guid("27D4EAAF-28A6-4CA5-9AAB-E678168B9527")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IWiaTransferCallback
    {
        [PreserveSig]
        int TransferCallback(int flags, ref WiaTransferParams parameters);

        [PreserveSig]
        int GetNextStream(
            int flags,
            [MarshalAs(UnmanagedType.BStr)] string itemName,
            [MarshalAs(UnmanagedType.BStr)] string fullItemName,
            [MarshalAs(UnmanagedType.Interface)] out IStream? destination);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WiaTransferParams
    {
        public int Message;
        public int PercentComplete;
        public ulong TransferredBytes;
        public int ErrorStatus;
    }

    [ComVisible(true)]
    [ClassInterface(ClassInterfaceType.None)]
    private sealed class WiaTransferCallback : IWiaTransferCallback, IDisposable
    {
        private const int StgmReadWrite = 0x00000002;
        private const int StgmCreate = 0x00001000;
        private const int FileAttributeNormal = 0x00000080;
        private readonly string _destinationDirectory;
        private readonly int _expectedPages;
        private readonly IWiaTransfer _transfer;
        private readonly CancellationToken _cancellationToken;
        private readonly WiaProgressReporter _progress;
        private int _cancelIssued;
        private readonly List<IStream> _streams = [];
        private readonly List<string> _pageFiles = [];
        public WiaTransferCallback(string destinationDirectory, int expectedPages,
            IWiaTransfer transfer, CancellationToken cancellationToken, IProgress<int>? progress)
        {
            _destinationDirectory = destinationDirectory;
            _expectedPages = expectedPages;
            _transfer = transfer;
            _cancellationToken = cancellationToken;
            _progress = new WiaProgressReporter(progress);
        }

        public IReadOnlyList<string> PageFiles => _pageFiles;
        public bool TransferCompleted { get; private set; }
        public int CancelFailureHresult { get; private set; }
        public int TransferCallback(int flags, ref WiaTransferParams parameters)
        {
            if (_cancellationToken.IsCancellationRequested)
            {
                // Microsoft WIA DataCancel sample uses IWiaTransfer::Cancel from this callback.
                // The callback runs in the transfer's COM call context, avoiding a cross-apartment
                // Cancel call while Download is blocked on its STA thread.
                if (Interlocked.Exchange(ref _cancelIssued, 1) == 0)
                {
                    try
                    {
                        var cancelResult = _transfer.Cancel();
                        if (cancelResult != 0)
                        {
                            CancelFailureHresult = cancelResult;
                            return cancelResult;
                        }
                    }
                    catch (COMException ex)
                    {
                        CancelFailureHresult = ex.ErrorCode;
                        return ex.ErrorCode;
                    }
                }
                return 0; // S_OK; the device transfer has been asked to cancel.
            }

            if (parameters.Message == WiaTransferMsgStatus)
                _progress.Report(parameters.PercentComplete);
            else if (parameters.Message == WiaTransferMsgEndOfTransfer)
            {
                TransferCompleted = true;
                _progress.Report(100);
            }

            return 0; // S_OK
        }

        public int GetNextStream(int flags, string itemName, string fullItemName, out IStream? destination)
        {
            destination = null;
            if (_cancellationToken.IsCancellationRequested)
                return 1; // S_FALSE: request cancellation before opening another page stream.
            if (_pageFiles.Count >= _expectedPages)
                return unchecked((int)0x8007000E); // E_OUTOFMEMORY: reject unexpected extra page.

            // WIA percentage is per page; reset the UI before the next stream starts.
            _progress.Report(0);

            var path = Path.Combine(_destinationDirectory, $"wia-page-{_pageFiles.Count + 1:D4}.bmp");
            var hresult = SHCreateStreamOnFileEx(
                path,
                StgmCreate | StgmReadWrite,
                FileAttributeNormal,
                true,
                null,
                out var stream);

            if (hresult != 0)
                return hresult;

            destination = stream;
            _streams.Add(stream);
            _pageFiles.Add(path);
            return 0; // S_OK
        }

        public void CloseStreams()
        {
            foreach (var stream in _streams)
                ReleaseComObject(stream);
            _streams.Clear();
        }

        public void Dispose() => CloseStreams();

        [DllImport("shlwapi.dll", CharSet = CharSet.Unicode, PreserveSig = true)]
        private static extern int SHCreateStreamOnFileEx(
            string fileName,
            int mode,
            int attributes,
            [MarshalAs(UnmanagedType.Bool)] bool create,
            IStream? template,
            out IStream stream);
    }
}
