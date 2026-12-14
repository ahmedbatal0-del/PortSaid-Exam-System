namespace PortSaid.ScannerClient;

internal sealed class WiaAdfBatchDialog : Form
{
    private readonly NumericUpDown _pageCount = new()
    {
        Minimum = 1,
        Maximum = 500,
        Value = 20,
        Width = 110
    };

    public int ExpectedPages => (int)_pageCount.Value;

    public WiaAdfBatchDialog()
    {
        Text = "إعداد دفعة المسح من ADF";
        Width = 430;
        Height = 190;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterParent;
        MaximizeBox = false;
        MinimizeBox = false;
        RightToLeft = RightToLeft.Yes;
        RightToLeftLayout = true;

        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(14),
            ColumnCount = 2,
            RowCount = 3
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));

        layout.Controls.Add(new Label
        {
            Text = "عدد الصفحات المتوقع في وحدة التغذية:",
            AutoSize = true,
            Anchor = AnchorStyles.Right,
            Padding = new Padding(0, 7, 0, 0)
        }, 0, 0);
        layout.Controls.Add(_pageCount, 1, 0);
        layout.Controls.Add(new Label
        {
            Text = "المسح أحادي الوجه فقط في هذا الإصدار. أدخل العدد الفعلي للأوراق المحمّلة.",
            AutoSize = true,
            MaximumSize = new Size(370, 0),
            Padding = new Padding(0, 10, 0, 10)
        }, 0, 1);
        layout.SetColumnSpan(layout.GetControlFromPosition(0, 1)!, 2);

        var buttons = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.LeftToRight,
            Dock = DockStyle.Fill
        };
        var ok = new Button { Text = "بدء المسح", DialogResult = DialogResult.OK, AutoSize = true };
        var cancel = new Button { Text = "إلغاء", DialogResult = DialogResult.Cancel, AutoSize = true };
        buttons.Controls.Add(ok);
        buttons.Controls.Add(cancel);
        layout.Controls.Add(buttons, 0, 2);
        layout.SetColumnSpan(buttons, 2);

        Controls.Add(layout);
        AcceptButton = ok;
        CancelButton = cancel;
    }
}
