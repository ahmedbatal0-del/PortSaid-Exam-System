using System.Runtime.InteropServices;

namespace PortSaid.ScannerClient;

internal sealed record WiaScannerInfo(
    string Name,
    string DeviceId,
    bool? HasFeeder,
    bool? HasFlatbed,
    bool? HasDuplex,
    string CapabilityNote)
{
    public string Display =>
        $"{Name} | ADF: {Format(HasFeeder)} | Flatbed: {Format(HasFlatbed)} | Duplex: {Format(HasDuplex)}";

    private static string Format(bool? value) => value switch
    {
        true => "نعم",
        false => "لا",
        null => "غير معلن"
    };
}

/// <summary>
/// Read-only WIA device discovery. Capability flags are advisory and are never
/// treated as proof that a real acquisition will succeed.
/// </summary>
internal static class WiaScannerDiscovery
{
    private const int WiaDeviceTypeScanner = 1;
    private const int WiaDipDeviceId = 2;
    private const int WiaDipDeviceName = 7;
    private const int WiaDpsDocumentHandlingCapabilities = 3086;

    // WIA scanner document-handling capability flags documented by Microsoft.
    private const int WiaDocumentHandlingFeed = 0x00000001;
    private const int WiaDocumentHandlingFlat = 0x00000002;
    private const int WiaDocumentHandlingDuplex = 0x00000004;

    public static IReadOnlyList<WiaScannerInfo> Discover()
    {
        var managerType = Type.GetTypeFromProgID("WIA.DeviceManager");
        if (managerType is null)
            throw new InvalidOperationException("مكوّن WIA DeviceManager غير متاح على هذا الجهاز.");

        object? managerObject = null;
        object? infosObject = null;
        var results = new List<WiaScannerInfo>();

        try
        {
            managerObject = Activator.CreateInstance(managerType)
                ?? throw new InvalidOperationException("تعذر تهيئة WIA DeviceManager.");

            dynamic manager = managerObject;
            infosObject = manager.DeviceInfos;
            dynamic infos = infosObject;
            var count = (int)infos.Count;

            for (var index = 1; index <= count; index++)
            {
                object? infoObject = null;
                object? deviceObject = null;
                object? infoPropertiesObject = null;
                object? idPropertyObject = null;
                object? namePropertyObject = null;
                object? devicePropertiesObject = null;
                object? capabilityPropertyObject = null;

                try
                {
                    infoObject = infos.Item(index);
                    dynamic info = infoObject;
                    if ((int)info.Type != WiaDeviceTypeScanner)
                        continue;

                    infoPropertiesObject = info.Properties;
                    dynamic infoProperties = infoPropertiesObject;
                    idPropertyObject = TryGetProperty(infoProperties, WiaDipDeviceId);
                    namePropertyObject = TryGetProperty(infoProperties, WiaDipDeviceName);

                    var deviceId = ReadPropertyValue(idPropertyObject) ?? $"WIA-SCANNER-{index}";
                    var name = ReadPropertyValue(namePropertyObject) ?? $"ماسح WIA رقم {index}";

                    bool? feeder = null;
                    bool? flatbed = null;
                    bool? duplex = null;
                    var note = "تعذر قراءة خصائص قدرات الماسح من برنامج التشغيل.";

                    try
                    {
                        deviceObject = info.Connect();
                        dynamic device = deviceObject;
                        devicePropertiesObject = device.Properties;
                        dynamic deviceProperties = devicePropertiesObject;
                        capabilityPropertyObject = TryGetProperty(
                            deviceProperties, WiaDpsDocumentHandlingCapabilities);

                        var raw = ReadPropertyValue(capabilityPropertyObject);
                        if (int.TryParse(raw, out var flags))
                        {
                            feeder = (flags & WiaDocumentHandlingFeed) != 0;
                            flatbed = (flags & WiaDocumentHandlingFlat) != 0;
                            duplex = (flags & WiaDocumentHandlingDuplex) != 0;
                            note = $"أبلغ برنامج التشغيل عن capability flags = 0x{flags:X8}.";
                        }
                    }
                    catch (COMException ex)
                    {
                        note = $"لم يمكن قراءة خصائص الجهاز: {ex.Message}";
                    }
                    catch (InvalidOperationException ex)
                    {
                        note = ex.Message;
                    }

                    results.Add(new WiaScannerInfo(name, deviceId, feeder, flatbed, duplex, note));
                }
                catch (COMException)
                {
                    // A single unavailable device must not prevent discovery of other scanners.
                }
                finally
                {
                    ReleaseComObject(capabilityPropertyObject);
                    ReleaseComObject(devicePropertiesObject);
                    ReleaseComObject(namePropertyObject);
                    ReleaseComObject(idPropertyObject);
                    ReleaseComObject(infoPropertiesObject);
                    ReleaseComObject(deviceObject);
                    ReleaseComObject(infoObject);
                }
            }
        }
        finally
        {
            ReleaseComObject(infosObject);
            ReleaseComObject(managerObject);
        }

        return results;
    }

    private static object? TryGetProperty(dynamic properties, int propertyId)
    {
        try { return properties.Item(propertyId); }
        catch (COMException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    private static string? ReadPropertyValue(object? propertyObject)
    {
        if (propertyObject is null) return null;
        try
        {
            dynamic property = propertyObject;
            var value = property.Value;
            return value?.ToString();
        }
        catch (COMException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    private static void ReleaseComObject(object? value)
    {
        if (value is not null && Marshal.IsComObject(value))
            Marshal.FinalReleaseComObject(value);
    }
}
