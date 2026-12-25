using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace PortSaid.ScannerClient;

public sealed class MainForm : Form
{
    // Keep the file below the API's 11 MiB request-body limit, allowing room for multipart headers.
    private const long MaxScanImageBytes = 10L * 1024 * 1024;
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(120) };
    private readonly TextBox _baseUrl = new() { Text = "http://localhost:8000", Width = 260 };
    private readonly TextBox _username = new() { Width = 150 };
    private readonly TextBox _password = new() { Width = 150, UseSystemPasswordChar = true };
    private readonly Button _loginButton = new() { Text = "تسجيل الدخول", AutoSize = true };
    private readonly Button _refreshButton = new() { Text = "تحديث الامتحانات والجلسات", AutoSize = true, Enabled = false };
    private readonly ComboBox _examBox = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 390, Enabled = false };
    private readonly TextBox _scannerCode = new() { Text = "SCN-01", Width = 150 };
    private readonly ComboBox _scannerModel = new()
    {
        Width = 300,
        DropDownStyle = ComboBoxStyle.DropDown,
        AutoCompleteMode = AutoCompleteMode.SuggestAppend,
        AutoCompleteSource = AutoCompleteSource.ListItems
    };
    private readonly TextBox _sourceDevice = new() { Width = 220 };
    private readonly Button _startButton = new() { Text = "بدء جلسة المسح", AutoSize = true, Enabled = false };
    private readonly ComboBox _sessionBox = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 390, Enabled = false };
    private readonly Button _completeButton = new() { Text = "إنهاء الجلسة", AutoSize = true, Enabled = false };
    private readonly Button _uploadButton = new() { Text = "اختيار صور ممسوحة ورفعها", AutoSize = true, Enabled = false };
    private readonly Button _wiaButton = new() { Text = "مسح صورة واحدة من WIA", AutoSize = true, Enabled = false };
    private readonly Button _wiaAdfButton = new() { Text = "ADF (متوقف مؤقتًا)", AutoSize = true, Enabled = false };
    private readonly Button _cancelAdfButton = new() { Text = "إلغاء مسح ADF", AutoSize = true, Enabled = false };
    private readonly ProgressBar _adfProgress = new() { Width = 240, Minimum = 0, Maximum = 100, Value = 0, Visible = false };
    private readonly Label _adfProgressLabel = new() { AutoSize = true, Text = "جاهز", Visible = false };
    private CancellationTokenSource? _adfCancellation;
    private readonly Button _discoverScannersButton = new() { Text = "اكتشاف الماسحات وقدراتها", AutoSize = true, Enabled = false };
    private readonly Label _status = new() { AutoSize = true, Text = "غير متصل بالخادم" };
    private readonly TextBox _log = new()
    {
        Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
        Dock = DockStyle.Fill, Font = new Font("Consolas", 9), RightToLeft = RightToLeft.Yes
    };
    private readonly List<ExamOption> _exams = [];
    private readonly List<SessionOption> _sessions = [];
    private string? _token;
    private bool _busy;
    private bool _suppressExamChange;

    public MainForm()
    {
        Text = "جامعة بورسعيد | برنامج استقبال أوراق الإجابة";
        Width = 1050;
        Height = 790;
        MinimumSize = new Size(850, 650);
        StartPosition = FormStartPosition.CenterScreen;
        RightToLeft = RightToLeft.Yes;
        RightToLeftLayout = true;
        Font = new Font("Segoe UI", 10);
        _scannerModel.Items.AddRange(ScannerModelCatalog);
        _scannerModel.Text = "";

        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 6,
            Padding = new Padding(14), AutoScroll = true
        };
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        Controls.Add(root);

        root.Controls.Add(Header("برنامج المسح واستقبال أوراق الإجابة"), 0, 0);
        root.Controls.Add(BuildLoginPanel(), 0, 1);
        root.Controls.Add(BuildExamPanel(), 0, 2);
        root.Controls.Add(BuildSessionPanel(), 0, 3);
        root.Controls.Add(BuildUploadPanel(), 0, 4);
        root.Controls.Add(BuildLogPanel(), 0, 5);

        _loginButton.Click += async (_, _) => await LoginAsync();
        _refreshButton.Click += async (_, _) => await RefreshAllAsync();
        _examBox.SelectedIndexChanged += async (_, _) =>
        {
            if (!_suppressExamChange && _token is not null && _examBox.SelectedItem is ExamOption)
            {
                try { await LoadSessionsAsync(); }
                catch (Exception ex) { AddLog($"تعذر تحميل الجلسات: {ex.Message}"); }
            }
            UpdateActions();
        };
        _startButton.Click += async (_, _) => await StartSessionAsync();
        _completeButton.Click += async (_, _) => await CompleteSessionAsync();
        _uploadButton.Click += async (_, _) => await UploadImagesAsync();
        _wiaButton.Click += async (_, _) => await ScanFromWiaAsync();
        _wiaAdfButton.Click += async (_, _) => await ScanAdfBatchAsync();
        _cancelAdfButton.Click += (_, _) =>
        {
            if (_adfCancellation is null || _adfCancellation.IsCancellationRequested) return;
            _adfCancellation.Cancel();
            _cancelAdfButton.Enabled = false;
            AddLog("تم طلب إلغاء المسح. ينتظر البرنامج استجابة تعريف الماسح قبل تنظيف الملفات المؤقتة.");
        };
        _discoverScannersButton.Click += (_, _) => DiscoverWiaScanners();
        FormClosing += (_, e) =>
        {
            if (_adfCancellation is null) return;
            _adfCancellation.Cancel();
            e.Cancel = true;
            AddLog("طُلب إغلاق البرنامج أثناء مسح ADF؛ أرسل البرنامج طلب إلغاء وينتظر انتهاء WIA قبل السماح بالإغلاق.");
        };
        FormClosed += (_, _) => _http.Dispose();
    }

    private static readonly string[] ScannerModelCatalog =
    [
        "Toshiba e-STUDIO 3008A",
        "Fujitsu fi-8170",
        "Fujitsu fi-8190",
        "Fujitsu fi-8040",
        "Ricoh fi-800R",
        "Epson WorkForce DS-530 II",
        "Epson WorkForce DS-870",
        "Epson WorkForce DS-970",
        "Canon imageFORMULA DR-C240",
        "Canon imageFORMULA DR-M260",
        "Brother ADS-4700W",
        "Brother ADS-4900W",
        "HP ScanJet Pro 3000 s4",
        "HP ScanJet Pro 4500 fn1",
        "Kodak Alaris S2050",
        "Kodak Alaris S2070",
        "Panasonic KV-S1028Y",
        "Panasonic KV-S1057C",
        "ماسح آخر - أدخل الطراز يدويًا"
    ];

    private static Label Header(string text) => new()
    {
        Text = text, AutoSize = true, Font = new Font("Segoe UI", 18, FontStyle.Bold),
        Padding = new Padding(0, 0, 0, 12)
    };

    private GroupBox BuildLoginPanel()
    {
        var box = new GroupBox { Text = "1) الاتصال بالخادم وتسجيل الدخول", Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(10) };
        var flow = NewFlow();
        flow.Controls.Add(Caption("عنوان API"));
        flow.Controls.Add(_baseUrl);
        flow.Controls.Add(Caption("اسم المستخدم"));
        flow.Controls.Add(_username);
        flow.Controls.Add(Caption("كلمة المرور"));
        flow.Controls.Add(_password);
        flow.Controls.Add(_loginButton);
        flow.Controls.Add(_refreshButton);
        box.Controls.Add(flow);
        return box;
    }

    private GroupBox BuildExamPanel()
    {
        var box = new GroupBox { Text = "2) اختيار الامتحان", Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(10) };
        var flow = NewFlow();
        flow.Controls.Add(Caption("الامتحان"));
        flow.Controls.Add(_examBox);
        box.Controls.Add(flow);
        return box;
    }

    private GroupBox BuildSessionPanel()
    {
        var box = new GroupBox { Text = "3) جلسة المسح", Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(10) };
        var layout = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 4, RowCount = 3 };
        layout.Controls.Add(Caption("كود الماسح"), 0, 0);
        layout.Controls.Add(_scannerCode, 1, 0);
        layout.Controls.Add(Caption("طراز الماسح"), 2, 0);
        layout.Controls.Add(_scannerModel, 3, 0);
        layout.Controls.Add(Caption("مصدر الجهاز/موقعه"), 0, 1);
        layout.Controls.Add(_sourceDevice, 1, 1);
        layout.Controls.Add(_startButton, 2, 1);
        layout.Controls.Add(_completeButton, 3, 1);
        layout.Controls.Add(Caption("الجلسة النشطة"), 0, 2);
        layout.Controls.Add(_sessionBox, 1, 2);
        layout.SetColumnSpan(_sessionBox, 3);
        box.Controls.Add(layout);
        return box;
    }

    private GroupBox BuildUploadPanel()
    {
        var box = new GroupBox { Text = "4) استقبال الصور الممسوحة", Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(10) };
        var flow = NewFlow();
        flow.Controls.Add(_uploadButton);
        flow.Controls.Add(_wiaButton);
        flow.Controls.Add(_wiaAdfButton);
        flow.Controls.Add(_cancelAdfButton);
        flow.Controls.Add(_adfProgress);
        flow.Controls.Add(_adfProgressLabel);
        flow.Controls.Add(_discoverScannersButton);
        flow.Controls.Add(new Label
        {
            Text = "يدعم PNG وJPG. يجب أن تحتوي كل ورقة على QR صالح صادر من النظام؛ كل تذكرة هوية تُستخدم مرة واحدة.",
            AutoSize = true, MaximumSize = new Size(780, 0), Padding = new Padding(8, 5, 0, 0)
        });
        box.Controls.Add(flow);
        return box;
    }

    private GroupBox BuildLogPanel()
    {
        var box = new GroupBox { Text = "سجل التشغيل", Dock = DockStyle.Fill, Padding = new Padding(10) };
        box.Controls.Add(_log);
        return box;
    }

    private static FlowLayoutPanel NewFlow() => new()
    {
        Dock = DockStyle.Top, AutoSize = true, WrapContents = true,
        FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4)
    };

    private static Label Caption(string text) => new()
    {
        Text = text, AutoSize = true, Padding = new Padding(6, 8, 2, 0)
    };

    private void SetBusy(bool value)
    {
        _busy = value;
        _loginButton.Enabled = !value && _token is null;
        _refreshButton.Enabled = !value && _token is not null;
        UpdateActions();
        UseWaitCursor = value;
    }

    private void UpdateActions()
    {
        var hasExam = _examBox.SelectedItem is ExamOption;
        var activeSession = _sessionBox.SelectedItem is SessionOption { Status: "active" };
        _examBox.Enabled = !_busy && _token is not null;
        _startButton.Enabled = !_busy && _token is not null && hasExam
            && !activeSession && !string.IsNullOrWhiteSpace(_scannerCode.Text)
            && !string.IsNullOrWhiteSpace(_scannerModel.Text);
        _sessionBox.Enabled = !_busy && _token is not null;
        _completeButton.Enabled = !_busy && activeSession;
        _uploadButton.Enabled = !_busy && _token is not null && hasExam && activeSession;
        _wiaButton.Enabled = !_busy && _token is not null && hasExam && activeSession;
        _wiaAdfButton.Enabled = false; // Keep disabled until real-device ADF field tests pass.
        _cancelAdfButton.Enabled = _adfCancellation is not null && !_adfCancellation.IsCancellationRequested;
        _discoverScannersButton.Enabled = !_busy;
    }

    private void ConfigureApi()
    {
        if (!Uri.TryCreate(_baseUrl.Text.Trim().TrimEnd('/') + "/", UriKind.Absolute, out var uri)
            || (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps))
            throw new InvalidOperationException("عنوان API غير صالح. استخدم http أو https.");
        if (uri.Scheme != Uri.UriSchemeHttps && uri.Host is not ("localhost" or "127.0.0.1" or "::1"))
            throw new InvalidOperationException("الاتصال بخادم بعيد يتطلب HTTPS. يسمح بـHTTP للتطوير المحلي فقط.");
        if (_http.BaseAddress is null)
            _http.BaseAddress = uri;
        else if (_http.BaseAddress != uri)
            throw new InvalidOperationException("تم بدء الاتصال بعنوان خادم مختلف. أغلق البرنامج وأعد تشغيله لتغيير عنوان API.");
    }

    private void AddLog(string message)
    {
        if (InvokeRequired) { BeginInvoke(new Action(() => AddLog(message))); return; }
        _log.AppendText($"[{DateTime.Now:HH:mm:ss}] {message}{Environment.NewLine}");
    }

    private async Task LoginAsync()
    {
        if (_busy) return;
        try
        {
            ConfigureApi();
            if (string.IsNullOrWhiteSpace(_username.Text) || string.IsNullOrEmpty(_password.Text))
                throw new InvalidOperationException("أدخل اسم المستخدم وكلمة المرور.");
            SetBusy(true);
            using var content = new FormUrlEncodedContent(new Dictionary<string, string>
            {
                ["username"] = _username.Text.Trim(),
                ["password"] = _password.Text
            });
            using var response = await _http.PostAsync("api/v1/auth/token", content);
            if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
            using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
            var issuedToken = json.RootElement.GetProperty("access_token").GetString();
            if (string.IsNullOrWhiteSpace(issuedToken)) throw new InvalidOperationException("لم يُرجع الخادم رمز دخول صالحًا.");
            _http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", issuedToken);
            using var meResponse = await _http.GetAsync("api/v1/auth/me");
            if (!meResponse.IsSuccessStatusCode) throw await ApiErrorAsync(meResponse);
            using var me = JsonDocument.Parse(await meResponse.Content.ReadAsStringAsync());
            var role = me.RootElement.GetProperty("role").GetString() ?? "غير معروف";
            if (role is not ("super_admin" or "university_admin" or "faculty_admin" or "exam_operator"))
                throw new InvalidOperationException("هذا الحساب لا يملك صلاحية تشغيل جلسات المسح واستقبال الأوراق.");
            _token = issuedToken;
            _password.Clear();
            _status.Text = $"متصل: {me.RootElement.GetProperty("full_name").GetString()} | الصلاحية: {role}";
            _loginButton.Enabled = false;
            _username.Enabled = false;
            _baseUrl.Enabled = false;
            AddLog("تم تسجيل الدخول. رمز الوصول محفوظ في ذاكرة البرنامج فقط.");
            await LoadExamsAsync();
        }
        catch (Exception ex)
        {
            _token = null;
            _http.DefaultRequestHeaders.Authorization = null;
            AddLog($"خطأ تسجيل الدخول: {ex.Message}");
            MessageBox.Show(ex.Message, "تعذر تسجيل الدخول", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally { SetBusy(false); }
    }

    private async Task RefreshAllAsync()
    {
        if (_token is null || _busy) return;
        SetBusy(true);
        try { await LoadExamsAsync(); if (_examBox.SelectedItem is ExamOption) await LoadSessionsAsync(); }
        catch (Exception ex) { AddLog($"تعذر التحديث: {ex.Message}"); }
        finally { SetBusy(false); }
    }

    private async Task LoadExamsAsync()
    {
        using var response = await _http.GetAsync("api/v1/exams?limit=200&offset=0");
        if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
        using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var previous = (_examBox.SelectedItem as ExamOption)?.Id;
        _suppressExamChange = true;
        try
        {
            _exams.Clear();
            foreach (var item in json.RootElement.EnumerateArray())
            {
                var status = item.GetProperty("status").GetString() ?? "";
                if (status is not ("open" or "closed")) continue;
                _exams.Add(new ExamOption(
                    item.GetProperty("id").GetString() ?? "",
                    item.GetProperty("exam_title").GetString() ?? "امتحان دون عنوان",
                    status));
            }
            _examBox.DataSource = null;
            _examBox.DataSource = _exams;
            _examBox.DisplayMember = nameof(ExamOption.Display);
            if (previous is not null) _examBox.SelectedItem = _exams.FirstOrDefault(x => x.Id == previous);
            if (_examBox.SelectedIndex < 0 && _exams.Count > 0) _examBox.SelectedIndex = 0;
        }
        finally { _suppressExamChange = false; }
        AddLog($"تم تحميل {_exams.Count} امتحان مفتوح/مغلق.");
        UpdateActions();
        if (_examBox.SelectedItem is ExamOption) await LoadSessionsAsync();
    }

    private async Task LoadSessionsAsync()
    {
        if (_examBox.SelectedItem is not ExamOption exam) return;
        using var response = await _http.GetAsync($"api/v1/exams/{Uri.EscapeDataString(exam.Id)}/scan-sessions?limit=100&offset=0");
        if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
        using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var previous = (_sessionBox.SelectedItem as SessionOption)?.Id;
        _sessions.Clear();
        foreach (var item in json.RootElement.GetProperty("items").EnumerateArray())
        {
            _sessions.Add(new SessionOption(
                item.GetProperty("id").GetString() ?? "",
                item.GetProperty("scanner_code").GetString() ?? "",
                item.GetProperty("scanner_model").GetString() ?? "",
                item.GetProperty("status").GetString() ?? "",
                item.GetProperty("total_pages").GetInt32(),
                item.GetProperty("accepted_pages").GetInt32()));
        }
        _sessionBox.DataSource = null;
        _sessionBox.DataSource = _sessions.Where(x => x.Status == "active").ToList();
        _sessionBox.DisplayMember = nameof(SessionOption.Display);
        if (previous is not null) _sessionBox.SelectedItem = _sessionBox.Items.Cast<SessionOption>().FirstOrDefault(x => x.Id == previous);
        if (_sessionBox.SelectedIndex < 0 && _sessionBox.Items.Count > 0) _sessionBox.SelectedIndex = 0;
        AddLog($"الجلسات النشطة: {_sessionBox.Items.Count}.");
        UpdateActions();
    }

    private async Task StartSessionAsync()
    {
        if (_busy || _examBox.SelectedItem is not ExamOption exam) return;
        if (string.IsNullOrWhiteSpace(_scannerCode.Text) || string.IsNullOrWhiteSpace(_scannerModel.Text))
        {
            MessageBox.Show("أدخل كود الماسح وطرازه.", "بيانات ناقصة", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        SetBusy(true);
        try
        {
            var payload = new
            {
                scanner_code = _scannerCode.Text.Trim(),
                scanner_model = _scannerModel.Text.Trim(),
                source_device = string.IsNullOrWhiteSpace(_sourceDevice.Text) ? null : _sourceDevice.Text.Trim()
            };
            using var response = await _http.PostAsJsonAsync($"api/v1/exams/{Uri.EscapeDataString(exam.Id)}/scan-sessions", payload);
            if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
            AddLog("تم فتح جلسة المسح بنجاح.");
            await LoadSessionsAsync();
        }
        catch (Exception ex) { AddLog($"فشل بدء الجلسة: {ex.Message}"); MessageBox.Show(ex.Message, "خطأ", MessageBoxButtons.OK, MessageBoxIcon.Error); }
        finally { SetBusy(false); }
    }

    private async Task CompleteSessionAsync()
    {
        if (_busy || _sessionBox.SelectedItem is not SessionOption session) return;
        if (MessageBox.Show("هل تريد إنهاء جلسة المسح المحددة؟ لن يمكن استقبال أوراق جديدة ضمنها.", "تأكيد إنهاء الجلسة", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        SetBusy(true);
        try
        {
            using var response = await _http.PostAsync($"api/v1/scan-sessions/{Uri.EscapeDataString(session.Id)}/complete", null);
            if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
            AddLog($"تم إنهاء الجلسة {session.ScannerCode}.");
            await LoadSessionsAsync();
        }
        catch (Exception ex) { AddLog($"فشل إنهاء الجلسة: {ex.Message}"); MessageBox.Show(ex.Message, "خطأ", MessageBoxButtons.OK, MessageBoxIcon.Error); }
        finally { SetBusy(false); }
    }

    private async Task UploadImagesAsync()
    {
        if (_busy || _examBox.SelectedItem is not ExamOption || _sessionBox.SelectedItem is not SessionOption) return;
        using var picker = new OpenFileDialog
        {
            Title = "اختر صور أوراق الإجابة الممسوحة",
            Filter = "صور الإجابة (*.png;*.jpg;*.jpeg)|*.png;*.jpg;*.jpeg",
            Multiselect = true,
            CheckFileExists = true
        };
        if (picker.ShowDialog(this) != DialogResult.OK || picker.FileNames.Length == 0) return;
        await UploadPathsAsync(picker.FileNames, manageBusy: true, confirm: true);
    }

    private void DiscoverWiaScanners()
    {
        if (_busy) return;
        try
        {
            var scanners = WiaScannerDiscovery.Discover();
            if (scanners.Count == 0)
            {
                AddLog("لم يعثر WIA على ماسحات مثبتة/متاحة.");
                MessageBox.Show("لم يعثر Windows Image Acquisition على ماسحات متاحة. تحقق من تعريف الجهاز واتصاله.", "اكتشاف الماسحات", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            AddLog($"اكتشاف {scanners.Count} جهاز/أجهزة WIA:");
            foreach (var scanner in scanners)
            {
                AddLog($"- {scanner.Display}");
                AddLog($"  Device ID: {scanner.DeviceId}");
                AddLog($"  {scanner.CapabilityNote}");
            }

            MessageBox.Show(
                string.Join(Environment.NewLine, scanners.Select((scanner, index) => $"{index + 1}. {scanner.Display}")),
                "قدرات الماسحات المكتشفة (وفق تعريف WIA)",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information);
        }
        catch (Exception ex)
        {
            AddLog($"تعذر اكتشاف الماسحات: {ex.Message}");
            MessageBox.Show(ex.Message, "اكتشاف الماسحات", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private async Task ScanFromWiaAsync()
    {
        if (_busy || _examBox.SelectedItem is not ExamOption || _sessionBox.SelectedItem is not SessionOption) return;
        if (MessageBox.Show(
            "سيتم فتح نافذة Windows Image Acquisition لاختيار الماسح والتقاط صورة واحدة. تأكد من وضع ورقة واحدة على الماسح. متابعة؟",
            "المسح عبر WIA", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;

        string? temporaryImagePath = null;
        SetBusy(true);
        try
        {
            temporaryImagePath = Path.Combine(
                Path.GetTempPath(), $"portsaid-scan-{Guid.NewGuid():N}.png");
            IScannerAcquisition acquisition = new WiaScannerAcquisition();
            if (!acquisition.TryAcquireSinglePage(temporaryImagePath))
            {
                AddLog("ألغى المستخدم عملية المسح من نافذة WIA.");
                return;
            }

            AddLog("تم التقاط الصورة عبر WIA؛ جارٍ إرسالها إلى جلسة المسح المحددة.");
            await UploadPathsAsync([temporaryImagePath], manageBusy: false, confirm: false);
        }
        catch (Exception ex)
        {
            AddLog($"تعذر المسح عبر WIA: {ex.Message}");
            MessageBox.Show(ex.Message, "تعذر المسح", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally
        {
            if (temporaryImagePath is not null)
            {
                try { File.Delete(temporaryImagePath); }
                catch (IOException ex) { AddLog($"تعذر حذف الصورة المؤقتة: {ex.Message}"); }
            }
            SetBusy(false);
        }
    }

    private async Task ScanAdfBatchAsync()
    {
        if (_busy || _examBox.SelectedItem is not ExamOption || _sessionBox.SelectedItem is not SessionOption)
            return;

        using var options = new WiaAdfBatchDialog();
        if (options.ShowDialog(this) != DialogResult.OK)
            return;

        var expectedPages = options.ExpectedPages;
        if (MessageBox.Show(
            $"سيحاول البرنامج مسح {expectedPages} صفحة أحادية الوجه من وحدة ADF.\nلن تُرفع أي صفحة إذا لم يكتمل المسح المحلي للعدد المطلوب.\nتأكد من تحميل العدد نفسه وعدم تفعيل المسح المزدوج في تعريف الجهاز. متابعة؟",
            "تأكيد مسح دفعة ADF", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
            return;

        var tempDirectory = Path.Combine(Path.GetTempPath(), $"portsaid-adf-{Guid.NewGuid():N}");
        _adfProgress.Value = 0;
        _adfProgress.Visible = true;
        _adfProgressLabel.Visible = true;
        _adfProgressLabel.Text = "تهيئة الماسح...";
        var progress = new Progress<int>(percent =>
        {
            _adfProgress.Value = Math.Clamp(percent, 0, 100);
            _adfProgressLabel.Text = $"تقدم نقل الصفحة الحالية: {_adfProgress.Value}%";
        });
        using var cancellation = new CancellationTokenSource();
        _adfCancellation = cancellation;
        SetBusy(true);
        try
        {
            AddLog("بدأ مسح ADF على خيط STA مستقل؛ يمكن طلب الإلغاء من زر الإلغاء.");
            var pages = await WiaAdfAcquisitionRunner.AcquireAsync(
                tempDirectory, expectedPages, cancellation.Token, progress);

            _adfCancellation = null;
            UpdateActions();

            if (pages is null)
            {
                AddLog("ألغى المستخدم اختيار جهاز ADF.");
                return;
            }

            _adfProgress.Value = 100;
            _adfProgressLabel.Text = $"اكتمل المسح المحلي: {pages.Count} صفحة";
            AddLog($"اكتمل المسح المحلي: {pages.Count} صفحة. لم يبدأ الرفع قبل اكتمال العدد المحدد.");
            if (MessageBox.Show(
                $"اكتمل المسح المحلي بنجاح وتم إنشاء {pages.Count} صورة.\\nراجع عدد الأوراق وترتيبها في وحدة التغذية قبل الإرسال.\\nسيتم الآن إرسال الصور بالتتابع إلى خادم الجامعة وربطها بجلسة المسح النشطة. لا يعني قبول الصور اعتماد الدرجات أو نشر النتائج.\\nهل توافق على بدء الرفع؟",
                "مراجعة الدفعة وتأكيد الرفع", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
            {
                AddLog("اكتمل المسح المحلي، لكن المشغل رفض تأكيد الرفع؛ لم تُرسل أي صورة إلى الخادم.");
                return;
            }
            await UploadPathsAsync(pages.ToArray(), manageBusy: false, confirm: false, stopOnFirstFailure: true);
        }
        catch (OperationCanceledException)
        {
            AddLog("أُلغيت عملية مسح ADF. لن تُرفع الصفحات الجزئية، وسيتم تنظيف الملفات المؤقتة بعد عودة WIA.");
            MessageBox.Show("تم طلب إلغاء المسح. لن تُرفع أي صفحة من الدفعة غير المكتملة.", "إلغاء مسح ADF",
                MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        catch (Exception ex)
        {
            var message = WiaErrorMessages.Describe(ex);
            _adfProgressLabel.Text = "توقف المسح – راجع سجل التشغيل";
            AddLog($"فشلت دفعة ADF ولم تُرفع الصفحات الجزئية: {message}");
            MessageBox.Show(message, "فشل مسح دفعة ADF", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally
        {
            _adfCancellation = null;
            try
            {
                if (Directory.Exists(tempDirectory))
                    Directory.Delete(tempDirectory, recursive: true);
            }
            catch (IOException ex)
            {
                AddLog($"تعذر حذف مجلد الصور المؤقتة: {ex.Message}");
            }
            SetBusy(false);
        }
    }

    private async Task UploadPathsAsync(string[] paths, bool manageBusy, bool confirm, bool stopOnFirstFailure = false)
    {
        if (_examBox.SelectedItem is not ExamOption exam || _sessionBox.SelectedItem is not SessionOption session) return;
        if (paths.Length == 0) return;
        if (confirm && MessageBox.Show(
            $"سيتم إرسال {paths.Length} صورة بالتتابع إلى الخادم. يجب أن تحمل كل صورة QR صالحًا غير مستخدم. متابعة؟",
            "تأكيد استقبال الأوراق", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;

        IReadOnlyList<PreparedScanImage> prepared;
        try
        {
            prepared = ScanBatchPreflight.Prepare(paths, MaxScanImageBytes);
            AddLog($"اجتاز الفحص المبدئي {prepared.Count} صورة؛ لم يبدأ الرفع قبل التحقق من الدفعة كاملة.");
        }
        catch (Exception ex)
        {
            AddLog($"أُوقفت الدفعة قبل الرفع بسبب فشل الفحص المبدئي: {ex.Message}");
            MessageBox.Show(ex.Message, "فشل الفحص المبدئي للدفعة", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (manageBusy) SetBusy(true);
        try
        {
            var result = await ScanBatchUploadPolicy.ExecuteAsync(
                prepared,
                async (image, index) =>
                {
                    var path = image.Path;
                    await using var stream = File.OpenRead(path);
                    using var multipart = new MultipartFormDataContent();
                    var fileContent = new StreamContent(stream);
                    fileContent.Headers.ContentType = new MediaTypeHeaderValue(image.MediaType);
                    multipart.Add(fileContent, "file", Path.GetFileName(path));
                    multipart.Add(new StringContent(session.Id), "scan_batch_id");
                    using var response = await _http.PostAsync(
                        $"api/v1/exams/{Uri.EscapeDataString(exam.Id)}/answer-sheets/intake", multipart);
                    if (!response.IsSuccessStatusCode) throw await ApiErrorAsync(response);
                    AddLog($"[{index + 1}/{prepared.Count}] قُبلت الورقة: {Path.GetFileName(path)}");
                },
                stopOnFirstFailure);

            foreach (var failure in result.Failures)
            {
                AddLog($"[{failure.Index + 1}/{prepared.Count}] رُفضت {Path.GetFileName(failure.Item.Path)}: {failure.Error.Message}");
            }
            if (stopOnFirstFailure && result.RejectedCount > 0 && result.UnattemptedCount > 0)
                AddLog("توقّف رفع دفعة ADF عند أول فشل؛ الصفحات اللاحقة لم تُرسل لتقليل احتمال اختلال تسلسل الأوراق.");

            await LoadSessionsAsync();
            var summary = $"انتهت الدفعة. مقبول: {result.AcceptedCount}، مرفوض/فاشل: {result.RejectedCount}، لم يُرسل: {result.UnattemptedCount}.";
            _status.Text = summary;
            AddLog(summary);
            MessageBox.Show(summary, "ملخص الاستقبال", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        finally
        {
            if (manageBusy) SetBusy(false);
        }
    }

    private static async Task<Exception> ApiErrorAsync(HttpResponseMessage response)
    {
        var body = await response.Content.ReadAsStringAsync();
        var detail = body;
        try
        {
            using var json = JsonDocument.Parse(body);
            if (json.RootElement.TryGetProperty("detail", out var value))
                detail = value.ValueKind == JsonValueKind.String ? value.GetString() ?? body : value.ToString();
        }
        catch (JsonException) { }
        if (response.StatusCode == HttpStatusCode.Unauthorized)
            return new InvalidOperationException("انتهت صلاحية الدخول أو بيانات الاعتماد غير صحيحة. أعد تسجيل الدخول.");
        return new InvalidOperationException($"الخادم أعاد {(int)response.StatusCode}: {detail}");
    }

    private sealed record ExamOption(string Id, string Title, string Status)
    {
        public string Display => $"{Title} | {Status} | {Id}";
    }

    private sealed record SessionOption(string Id, string ScannerCode, string ScannerModel, string Status, int TotalPages, int AcceptedPages)
    {
        public string Display => $"{ScannerCode} | {ScannerModel} | صفحات: {AcceptedPages}/{TotalPages}";
    }
}
