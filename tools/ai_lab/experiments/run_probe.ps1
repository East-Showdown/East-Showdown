[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$GameDirectory,
    [Parameter(Mandatory)][string]$Profile,
    [string]$CaptureDay,
    [string]$WorkingDirectory,
    [string]$ArchiveDirectory,
    [string]$FinishSignal,
    [string]$HourRecorderPython,
    [string]$DisplayHelperPython,
    [switch]$FastForward,
    [ValidateSet('DAILY','MONTHLY')][string]$AutosaveInterval = 'DAILY',
    [ValidateRange(30, 2147483647)][int]$TimeoutSeconds = 360
)

$ErrorActionPreference = 'Stop'
$game = (Resolve-Path -LiteralPath $GameDirectory).ProviderPath
$data = (Resolve-Path -LiteralPath $Profile).ProviderPath
$exe = Join-Path $game 'hoi4.exe'
if (-not $WorkingDirectory) { $WorkingDirectory = $game }
$work = (Resolve-Path -LiteralPath $WorkingDirectory).ProviderPath
if ($data -match '[\s-]') { throw 'Use a separate profile path without spaces or hyphens.' }
$wantedDay = $null
if ($CaptureDay) {
    if ($CaptureDay -notmatch '^\d{1,4}\.\d{1,2}\.\d{1,2}$') { throw 'Use a capture day such as 1936.3.31.' }
    $dateParts = $CaptureDay.Split('.') | ForEach-Object { [int]$_ }
    $wantedDay = '{0}.{1}.{2}' -f $dateParts[0], $dateParts[1], $dateParts[2]
} elseif (-not ($ArchiveDirectory -and $FinishSignal)) {
    throw 'A continuous run needs both an archive and a finish signal.'
}
$manifestPath = Join-Path $data 'ai-lab-probe.json'
$test = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
$seedPath = Join-Path $data 'save games\ailab_seed.hoi4'
$snapshotPath = Join-Path $data 'snapshot.hoi4'
$receiptPath = Join-Path $data 'probe-result.json'
$logs = Join-Path $data 'logs'
$privateSystemLog = Join-Path $logs 'system.log'
$ordinarySystemLog = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Paradox Interactive\Hearts of Iron IV\logs\system.log'
function Last-LogWrite {
    param([string]$Path)
    $log = Get-Item -LiteralPath $Path -ErrorAction SilentlyContinue
    if ($log) { return $log.LastWriteTimeUtc }
    return $null
}
function Get-ProbeHash {
    param([string]$Path)
    $inputStream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($algorithm.ComputeHash($inputStream)).Replace('-', '').ToLowerInvariant()
    } finally {
        $algorithm.Dispose()
        $inputStream.Dispose()
    }
}
$ordinaryLogWrite = Last-LogWrite -Path $ordinarySystemLog
if ($ArchiveDirectory) {
    $null = New-Item -ItemType Directory -Force -Path $ArchiveDirectory
}
if ((Test-Path -LiteralPath $snapshotPath) -or (Test-Path -LiteralPath $receiptPath)) {
    throw 'This profile has already been used. Create a new test profile.'
}
if (Get-Process -Name hoi4 -ErrorAction SilentlyContinue) { throw 'Another HOI4 process is running.' }

$arguments = @("-userdir=$data", '-debug', '-force_text_save', '-hands_off', '-noWorkshop', '-noasserts')
if ($DisplayHelperPython -and ($HourRecorderPython -or -not $ArchiveDirectory)) {
    throw 'Display toggles require a separate autosave run with an archive.'
}
if ($FastForward -and (-not $wantedDay -or -not $DisplayHelperPython -or $AutosaveInterval -ne 'DAILY')) {
    throw 'Fast forward requires a target day, daily autosaves and a Python helper.'
}
if ($AutosaveInterval -eq 'MONTHLY' -and $wantedDay -and $wantedDay -notmatch '\.1$') {
    throw 'Monthly benchmarks must end on the first day of a month.'
}
if ($HourRecorderPython) {
    $null = New-Item -ItemType Directory -Force -Path (Join-Path $data 'save games')
    $arguments += @('-start_speed=1', '-autosave=NEVER')
} else {
    $arguments += @('-start_speed=4', "-autosave=$AutosaveInterval", '-autosave_count=10')
}
if ($test.seed_sha256) {
    $seedHash = Get-ProbeHash $seedPath
    if ($seedHash -cne $test.seed_sha256) { throw 'Seed hash does not match the manifest.' }
    $arguments += '-start_save=ailab_seed'
} else {
    if ($test.country -cnotmatch '^[A-Z][A-Z0-9]{2}$') { throw 'Invalid country tag in test manifest.' }
    $arguments += "-start_tag=$($test.country)"
}

