# ACTIONS_RUNNER_HOOK_JOB_COMPLETED - runs after every job on this runner.
# BrilliantTiger org runner rule (2026-12-22): a job that leaves files in its workspace fails.
#   left behind = everything git does not track (ignored files too: __pycache__, build output ...).
#                 If the workspace is not a repository: everything in it.
# To pass, the workflow deletes them itself in its last step:
#       - name: Remove what this job left behind
#         if: always()
#         run: git clean -ffdx
# When something is left: print the list, delete it for the runner, exit 1.
$ErrorActionPreference = 'Continue'
$W = $env:GITHUB_WORKSPACE
$left = @()
$stuck = @()
if ($W -and (($W -replace '\\', '/') -match '/_work/') -and (Test-Path -LiteralPath $W -PathType Container)) {
    if (Test-Path -LiteralPath (Join-Path $W '.git')) {
        $out = & git -c "safe.directory=*" -c core.quotepath=off -C $W ls-files --others --directory --no-empty-directory 2>$null
        if ($LASTEXITCODE -eq 0) { $left = @($out | Where-Object { $_ }) }
        else { Write-Host "leftover check: git could not read $W (checkout did not finish?) - not judged" }
    } else {
        $left = @(Get-ChildItem -LiteralPath $W -Force | ForEach-Object { $_.Name })
    }
    Get-ChildItem -LiteralPath $W -Force | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    $stuck = @(Get-ChildItem -LiteralPath $W -Force | ForEach-Object { $_.Name })
}
$T = $env:RUNNER_TEMP
if ($T -and (($T -replace '\\', '/') -match '/_work/_temp$') -and (Test-Path -LiteralPath $T -PathType Container)) {
    Get-ChildItem -LiteralPath $T -Force | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}
if ($left.Count -gt 0) {
    Write-Host "::error title=Job left files behind::$($left.Count) path(s) were left in the workspace. Delete them in the job's last step (if: always() -> git clean -ffdx)."
    Write-Host "Left behind in ${W}:"
    $left | Select-Object -First 200 | ForEach-Object { Write-Host "  $_" }
    if ($left.Count -gt 200) { Write-Host "  ... and $($left.Count - 200) more" }
    exit 1
}
if ($stuck.Count -gt 0) {
    Write-Host "::error title=Workspace could not be emptied::the runner could not delete: $(($stuck -join ' '))"
    exit 1
}
exit 0
