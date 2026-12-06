# Sign and publish a draft release. Run on the Windows PC that holds the release key.
# Requires Git, GitHub CLI (signed in) and Python 3.14 via the Python launcher.
#
#   .\scripts\sign-and-publish.ps1 -Tag v0.3.1 -ExpectedCommit <full commit hash>
#
# The private key stays in Windows Credential Manager, and the signer asks for its
# password itself. Nothing here exports or uploads the key.
param(
    [Parameter(Mandatory)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$ExpectedCommit,
    [string]$Repository = 'kieranlittle667/accessible-ha'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

$Work = Join-Path ([Environment]::GetFolderPath('Desktop')) ("Accessible-HA-$Tag-signing-" + [guid]::NewGuid().ToString('N'))
$Source = Join-Path $Work 'source'
$Packages = Join-Path $Work 'packages'
New-Item -ItemType Directory -Path $Packages | Out-Null

Invoke-Checked 'gh' @('auth', 'status')
$Release = (& gh release view $Tag --repo $Repository --json isDraft,tagName,targetCommitish) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not read the draft release.' }
if (-not $Release.isDraft -or $Release.tagName -ne $Tag) { throw "Expected a draft release for $Tag." }

Invoke-Checked 'gh' @('repo', 'clone', $Repository, $Source)
Invoke-Checked 'git' @('-C', $Source, 'checkout', '--detach', $Tag)
$Actual = (& git -C $Source rev-parse HEAD).Trim()
if ($Actual -ne $ExpectedCommit) { throw "Tag $Tag is at $Actual, not the reviewed commit $ExpectedCommit." }

$Names = 'accessible-ha-Windows-x86_64.zip', 'accessible-ha-macOS-arm64.zip', 'accessible-ha-macOS-x86_64.zip'
foreach ($Name in $Names) {
    Invoke-Checked 'gh' @('release', 'download', $Tag, '--repo', $Repository, '--pattern', $Name, '--dir', $Packages)
    $Hash = (Get-FileHash -Algorithm SHA256 -Path (Join-Path $Packages $Name)).Hash.ToLowerInvariant()
    Write-Host "$Hash  $Name"
}
Write-Host "Commit $Actual. Compare these hashes with the build run before continuing."
if ((Read-Host 'Type yes to sign and publish') -ne 'yes') { throw 'Stopped before signing.' }

$Venv = Join-Path $Work 'venv'
Invoke-Checked 'py' @('-3.14', '-m', 'venv', $Venv)
$Python = Join-Path $Venv 'Scripts\python.exe'
Invoke-Checked $Python @('-m', 'pip', 'install', '-c', (Join-Path $Source 'requirements-release.txt'), 'cryptography', 'keyring')
$Manifest = Join-Path $Packages 'accessible-ha-update.json'
Invoke-Checked $Python @(
    (Join-Path $Source 'scripts\sign-release.py'), '--tag', $Tag,
    '--asset', ('Windows:x86_64:' + (Join-Path $Packages $Names[0])),
    '--asset', ('Darwin:arm64:' + (Join-Path $Packages $Names[1])),
    '--asset', ('Darwin:x86_64:' + (Join-Path $Packages $Names[2])),
    '--output', $Manifest
)
Invoke-Checked 'gh' @('release', 'upload', $Tag, $Manifest, '--repo', $Repository)
Invoke-Checked 'gh' @('release', 'edit', $Tag, '--repo', $Repository, '--draft=false', '--latest')
Write-Host "Published $Tag. Files are in $Packages"
Invoke-Checked 'gh' @('release', 'view', $Tag, '--repo', $Repository)
