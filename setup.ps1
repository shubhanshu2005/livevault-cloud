param([switch]$AutoConfirm)

$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh -and (Test-Path "C:\Program Files\GitHub CLI\gh.exe")) {
  $gh = "C:\Program Files\GitHub CLI\gh.exe"
}
if (-not $gh) {
  throw "GitHub CLI not found. Install it with: winget install GitHub.cli"
}

Write-Host "Checking GitHub login..."
& $gh auth status
if ($LASTEXITCODE -ne 0) {
  & $gh auth login
  if ($LASTEXITCODE -ne 0) { throw "GitHub login failed." }
}

$owner = (& $gh api user --jq .login).Trim()
if (-not $owner) { throw "Could not read GitHub username." }

$repo = "livevault-cloud"
$full = "$owner/$repo"
Write-Host "This creates or updates the public repo https://github.com/$full"
if (-not $AutoConfirm -and $env:LIVEVAULT_CONFIRM -ne "yes") {
  $confirm = Read-Host "Type yes to continue"
  if ($confirm -ne "yes") {
    Write-Host "Cancelled."
    exit 1
  }
}

if (-not (Test-Path .git)) {
  git init -b main | Out-Null
}
git config user.name "$owner"
git config user.email "$owner@users.noreply.github.com"
git add -A
if (git status --porcelain) {
  git commit -m "LiveVault cloud recorder" | Out-Null
}

& $gh repo view $full 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) {
  if (git remote | Select-String -SimpleMatch "origin") {
    git remote set-url origin "https://github.com/$full.git"
  } else {
    git remote add origin "https://github.com/$full.git"
  }
} else {
  & $gh repo create $repo --public --source . --remote origin --push
  if ($LASTEXITCODE -ne 0) { throw "GitHub repo creation failed." }
}

git push -u origin HEAD
if ($LASTEXITCODE -ne 0) { throw "Push failed." }

$conf = Join-Path $env:APPDATA "rclone\rclone.conf"
if (-not (Test-Path $conf)) {
  throw "rclone config not found at $conf. Run LiveVault\cloud-setup.bat first."
}
$confText = Get-Content -Path $conf -Raw -Encoding UTF8
& $gh secret set RCLONE_CONF --body $confText
if ($LASTEXITCODE -ne 0) { throw "Could not set RCLONE_CONF secret." }

& $gh workflow enable livevault-cloud.yml
& $gh workflow run livevault-cloud.yml

Write-Host ""
Write-Host "LiveVault cloud recorder is live."
Write-Host "Repo: https://github.com/$full"
Write-Host "Runs: https://github.com/$full/actions"
Write-Host "Uploads: gdrive:LiveVault"
Write-Host "Your laptop can be fully off; GitHub's free runner does the recording."
