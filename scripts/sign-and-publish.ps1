# Run on the Windows PC with the Ed25519 release key. Use the hashes of the
# final notarised ZIPs after stapling and repackaging, not the submission ZIPs.
param(
    [Parameter(Mandatory)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$ExpectedCommit,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Arm64SHA256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$IntelSHA256,
    [ValidateSet('kieranlittle667/accessible-ha')][string]$Repository = 'kieranlittle667/accessible-ha'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($env:GH_HOST -and $env:GH_HOST -ne 'github.com') { throw 'Use github.com for this release.' }

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

function Get-FileDigest([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-ReviewedDraft([switch]$Uploaded) {
    # Check the remote tag too. An annotated tag has a separate peeled commit.
    $Ref = "refs/tags/$Tag"
    $Refs = @(Invoke-Checked 'git' @('-C', $Source, 'ls-remote', '--tags', 'origin', $Ref, ($Ref + '^{}')))
    $Peeled = @($Refs | Where-Object { $_.EndsWith("^{}") })
    if ($Peeled.Count) { $Refs = $Peeled }
    if ($Refs.Count -ne 1 -or ($Refs[0] -split '\s+')[0] -ne $ExpectedCommit) {
        throw "The remote tag $Tag does not match the reviewed commit."
    }

    $Draft = (Invoke-Checked 'gh' @('api', "repos/$Repository/releases/$ReleaseId")) | ConvertFrom-Json
    if ($Draft.id -ne $ReleaseId -or -not $Draft.draft -or $Draft.prerelease -or $Draft.tag_name -cne $Tag) {
        throw "Expected the same stable draft for $Tag."
    }
    $OriginalAssets = @()
    $Found = @{}
    foreach ($Item in ($Draft.assets | Sort-Object name)) {
        if ($Item.state -ne 'uploaded' -or $Item.digest -notmatch '^sha256:[0-9a-f]{64}$' -or $Found.ContainsKey($Item.name)) {
            throw "Cannot verify release asset $($Item.name)."
        }
        $Found[$Item.name] = $Item.digest.Substring(7)
        if ($ManifestName -eq $Item.name) {
            if (-not $Uploaded) { throw "The draft already has $($Item.name). Nothing will be overwritten." }
            if ($ManifestHash -ne $Found[$Item.name]) { throw 'Uploaded manifest digest mismatch.' }
        } else {
            $OriginalAssets += $Item | Select-Object id, name, label, size, digest
        }
    }
    foreach ($Name in $Names) {
        if ($Found[$Name] -ne (Get-FileDigest (Join-Path $Packages $Name))) {
            throw "The local and remote copies of $Name do not match."
        }
    }
    if (-not $Found.ContainsKey('accessible-ha-Linux-x86_64.tar.gz')) {
        throw 'The Linux package is missing from this release.'
    }
    if ($Found[$Names[1]] -ne $Arm64SHA256 -or $Found[$Names[2]] -ne $IntelSHA256) {
        throw 'The Developer ID ZIPs do not match the supplied hashes of the notarised packages.'
    }
    if ($Uploaded -and -not $Found.ContainsKey($ManifestName)) {
        throw "Missing uploaded manifest $ManifestName."
    }
    # Compare the complete draft text and all original assets, including Linux.
    [ordered]@{
        tag = $Draft.tag_name
        target = $Draft.target_commitish
        name = $Draft.name
        body = $Draft.body
        assets = $OriginalAssets
    } | ConvertTo-Json -Depth 5
}

function Confirm-ReleaseStep([string]$Action) {
    Write-Host "GitHub draft https://github.com/$Repository/releases/edit/$Tag (release ID $ReleaseId)"
    Write-Host "Commit $ExpectedCommit"
    Write-Host $Reviewed
    if ($Action -ne 'sign') {
        Write-Host "$Manifest  SHA-256 $ManifestHash"
        Write-Host (Get-Content -LiteralPath $Manifest -Raw)
    }
    switch ($Action) {
        'sign'    { Write-Host 'Compare the ZIP digests with the reviewed builds before signing locally.' }
        'upload'  { Write-Host 'Upload this manifest to the draft. The release will stay unpublished.' }
        'publish' { Write-Host "Publish all listed files and mark https://github.com/$Repository/releases/tag/$Tag as latest." }
    }
    if ((Read-Host "Type $Action $Tag to continue") -cne "$Action $Tag") { throw "Stopped before $Action." }
    if ((Get-ReviewedDraft -Uploaded:($Action -eq 'publish')) -cne $Reviewed) {
        throw 'The draft changed after review. Check the release again.'
    }
    if ($Action -ne 'sign' -and (Get-FileDigest $Manifest) -ne $ManifestHash) {
        throw "The local manifest $ManifestName changed after signing."
    }
}

$Work = Join-Path 'C:\git' ("accessible-ha-$Tag-signing-" + [guid]::NewGuid().ToString('N'))
$Source = Join-Path $Work 'source'
$Packages = Join-Path $Work 'packages'
New-Item -ItemType Directory -Path $Packages | Out-Null
Write-Host "Working in $Work"
$Names = 'accessible-ha-Windows-x86_64.zip', 'accessible-ha-macOS-arm64.zip', 'accessible-ha-macOS-x86_64.zip'
$ManifestName = 'accessible-ha-update.json'
$Manifest = Join-Path $Packages $ManifestName
$ReleaseId = Invoke-Checked 'gh' @('release', 'view', $Tag, '--repo', $Repository, '--json', 'databaseId', '--jq', '.databaseId')
if ($ReleaseId -notmatch '^\d+$') { throw 'Could not read the draft release ID.' }
Invoke-Checked 'gh' @('repo', 'clone', $Repository, $Source)
Invoke-Checked 'git' @('-C', $Source, 'checkout', '--detach', "refs/tags/$Tag")
$Actual = Invoke-Checked 'git' @('-C', $Source, 'rev-parse', 'HEAD')
if ($Actual -ne $ExpectedCommit) { throw "Tag $Tag does not match the reviewed commit." }
foreach ($Name in $Names) {
    Invoke-Checked 'gh' @('release', 'download', $Tag, '--repo', $Repository, '--pattern', $Name, '--dir', $Packages)
}
$Reviewed = Get-ReviewedDraft
Confirm-ReleaseStep 'sign'

$Venv = Join-Path $Work 'venv'
Invoke-Checked 'py' @('-3.14', '-m', 'venv', $Venv)
$Python = Join-Path $Venv 'Scripts\python.exe'
Invoke-Checked $Python @('-m', 'pip', 'install', '-c', (Join-Path $Source 'requirements-release.txt'), 'cryptography', 'keyring')
$Signer = Join-Path $Source 'scripts\sign-release.py'
Invoke-Checked $Python @(
    $Signer, '--tag', $Tag,
    '--asset', ('Windows:x86_64:' + (Join-Path $Packages $Names[0])),
    '--asset', ('Darwin:arm64:' + (Join-Path $Packages $Names[1])),
    '--asset', ('Darwin:x86_64:' + (Join-Path $Packages $Names[2])),
    '--output', $Manifest
)
$ManifestHash = Get-FileDigest $Manifest
Confirm-ReleaseStep 'upload'
Invoke-Checked 'gh' @('release', 'upload', $Tag, $Manifest, '--repo', $Repository)
if ((Get-ReviewedDraft -Uploaded) -cne $Reviewed) { throw 'The release changed during upload.' }
Confirm-ReleaseStep 'publish'
Invoke-Checked 'gh' @('release', 'edit', $Tag, '--repo', $Repository, '--draft=false', '--latest')
Invoke-Checked 'gh' @('release', 'view', $Tag, '--repo', $Repository)
