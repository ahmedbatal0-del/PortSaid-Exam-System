namespace PortSaid.ScannerClient;

/// <summary>
/// Scanner acquisition boundary. Each hardware integration implements this contract
/// and writes one acquired page to the supplied destination path.
/// </summary>
internal interface IScannerAcquisition
{
    string DisplayName { get; }
    bool TryAcquireSinglePage(string destinationPath);
}
