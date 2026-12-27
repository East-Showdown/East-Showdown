[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$RunRoot,
    [string]$GameDirectory = 'C:\HOI4Host',
    [string]$ModDirectory = 'C:\EastShowdownHost',
    [ValidateSet('jan','apr','sep','jun')][string[]]$Scenarios = @('jan','apr','sep','jun'),
    [switch]$ExerciseNatoHelp,
    [int]$TimeoutSeconds = 360
)

$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $RunRoot) { throw 'Use a fresh directory for each timeline test.' }
if (Get-Process -Name hoi4 -ErrorAction SilentlyContinue) { throw 'Close the guest HOI4 window before testing.' }
$null = New-Item -ItemType Directory -Path $RunRoot
$utf8 = New-Object System.Text.UTF8Encoding($false)
$descriptor = [IO.File]::ReadAllText((Join-Path $ModDirectory 'descriptor.mod'))
$descriptor = [regex]::Replace($descriptor, '(?m)^\s*path\s*=.*$', '')
$descriptor += "`npath=""$($ModDirectory.Replace('\','/'))""`n"
$overlayDescriptor = "name=""Scenario Timeline Test""`nsupported_version=""1.20.*""`nreplace_path=""common/bookmarks""`n"
$cases = [ordered]@{
    jan = @{ file = 'EAST_SHOWDOWN_2022_01_01.txt'; day = '2022.1.26'; ids = @() }
    apr = @{ file = 'EAST_SHOWDOWN_2022_04_15.txt'; day = '2022.4.22'; ids = @(11010003,15800602,15800903,36988001,36988002,36988101,36988102,36988201) }
    sep = @{ file = 'EAST_SHOWDOWN_2022_09_06.txt'; day = '2022.9.8'; ids = @(27802401,27807302,27806501,27806701,15800602,15800903,88900087,88900088,88900089,88900090,88900091,88900092,36988001,36988002,36988101,36988102,36988201) }
    jun = @{ file = 'EAST_SHOWDOWN_2023_06_01.txt'; day = '2023.6.8'; ids = @((11000302..11000310) + @(11000320,11002107,15501004,15501010,15501065,15501015,15501054,15501031,15501066,27802401,27807302,24007202,24007203,15800602,15800903) + (88900087..88900092)) }
}

$probe = @'
on_actions = {
    on_daily_BOR = {
        effect = {
            log = "ES-TIMELINE-TEST [GetDateText] scenario=[?global.SCENARIO_SELECTED|.0] kakhovka_hp=[?global.dnipro_obj_current_hp^21|.0]"
            644 = { log = "ES-TIMELINE-TEST operating_generators=[?energy_hydro_power_plant_operating_units|.0]" }
            WGN = {
                if = { limit = { has_country_flag = WGN_mali_operation_is_on } log = "ES-TIMELINE-TEST Mali active" }
                if = { limit = { has_country_flag = WGN_mikhail_mizintsev_PMC_commander } log = "ES-TIMELINE-TEST Mizintsev available in Wagner" }
            }
            if = { limit = { has_global_flag = es_calendar_WGN_52 } log = "ES-TIMELINE-TEST Mali calendar fired" }
            if = {
                limit = { country_exists = DPR DPR = { has_country_flag = DPR_lessons_of_war_completed } }
                log = "ES-TIMELINE-TEST DPR lessons complete"
            }
            UKR = {
                if = { limit = { has_country_flag = UKR_andriy_biletsky_available } log = "ES-TIMELINE-TEST Biletsky available" }
                if = { limit = { has_country_flag = UKR_denys_prokopenko_available } log = "ES-TIMELINE-TEST Prokopenko available" }
            }
        }
    }
}
'@

