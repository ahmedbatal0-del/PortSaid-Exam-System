namespace PortSaid.ScannerClient;

internal static class WiaBmpFileValidation
{
    public static void EnsureBmpFile(string path, int pageNumber)
    {
        using var stream = File.OpenRead(path);
        if (stream.Length < 14)
            throw new InvalidDataException($"ملف BMP للصفحة {pageNumber} أقصر من الحد الأدنى.");

        var signature = new byte[2];
        if (stream.Read(signature, 0, signature.Length) != signature.Length ||
            signature[0] != (byte)'B' || signature[1] != (byte)'M')
            throw new InvalidDataException($"توقيع BMP غير صالح للصفحة {pageNumber}.");
    }
}