function Copy-MatchingAutosave {
    param([IO.FileInfo]$Save)

    # HOI4 rotates autosaves while the recorder reads the previous snapshot.
    # Keep the handle bound to the file but allow its name to change on Windows.
    if ($Save.Name -eq 'autosave_temp.hoi4') { return $null }
    try {
        $sharing = [IO.FileShare]::Read -bor [IO.FileShare]::Delete
        $inFile = [IO.File]::Open($Save.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, $sharing)
    }
    catch [IO.IOException] { return $null }
    catch [System.UnauthorizedAccessException] {
        # Windows can report access denied while the game deletes the oldest slot.
        # Only defer rotated copies. Access failures on the current save remain fatal.
        if ($Save.Name -match '^autosave_[0-9]+\.hoi4$') { return $null }
        throw
    }
    try {
        $bytes = [byte[]]::new(4096)
        $count = $inFile.Read($bytes, 0, $bytes.Length)
        $header = [Text.Encoding]::UTF8.GetString($bytes, 0, $count)
        if ($header -notmatch '^HOI4txt' -or $header -notmatch '(?m)^date="(\d+\.\d+\.\d+)\.(\d+)"') {
            return $null
        }
        $actualDay = $Matches[1]
        $actualDate = $actualDay + '.' + $Matches[2]
        if (-not $ArchiveDirectory -and $actualDay -ne $wantedDay) { return $null }
        if ($ArchiveDirectory) {
            $framePath = Join-Path $ArchiveDirectory ($actualDate + '.hoi4')
            if ((Test-Path -LiteralPath $framePath) -and $actualDay -ne $wantedDay) { return $null }
        }

        $inFile.Position = [Math]::Max(0, $inFile.Length - 256)
        $count = $inFile.Read($bytes, 0, 256)
        $tail = [Text.Encoding]::UTF8.GetString($bytes, 0, $count)
        if ($tail -notmatch 'checksum="[0-9a-f]+"\s*$') { return $null }
        if ($ArchiveDirectory -and -not (Test-Path -LiteralPath $framePath)) {
            $inFile.Position = 0
            $partial = $framePath + '.partial'
            $copy = [IO.File]::Open($partial, [IO.FileMode]::Create, [IO.FileAccess]::Write)
            try { $inFile.CopyTo($copy) } finally { $copy.Dispose() }
            [IO.File]::Move($partial, $framePath)
        }
        if ($actualDay -ne $wantedDay) { return $null }
        $inFile.Position = 0
        $outFile = [IO.File]::Open($snapshotPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        try { $inFile.CopyTo($outFile) }
        finally { $outFile.Dispose() }
        return $actualDate
    } finally { $inFile.Dispose() }
}

$receipt = [ordered]@{
    status = 'started'
    started_at = (Get-Date).ToString('o')
    executable_sha256 = Get-ProbeHash $exe
    probe = $test
    requested_day = $wantedDay
}
$reservation = [IO.File]::Open($receiptPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
$reservation.Dispose()
$process = $null
$displayWorker = $null
try {
    $process = Start-Process -FilePath $exe -WorkingDirectory $work -ArgumentList $arguments -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $data 'probe-stdout.txt') -RedirectStandardError (Join-Path $data 'probe-stderr.txt')
    $receipt.pid = $process.Id
    $receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receiptPath -Encoding utf8

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    if ($DisplayHelperPython) {
        while (-not (Test-Path -LiteralPath $privateSystemLog)) {
            if ($process.HasExited -or (Get-Date) -ge $deadline) { throw 'Missing benchmark game log.' }
            if ((Last-LogWrite -Path $ordinarySystemLog) -ne $ordinaryLogWrite) {
                throw 'HOI4 began writing the usual profile instead of the test profile.'
            }
            Start-Sleep -Milliseconds 200
        }
        $displayHelper = Join-Path $PSScriptRoot 'hourly.py'
        $options = @('-X', 'utf8', '-B', $displayHelper, '--accelerate', '--pid', $process.Id, '--profile', $data, '--archive', $ArchiveDirectory, '--timeout', [Math]::Min($TimeoutSeconds,240))
        if ($FastForward) { $options += @('--forward-to', $wantedDay) }
        if ($FastForward) {
            & $DisplayHelperPython @options
            if ($LASTEXITCODE -ne 0) { throw 'Could not configure fast forward.' }
        } else {
            # Start collecting immediately. The new-game dialogs can delay console
            # acknowledgement longer than the entire rotating autosave history.
            $displayArgs = foreach ($argument in $options) { '"' + $argument + '"' }
            $displayWorker = Start-Process -FilePath $DisplayHelperPython -ArgumentList $displayArgs -WindowStyle Hidden -PassThru `
                -RedirectStandardOutput (Join-Path $data 'display-stdout.txt') -RedirectStandardError (Join-Path $data 'display-stderr.txt')
        }
    }
    if ($HourRecorderPython) {
        while (-not (Test-Path -LiteralPath $privateSystemLog)) {
            if ($process.HasExited -or (Get-Date) -ge $deadline) { throw 'The private game log did not appear.' }
            if ((Last-LogWrite -Path $ordinarySystemLog) -ne $ordinaryLogWrite) {
                throw 'HOI4 began writing the usual profile instead of the test profile.'
            }
            if ($FinishSignal -and (Test-Path -LiteralPath $FinishSignal)) { break }
            Start-Sleep -Milliseconds 200
        }
        $helper = Join-Path $PSScriptRoot 'hourly.py'
        $helperArgs = @('-X','utf8','-B',$helper,'--pid',$process.Id,'--profile',$data,
                        '--archive',$ArchiveDirectory,'--timeout',$TimeoutSeconds)
        $published = Join-Path (Split-Path -Parent $ArchiveDirectory) 'positions'
        if (Test-Path -LiteralPath $published -PathType Container) { $helperArgs += @('--published',$published) }
        if ($wantedDay) { $helperArgs += @('--day',$wantedDay) }
        if ($FinishSignal) { $helperArgs += @('--finish',$FinishSignal) }
        & $HourRecorderPython @helperArgs
        if ($LASTEXITCODE -ne 0) { throw 'Hourly recording failed. See the preceding recorder error.' }
        if (Test-Path -LiteralPath (Join-Path $data 'stop.request')) { throw 'Series stopped.' }
        $latest = Get-ChildItem -LiteralPath $ArchiveDirectory -Filter '*.hoi4' -File |
            Sort-Object { [version]$_.BaseName } -Descending | Select-Object -First 1
        if ($latest) {
            $receipt.status = 'captured'
            $receipt.observed_date = $latest.BaseName
            $receipt.snapshot_sha256 = Get-ProbeHash $latest.FullName
            $receipt.finished_manually = -not $wantedDay
        } else {
            $receipt.status = 'stopped'
        }
    }
    $recording = $false
    while (-not $HourRecorderPython -and ($recording -or (Get-Date) -lt $deadline)) {
        if (Test-Path -LiteralPath (Join-Path $data 'stop.request')) { throw 'Series stopped.' }
        if ($process.HasExited) { throw "The owned HOI4 process exited with $($process.ExitCode)." }
        if (-not (Test-Path -LiteralPath $privateSystemLog) -and (Last-LogWrite -Path $ordinarySystemLog) -ne $ordinaryLogWrite) {
            throw 'HOI4 began writing the usual profile instead of the test profile.'
        }
        $saveDir = Join-Path $data 'save games'
        $candidates = Get-ChildItem -LiteralPath $saveDir -Filter 'autosave*.hoi4' -File -ErrorAction SilentlyContinue
        foreach ($save in $candidates) {
            $actualDate = Copy-MatchingAutosave -Save $save
            if ($actualDate) {
                $receipt.status = 'captured'
                $receipt.observed_date = $actualDate
                $receipt.snapshot_sha256 = Get-ProbeHash $snapshotPath
                break
            }
        }
        if ($receipt.status -eq 'captured') { break }
        if (-not $wantedDay) {
            if (-not $recording -or (Test-Path -LiteralPath $FinishSignal)) {
                $last = Get-ChildItem -LiteralPath $ArchiveDirectory -Filter '*.hoi4' -File |
                    Sort-Object { [version]$_.BaseName } -Descending | Select-Object -First 1
                $recording = [bool]$last
            }
            if (Test-Path -LiteralPath $FinishSignal) {
                if ($last) {
                    $receipt.status = 'captured'
                    $receipt.observed_date = $last.BaseName
                    $receipt.snapshot_sha256 = Get-ProbeHash $last.FullName
                    $receipt.finished_manually = $true
                } else {
                    $receipt.status = 'stopped'
                }
                break
            }
        }
        Start-Sleep -Milliseconds 500
    }
    if ($receipt.status -notin @('captured','stopped')) { throw 'No complete autosave was found before the timeout.' }
} catch {
    $receipt.status = 'failed'
    $receipt.error = $_.Exception.Message
    throw
} finally {
    if ($displayWorker) {
        if (-not $displayWorker.HasExited) {
            try { $displayWorker.Kill() } catch [InvalidOperationException] { if (-not $displayWorker.HasExited) { throw } }
            $displayWorker.WaitForExit(5000) | Out-Null
        }
        $receipt.display_helper_exit = $displayWorker.ExitCode
    }
    if ($process -and -not $process.HasExited) {
        try { $process.Kill() }
        catch [InvalidOperationException] { if (-not $process.HasExited) { throw } }
        $process.WaitForExit(5000) | Out-Null
    }
    $receipt.isolated_system_log = Test-Path -LiteralPath $privateSystemLog -PathType Leaf
    $receipt.finished_at = (Get-Date).ToString('o')
    $receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receiptPath -Encoding utf8
}
Get-Content -LiteralPath $receiptPath -Raw