$results = @()
foreach ($key in $Scenarios) {
    $case = $cases[$key]
    $profile = Join-Path $RunRoot $key
    $mod = Join-Path $profile 'mod\timelineprobe'
    $null = New-Item -ItemType Directory -Force -Path (Join-Path $mod 'common\bookmarks'), (Join-Path $mod 'common\on_actions')
    [IO.File]::WriteAllText((Join-Path $profile 'mod\east.mod'), $descriptor, $utf8)
    [IO.File]::WriteAllText((Join-Path $profile 'mod\timelineprobe.mod'), $overlayDescriptor + 'path="mod/timelineprobe"', $utf8)
    [IO.File]::WriteAllText((Join-Path $mod 'descriptor.mod'), $overlayDescriptor, $utf8)
    Copy-Item -LiteralPath (Join-Path $ModDirectory ("common\bookmarks\" + $case.file)) -Destination (Join-Path $mod ('common\bookmarks\' + $case.file))
    [IO.File]::WriteAllText((Join-Path $mod 'common\on_actions\zzzz_timeline_probe.txt'), $probe, $utf8)
    if ($ExerciseNatoHelp -and $key -eq 'jan') {
        # Exercise the three actual OOBs in an isolated test, without changing the mod.
        $natoProbe = @'
on_actions = {
    on_daily_NTO = {
        effect = {
            if = {
                limit = { NOT = { has_country_flag = es_timeline_test_nato_help } }
                set_country_flag = es_timeline_test_nato_help
                load_oob = POL_NTO_help
                load_oob = POL_NTO_help2
                load_oob = POL_NTO_help3
                log = "ES-TIMELINE-TEST NATO help OOBs exercised"
            }
        }
    }
}
'@
        [IO.File]::WriteAllText((Join-Path $mod 'common\on_actions\zzzz_timeline_nato_probe.txt'), $natoProbe, $utf8)
    }
    [IO.File]::WriteAllText((Join-Path $profile 'dlc_load.json'), (@{ disabled_dlcs = @(); enabled_mods = @('mod/east.mod','mod/timelineprobe.mod') } | ConvertTo-Json -Compress), $utf8)
    [IO.File]::WriteAllText((Join-Path $profile 'ai-lab-probe.json'), (@{ country = 'RUS'; mode = 'series'; seed_sha256 = $null } | ConvertTo-Json -Compress), $utf8)
    $settings = @'
graphics={
 size={ x=1280 y=720 }
 fullScreen=no
 borderless=no
 gui_scale=1.0
}
language="l_english"
master_volume=0
music_volume=0
autosave_tocloud=no
'@
    [IO.File]::WriteAllText((Join-Path $profile 'settings.txt'), $settings, $utf8)
    $result = [ordered]@{ scenario = $key; requested_date = $case.day; status = 'started'; profile = $profile }
    try {
        & (Join-Path $ModDirectory 'tools\ai_lab\experiments\run_probe.ps1') -GameDirectory $GameDirectory -Profile $profile -CaptureDay $case.day -TimeoutSeconds $TimeoutSeconds
        $save = Join-Path $profile 'snapshot.hoi4'
        if (-not (Test-Path -LiteralPath $save)) { throw 'No completed test save.' }
        $result.header = (Get-Content -LiteralPath $save -TotalCount 8) -join "`n"
        $idSet = [System.Collections.Generic.HashSet[int]]::new()
        foreach ($match in Select-String -LiteralPath $save -Pattern '^\s*script_id=(\d+)') {
            [void]$idSet.Add([int]$match.Matches[0].Groups[1].Value)
        }
        $result.missing_ids = @($case.ids | Where-Object { -not $idSet.Contains($_) })
        $result.present_ids = @($case.ids | Where-Object { $idSet.Contains($_) })
        $result.checks_passed = $result.missing_ids.Count -eq 0
        if ($ExerciseNatoHelp -and $key -eq 'jan') {
            $result.nato_help_unit_names = @(Select-String -LiteralPath $save -Pattern 'override="NATO peacekeeping brigade').Count
            $result.checks_passed = $result.checks_passed -and ($result.nato_help_unit_names -eq 30)
        }
        if ($key -eq 'jun') {
            $result.africa_military_personnel = @(
                Select-String -LiteralPath $save -Pattern 'map_africa_military_personnel_pool_indexes\^[0127]=' |
                    ForEach-Object { $_.Line.Trim() }
            )
        }
        $result.status = 'captured'
    } catch {
        $result.status = 'failed'
        $result.error = $_.Exception.Message
    }
    $gameLog = Join-Path $profile 'logs\game.log'
    if (Test-Path -LiteralPath $gameLog) {
        $result.timeline = @(Select-String -LiteralPath $gameLog -Pattern 'ES-TIMELINE-TEST' | ForEach-Object Line)
    }
    $results += [pscustomobject]$result
    $results | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $RunRoot 'results.json') -Encoding utf8
}
