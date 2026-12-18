using System.Runtime.InteropServices;

namespace PortSaid.ScannerClient;

/// <summary>
/// Converts documented WIA HRESULT values into operator-facing Arabic guidance.
/// Unknown driver errors retain their original message and HRESULT.
/// </summary>
internal static class WiaErrorMessages
{
    public static string Describe(Exception exception)
    {
        ArgumentNullException.ThrowIfNull(exception);
        var comException = FindComException(exception);
        if (comException is null)
            return exception.Message;

        var code = unchecked((uint)comException.ErrorCode);
        var guidance = code switch
        {
            0x80210002 => "اكتشف تعريف الماسح انحشار ورق في وحدة التغذية ADF. أوقف المحاولة، وافصل التغذية وفق دليل الجهاز، وأزل الورق العالق ثم افحص مسار الورق قبل إعادة المسح.",
            0x80210003 => "وحدة التغذية ADF فارغة أو لم تلتقط ورقة. أعد ترتيب الأوراق وتحقق من وضعها في وحدة التغذية.",
            0x80210004 => "أبلغ الماسح عن مشكلة في تغذية الورق. افحص الأدراج والورق والحساسات وفق تعليمات الشركة المصنعة.",
            0x80210005 => "الماسح غير متصل أو غير متاح. تحقق من الطاقة والاتصال وحالة الجهاز.",
            0x80210006 => "الماسح مشغول بتطبيق أو مهمة أخرى. أغلق البرامج التي تستخدمه ثم أعد المحاولة.",
            0x8021000A => "تعذر الاتصال بالماسح. تحقق من الكابل والطاقة وتعريف WIA.",
            0x8021000D => "الماسح مقفل بواسطة مهمة أخرى. انتظر انتهاء المهمة أو أغلق التطبيق الذي يستخدم الجهاز.",
            0x80210016 => "غطاء الماسح مفتوح. أغلقه بإحكام ثم أعد المحاولة.",
            0x80210020 => "اكتشف الماسح تغذية أكثر من ورقة معًا (Multi-feed). افصل الأوراق وأعد ترتيبها قبل الاستئناف.",
            _ => null
        };

        return guidance is null
            ? $"{exception.Message} (WIA HRESULT: 0x{code:X8})"
            : $"{guidance}\nرمز WIA: 0x{code:X8}";
    }

    private static COMException? FindComException(Exception exception)
    {
        for (Exception? current = exception; current is not null; current = current.InnerException)
            if (current is COMException comException)
                return comException;
        return null;
    }
}
