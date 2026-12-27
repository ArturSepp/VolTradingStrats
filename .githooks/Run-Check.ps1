param([Parameter(Mandatory=$true)][string]$RepoPath)
$ErrorActionPreference = 'Stop'
$hub = $env:OSS_GOVERNANCE_ROOT
if (-not $hub) {
    $hub = Join-Path (Split-Path -Parent $RepoPath) 'ArturSepp\scripts\repo_governance'
}
if (-not (Test-Path -LiteralPath (Join-Path $hub 'Invoke-CommitCheck.ps1') -PathType Leaf)) {
    throw 'Set OSS_GOVERNANCE_ROOT to the directory containing Invoke-CommitCheck.ps1.'
}
& (Join-Path $hub 'Invoke-CommitCheck.ps1') -RepoPath $RepoPath -Task preflight
exit $LASTEXITCODE
