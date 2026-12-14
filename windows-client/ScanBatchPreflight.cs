using System.Security.Cryptography;

namespace PortSaid.ScannerClient;

internal sealed record PreparedScanImage(
    string Path,
    string MediaType,
    string Sha256,
    long Length);

/// <summary>
/// Validates an entire selected batch before the first upload, preventing avoidable
/// partial intake caused by a later invalid file or duplicate image content.
/// </summary>
internal static class ScanBatchPreflight
{
    private const long DefaultMaxBytes = 10L * 1024 * 1024;

    public static IReadOnlyList<PreparedScanImage> Prepare(
        IEnumerable<string> paths,
        long maxBytes = DefaultMaxBytes)
    {
        ArgumentNullException.ThrowIfNull(paths);
        if (maxBytes < 8)
            throw new ArgumentOutOfRangeException(nameof(maxBytes));

        var prepared = new List<PreparedScanImage>();
        var hashes = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var path in paths)
        {
            if (string.IsNullOrWhiteSpace(path))
                throw new InvalidDataException("يوجد مسار ملف فارغ ضمن الدفعة.");

            var info = new FileInfo(path);
            if (!info.Exists)
                throw new FileNotFoundException("ملف الصورة غير موجود.", path);
            if (info.Length < 8)
                throw new InvalidDataException($"ملف الصورة أصغر من الحد الأدنى أو تالف: {info.Name}");
            if (info.Length > maxBytes)
                throw new InvalidDataException($"حجم الصورة يتجاوز الحد الآمن ({maxBytes / 1024 / 1024} MiB): {info.Name}");

            Span<byte> header = stackalloc byte[8];
            string hash;
            using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                try
                {
                    stream.ReadExactly(header);
                }
                catch (EndOfStreamException)
                {
                    throw new InvalidDataException($"ترويسة الصورة غير مكتملة: {info.Name}");
                }

                stream.Position = 0;
                hash = Convert.ToHexString(SHA256.HashData(stream));
            }

            var extension = info.Extension;
            var isPng = header.SequenceEqual(new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A });
            var isJpeg = header[0] == 0xFF && header[1] == 0xD8 && header[2] == 0xFF;

            var mediaType = isPng && extension.Equals(".png", StringComparison.OrdinalIgnoreCase)
                ? "image/png"
                : isJpeg && (extension.Equals(".jpg", StringComparison.OrdinalIgnoreCase)
                    || extension.Equals(".jpeg", StringComparison.OrdinalIgnoreCase))
                    ? "image/jpeg"
                    : null;

            if (mediaType is null)
                throw new InvalidDataException($"صيغة الصورة الفعلية لا تطابق امتداد الملف. المسموح PNG أو JPEG فقط: {info.Name}");

            if (!hashes.Add(hash))
                throw new InvalidDataException($"توجد صورة مكررة المحتوى داخل الدفعة: {info.Name}");

            prepared.Add(new PreparedScanImage(info.FullName, mediaType, hash, info.Length));
        }

        if (prepared.Count == 0)
            throw new InvalidDataException("لا توجد صور صالحة للإرسال.");

        return prepared;
    }
}
