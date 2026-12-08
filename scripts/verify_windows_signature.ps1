param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("unsigned-internal", "signed")]
    [string]$Mode,

    [Parameter(Mandatory = $true)]
    [string[]]$Path,

    [string]$ExpectedPublisher
)

$ErrorActionPreference = "Stop"

if ($Mode -eq "signed" -and [string]::IsNullOrWhiteSpace($ExpectedPublisher)) {
    throw "Signed verification requires an expected publisher name."
}

foreach ($file in $Path) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Expected artifact was not found."
    }

    $signature = Get-AuthenticodeSignature -LiteralPath $file
    if ($Mode -eq "unsigned-internal") {
        if ($signature.Status -ne "NotSigned") {
            throw "Internal unsigned artifact has an unexpected Authenticode status: $($signature.Status)"
        }
        Write-Host "Verified explicitly unsigned internal file: $(Split-Path -Leaf $file)"
        continue
    }

    if ($signature.Status -ne "Valid" -or -not $signature.SignerCertificate) {
        throw "Authenticode verification failed for $(Split-Path -Leaf $file): $($signature.Status)"
    }
    $publisher = $signature.SignerCertificate.GetNameInfo(
        [System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName,
        $false
    )
    if (-not [string]::Equals($publisher, $ExpectedPublisher, [StringComparison]::OrdinalIgnoreCase)) {
        throw "The signer does not match the configured publisher."
    }
    if (-not $signature.TimeStamperCertificate) {
        throw "The Authenticode signature has no trusted timestamp."
    }
    Write-Host "Verified signed file and timestamp: $(Split-Path -Leaf $file)"
}
