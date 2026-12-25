# Runs ONLY on disposable GitHub-hosted CI; never on a developer/user machine.
param(
    [Parameter(Mandatory=$true)][string]$SetupPath,
    [Parameter(Mandatory=$true)][string]$ReportPath
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'CI smoke may only run on a disposable GitHub-hosted runner.'
}
$install = Join-Path $env:LOCALAPPDATA 'Programs\CASTIEL'
$profile = Join-Path $env:LOCALAPPDATA 'CASTIEL'
$model = Join-Path $profile 'models\qwen3-0.6b-q4_k_m.gguf'
$exe = Join-Path $install 'app\CASTIEL.exe'
$server = Join-Path $install 'app\_internal\tools\llama.cpp\llama-server.exe'
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\CASTIEL'
$sha = '9acfc1e001311f34b4252001b626f2e466d592a42065f66571bff3790d4e1b14'
if ((Test-Path $install) -or (Test-Path $profile) -or (Test-Path $registry)) {
    throw 'Runner has an existing CASTIEL installation. Refusing to modify it.'
}
$report = @()
function Install-Castiel {
    $p = Start-Process -FilePath $SetupPath -ArgumentList '/S' -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Setup failed: $($p.ExitCode)" }
    foreach ($path in @($exe,$server,$model,$registry)) {
        if (-not (Test-Path $path)) { throw "Missing installed path: $path" }
    }
    if ((Get-FileHash $model -Algorithm SHA256).Hash.ToLowerInvariant() -ne $sha) {
        throw 'Installed model hash mismatch.'
    }
}
Install-Castiel
$report += 'Clean silent per-user production installer / model SHA256 / uninstall registration: PASS'
# Start the actual packaged runtime with explicit local GGUF. No --hf-repo or network download.
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback,0)
$listener.Start(); $port = $listener.LocalEndpoint.Port; $listener.Stop()
$log = Join-Path $env:RUNNER_TEMP 'castiel-llama-ci.log'
$err = Join-Path $env:RUNNER_TEMP 'castiel-llama-ci-error.log'
$arguments = @('--model', ('"{0}"' -f $model), '--host','127.0.0.1','--port',"$port",'--ctx-size','1024','--parallel','1','--threads','2','--jinja')
$proc = Start-Process -FilePath $server -ArgumentList $arguments -WorkingDirectory (Split-Path $server) -PassThru -RedirectStandardOutput $log -RedirectStandardError $err
try {
    $ready = $false
    for ($i=0;$i -lt 90;$i++) {
        $proc.Refresh()
        if ($proc.HasExited) { throw "Runtime stopped: $($proc.ExitCode)" }
        try {
            $health = Invoke-WebRequest "http://127.0.0.1:$port/health" -TimeoutSec 2
            if ($health.StatusCode -eq 200) { $ready=$true;break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw 'Real packaged llama.cpp failed to start.' }
    $body = @{messages=@(@{role='user';content='Reply with the word hello.'});max_tokens=8;temperature=0.1;chat_template_kwargs=@{enable_thinking=$false}} | ConvertTo-Json -Depth 6
    $reply = Invoke-RestMethod "http://127.0.0.1:$port/v1/chat/completions" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 120
    if (-not $reply.choices -or -not $reply.choices[0].message) { throw 'Invalid local model reply' }
    $report += 'Actual installed llama-server + GGUF, local completion endpoint: PASS'
} finally {
    $proc.Refresh()
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
}
# Frozen GUI process should start without crashing. The interactive desktop is not available on CI.
$env:QT_QPA_PLATFORM = 'offscreen'
$gui = Start-Process -FilePath $exe -PassThru
try {
    Start-Sleep -Seconds 6
    $gui.Refresh()
    if ($gui.HasExited) { throw "Frozen GUI exited unexpectedly ($($gui.ExitCode))" }
    $report += 'Frozen Qt process starts without immediate crash (headless; not interactive UX): PASS'
} finally {
    $gui.Refresh()
    if (-not $gui.HasExited) { Stop-Process -Id $gui.Id -Force; $gui.WaitForExit() }
    Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
}
# Production update/uninstall must preserve the separate private workspace.
$sentinel = Join-Path $profile 'data\ci-qa.txt'
Set-Content -LiteralPath $sentinel -Value 'synthetic CI persistence check' -Encoding UTF8
Install-Castiel
if (-not (Test-Path $sentinel)) { throw 'Update lost workspace data.' }
$uninstall = Join-Path $install 'Uninstall.exe'
$un = Start-Process -FilePath $uninstall -ArgumentList '/S' -Wait -PassThru
if ($un.ExitCode -ne 0) { throw "Uninstall failed: $($un.ExitCode)" }
for ($i=0; $i -lt 30 -and ((Test-Path $exe) -or (Test-Path $registry));$i++) { Start-Sleep -Seconds 1 }
if ((Test-Path $exe) -or (Test-Path $registry)) { throw 'Uninstall left application or registration.' }
if (-not (Test-Path $sentinel) -or (Get-FileHash $model -Algorithm SHA256).Hash.ToLowerInvariant() -ne $sha) {
    throw 'Uninstall lost workspace or model.'
}
$report += 'Repeat install + uninstall, profile sentinel and model hash preserved: PASS'
$report += 'Interactive Shimeji/Qt UX, non-AVX CPU and true offline manually verified separately; CI is not a substitute.'
$report | Tee-Object -FilePath $ReportPath
