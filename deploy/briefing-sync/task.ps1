# Windows PowerShell 5.1. Run as the owner, without elevation.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('Secrets','Install','Enable','Disable','Status','Remove','Run')]
    [string]$Action,
    [string]$Python,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$name = 'TraderBridge-BriefingSync'
$dir = Join-Path $env:LOCALAPPDATA 'TraderBridge-BriefingSync'
$config = Join-Path $dir 'sync.json'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
switch ($Action) {
    'Secrets' {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        foreach ($key in @('BRIEFING_OWNER_PASSWORD','BRIEFING_GITHUB_TOKEN')) {
            Read-Host $key -AsSecureString | ConvertFrom-SecureString |
                Set-Content -Encoding ASCII -Path (Join-Path $dir $key)
        }
    }
    'Install' {
        $Python = (Resolve-Path -LiteralPath $Python).Path
        $cfg = Get-Content -Raw -Encoding UTF8 $config | ConvertFrom-Json
        $times = @('09:00','15:00')
        if ($null -ne $cfg.pull_times) { $times = @($cfg.pull_times) }
        if ($times.Count -ne 2 -or $times[0] -ge $times[1]) { throw 'Invalid pull_times' }
        $triggers = foreach ($clock in $times) {
            if ($clock -notmatch '^([01][0-9]|2[0-3]):[0-5][0-9]$') { throw 'Invalid time' }
            $trigger = New-ScheduledTaskTrigger -Daily -At '00:00'
            $trigger.StartBoundary = "2024-01-01T${clock}:00+08:00"
            $trigger
        }
        $triggers += New-ScheduledTaskTrigger -AtLogOn -User $user
        $arguments = '-NoProfile -NonInteractive -File "{0}" -Action Run -Python "{1}"' -f $PSCommandPath,$Python
        if ($Apply) { $arguments += ' -Apply' }
        $job = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $arguments -WorkingDirectory $root
        $settings = New-ScheduledTaskSettingsSet -Disable -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $name -Action $job -Trigger $triggers -Principal $principal -Settings $settings
    }
    'Enable' { Enable-ScheduledTask -TaskName $name }
    'Disable' { Disable-ScheduledTask -TaskName $name }
    'Remove' { Unregister-ScheduledTask -TaskName $name -Confirm }
    'Status' {
        Get-ScheduledTask -TaskName $name | Select-Object TaskName,State,Triggers
        Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime,LastTaskResult,NextRunTime
        $log = Join-Path $dir 'last.log'
        if (Test-Path $log) { Get-Content -Tail 12 $log }
    }
    'Run' {
        Set-Location -LiteralPath $root
        try {
            foreach ($key in @('BRIEFING_OWNER_PASSWORD','BRIEFING_GITHUB_TOKEN')) {
                $secret = Get-Content -Raw (Join-Path $dir $key)
                $secure = ConvertTo-SecureString -String ($secret.Trim())
                [Environment]::SetEnvironmentVariable($key, ([PSCredential]::new('local',$secure)).GetNetworkCredential().Password, 'Process')
            }
            $cli = @('-m','briefing_sync',$config,'--scheduled')
            if ($Apply) { $cli += '--apply' }
            $output = & $Python @cli
            $code = $LASTEXITCODE
            if ($output -notcontains 'already_running') {
                $output | Set-Content -Encoding UTF8 (Join-Path $dir 'last.log')
            }
            $output
            exit $code
        } finally {
            Remove-Item Env:BRIEFING_OWNER_PASSWORD,Env:BRIEFING_GITHUB_TOKEN -ErrorAction SilentlyContinue
        }
    }
}
