"""Exercise the review gates offline with a fake command runner and test files."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

POWERSHELL = (shutil.which("pwsh.exe") or shutil.which("powershell.exe")) if sys.platform == "win32" else None

# Replace the only external command runner before evaluating the script.
# No GitHub, Git, Python signer or vault calls are made in this test.
FAKE_COMMANDS = r"""
function Read-Host([string]$Prompt) {
    $Step = $Prompt.Split(' ')[1]
    if ($Step -eq $Case) { return 'no' }
    if ($Step -eq 'upload' -and $Case -eq 'changed') { $script:Changed = $true }
    return "$Step $Tag"
}
$Changed = $false
$UploadedFiles = $false
function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    $ArgsText = $Arguments -join ' '
    if ($Program -eq 'git') {
        if ($Arguments -contains 'rev-parse') { return $ExpectedCommit }
        if ($Arguments -contains 'ls-remote') { return "$ExpectedCommit    refs/tags/$Tag" }
        return
    }
    if ($Program -eq 'gh') {
        if ($ArgsText -like 'release view*') { return '42' }
        if ($ArgsText -like 'repo clone*') { return }
        if ($ArgsText -like 'release download*') {
            [IO.File]::WriteAllText((Join-Path $Packages $Arguments[6]), 'data')
            return
        }
        if ($Arguments[0] -eq 'api') {
            $Files = @($Names)
            if ($Case -ne 'missing-linux') { $Files += 'accessible-ha-Linux-x86_64.tar.gz' }
            if ($script:UploadedFiles) { $Files += $ManifestName }
            if ($Case -eq 'exists') { $Files += $ManifestName }
            $Assets = foreach ($File in $Files) {
                $Hash = $IntelSHA256
                if ($script:UploadedFiles -and $Case -eq 'bad-upload' -and $File -eq $ManifestName) {
                    $Hash = '0' * 64
                }
                @{ name = $File; digest = "sha256:$Hash"; state = 'uploaded'; size = 4; id = 20; label = '' }
            }
            $Body = if ($script:Changed) { 'Different notes' } else { 'Reviewed notes' }
            return (@{ id = 42; tag_name = $Tag; draft = $true; prerelease = $false; name = 'Title'
                       body = $Body; target_commitish = 'main'; assets = $Assets } | ConvertTo-Json -Depth 4)
        }
        if ($ArgsText -like 'release upload*') {
            if ($Arguments -contains '--clobber' -or $Arguments -notcontains $Manifest -or $Arguments.Count -ne 6) {
                throw 'Unexpected upload command'
            }
            Write-Output 'MOCK UPLOAD'
            $script:UploadedFiles = $true
            return
        }
        if ($ArgsText -like 'release edit*') { Write-Output 'MOCK PUBLISH'; return }
    }
    if ($Program -eq 'py' -or $Arguments -contains 'pip') { return }
    if ($Arguments -contains '--asset') {
        if ($Arguments[-1] -ne $Manifest -or $ManifestName -ne 'accessible-ha-update.json' -or
            ($Names -join ',') -ne 'accessible-ha-Windows-x86_64.zip,accessible-ha-macOS-arm64.zip,accessible-ha-macOS-x86_64.zip' -or
            $Arguments -notcontains ('Darwin:arm64:' + (Join-Path $Packages $Names[1])) -or
            $Arguments -notcontains ('Darwin:x86_64:' + (Join-Path $Packages $Names[2]))) {
            throw 'Unexpected manifest or package names'
        }
        Write-Output 'MOCK SIGN'
        [IO.File]::WriteAllText($Arguments[-1], 'data')
        return
    }
    throw "Unrecognised test command $Program"
}

"""


@pytest.mark.skipif(POWERSHELL is None, reason="Uses Windows PowerShell")
@pytest.mark.parametrize("case,expected,uploaded,published", [
    ("wrong-hash", "supplied hashes", False, False),
    ("exists", "already has", False, False),
    ("missing-linux", "Linux package is missing", False, False),
    ("sign", "Stopped before sign", False, False),
    ("upload", "Stopped before upload", False, False),
    ("changed", "draft changed", False, False),
    ("bad-upload", "digest mismatch", True, False),
    ("publish", "Stopped before publish", True, False),
    ("complete", "Reviewed notes", True, True),
])
def test_release_reviews(tmp_path, case, expected, uploaded, published):
    source = (Path(__file__).parents[1] / "scripts/sign-and-publish.ps1").read_text(encoding="utf-8")
    start = source.index("function Invoke-Checked")
    stop = source.index("function Get-FileDigest")
    mock = source[:start] + f"$Case = '{case}'\n" + FAKE_COMMANDS + source[stop:]
    assert "& $Program" not in mock and "Join-Path 'C:\\git'" in mock
    mock = mock.replace("Join-Path 'C:\\git'", "Join-Path $PSScriptRoot")
    script = tmp_path / "fake.ps1"
    script.write_text(mock, encoding="utf-8")
    digest = hashlib.sha256(b"data").hexdigest()
    result = subprocess.run([
        POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(script),
        "-Tag", "v1.2.3", "-ExpectedCommit", "1" * 40,
        "-Arm64SHA256", "0" * 64 if case == "wrong-hash" else digest,
        "-IntelSHA256", digest,
    ], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    transcript = result.stdout + result.stderr
    assert expected in transcript, transcript
    assert (result.returncode == 0) == published, transcript
    assert ("MOCK UPLOAD" in transcript) == uploaded, transcript
    assert ("MOCK PUBLISH" in transcript) == published, transcript
    assert transcript.count("MOCK SIGN") == int(case not in {"wrong-hash", "exists", "missing-linux", "sign"})
