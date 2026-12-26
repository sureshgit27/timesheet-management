# Register a daily task for the current Windows user; Docker Desktop must be running.
[CmdletBinding()]
param(
    [ValidateSet("local", "production")][string]$Stack = "local",
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$At = "02:00",
    [string]$BackupDir = (Join-Path $HOME "timesheet-backups"),
    [ValidateRange(1,3650)][int]$RetainDays = 30,
    [ValidateRange(1,3650)][int]$KeepLast = 7,
    [switch]$EnableRetention
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$script = Join-Path $PSScriptRoot "mysql_backup.py"
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop).Source
$docker = (Get-Command docker.exe -CommandType Application -ErrorAction Stop).Source
$destination = [IO.Path]::GetFullPath($BackupDir)
if ($destination.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or
    $destination.StartsWith($root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "Backup destination must be outside the Git repository."
}
$taskName = "Timesheet-MySQL-Backup-$Stack"
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw "Task already exists. Review or edit it in Task Scheduler; not overwritten."
}

# Quote absolute paths including spaces. No passwords are included.
$arguments = '"{0}" --stack {1} --backup-dir "{2}" --docker-exe "{3}" backup' -f $script,$Stack,$destination,$docker
if ($EnableRetention) {
    $arguments += " --retain-days $RetainDays --keep-last $KeepLast"
}
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($At,"HH:mm",[Globalization.CultureInfo]::InvariantCulture))
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 5)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Daily verified Timesheet MySQL logical backup" | Out-Null
Write-Host "Registered $taskName at $At local time. Current Windows user must be signed in and Docker Desktop running."
