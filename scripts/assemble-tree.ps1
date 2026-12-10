param(
    [Parameter(Mandatory)] [string] $Binaries,
    [Parameter(Mandatory)] [string] $Core,
    [Parameter(Mandatory)] [string] $Bots,
    [Parameter(Mandatory)] [string] $Out,
    [string] $Manager = "",
    [string] $CoreSha = "unknown",
    [string] $BotsSha = "unknown",
    [string] $ScalingSha = "unknown",
    [string] $SquidSha = "unknown",
    [string] $SquidTag = "",
    [switch] $OmitPluginSdk
)
# Lays out the files of a release the way they sit in a server folder. Only shipped files: no configs the
# server owner edits (those are merged by the Manager), no databases.
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path "$Out/Core/configs/modules", "$Out/Core/reference", "$Out/Extras", "$Out/Licenses" | Out-Null

Copy-Item "$Binaries/worldserver.exe", "$Binaries/authserver.exe" "$Out/Core/" -Force
Get-ChildItem "$Binaries/*.dll" | Copy-Item -Destination "$Out/Core/" -Force
if (-not $OmitPluginSdk -and (Test-Path "$Binaries/plugin-sdk.zip")) {
    Copy-Item "$Binaries/plugin-sdk.zip" "$Out/Core/" -Force
}

Copy-Item "$Core/src/server/apps/worldserver/worldserver.conf.dist" "$Out/Core/configs/" -Force
Copy-Item "$Core/src/server/apps/authserver/authserver.conf.dist" "$Out/Core/configs/" -Force
# SQUID ships its own mod_ahbot.conf.dist for its auction house bot, which the CoA build does not load (the core's
# mod-ah-bot-plus owns that file name). Keep the core module's template.
Get-ChildItem "$Core/modules" -Directory | ForEach-Object {
    $module = $_.Name
    Get-ChildItem "$($_.FullName)/conf/*.dist" -ErrorAction SilentlyContinue |
        Where-Object { -not ($module -eq 'mod-playerbots' -and $_.Name -eq 'mod_ahbot.conf.dist') } |
        Copy-Item -Destination "$Out/Core/configs/modules/" -Force
}
Copy-Item "$Bots/module/conf/mod_coa_playerbots.conf.dist" "$Out/Core/configs/modules/" -Force
# The CoA compatibility settings live in the core, not in a module folder. They must be active: without CoA.Enable = 1
# the world server rejects the Ascension client's extension packets and drops the connection after login.
Copy-Item "$Core/src/server/coa/conf/coa.conf.dist" "$Out/Core/configs/modules/" -Force
python "$PSScriptRoot/package-mod-pbc.py" --module "$Core/modules/mod-pbc" --out $Out
if ($LASTEXITCODE -ne 0) { throw 'Playerbot Characters packaging failed.' }
# Both bot modules compile together, but SQUID starts disabled on a new installation.
$squidConfig = "$Out/Core/configs/modules/playerbots.conf.dist"
(Get-Content $squidConfig -Raw) -replace '(?m)^AiPlayerbot.Enabled\s*=\s*1\s*$', 'AiPlayerbot.Enabled = 0' |
    Set-Content $squidConfig -Encoding utf8
New-Item -ItemType Directory -Force -Path "$Out/Extras/SquidPlayerbots", "$Out/Scripts" | Out-Null
Copy-Item "$Core/modules/mod-playerbots/data/sql" "$Out/Extras/SquidPlayerbots/sql" -Recurse -Force
Copy-Item "$PSScriptRoot/manage.py", "$PSScriptRoot/squid_playerbots.py" "$Out/Scripts/" -Force
# The repack launcher in Rust, built from the same Manager revision as the release tools. The Manager uses it as the
# world supervisor; manage.py stays for older Managers.
$launcher = if ($Manager) { Join-Path $Manager 'target/release/coa-launcher.exe' } else { '' }
if ($Manager -and (Test-Path (Join-Path $Manager 'crates/coa-launcher/Cargo.toml'))) {
    if (-not (Test-Path $launcher)) { throw "The Manager revision has coa-launcher, but $launcher was not built." }
    Copy-Item $launcher "$Out/Scripts/coa-launcher.exe" -Force
}
@{ schema = 1; tag = $SquidTag; commit = $SquidSha } | ConvertTo-Json | Set-Content "$Out/Extras/SquidPlayerbots/release.json" -Encoding utf8NoBOM
$settingsJson = "$Core/modules/mod-playerbots/conf/playerbots.conf.settings.json"
if (Test-Path $settingsJson) { Copy-Item $settingsJson "$Out/Core/configs/modules/playerbots.conf.settings.json" -Force }
Copy-Item "$Core/modules/mod-playerbots/LICENSE" "$Out/Licenses/mod-playerbots-LICENSE.txt" -Force
Copy-Item "$Core/modules/mod-dungeon-clear/LICENSE" "$Out/Licenses/mod-dungeon-clear-LICENSE.txt" -Force
New-Item -ItemType Directory -Force -Path "$Out/Extras/DungeonClear" | Out-Null
Copy-Item "$Core/modules/mod-dungeon-clear/README.md" "$Out/Extras/DungeonClear/UPSTREAM-README.md" -Force
$external = Get-Content "$PSScriptRoot/../external-modules.json" -Raw | ConvertFrom-Json
Copy-Item "$PSScriptRoot/../external-modules.json" "$Out/Extras/DungeonClear/sources.json" -Force
$dungeonSha = $external.modules.'dungeon-clear'.sha
$pbcSha = $external.modules.'mod-pbc'.sha
$pipelineSha = & git -C "$PSScriptRoot/.." rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot identify the pipeline source for module patches.' }
# Every module reads configs/modules/<name>.conf. Ship an active copy of each .dist (created only when missing on
# install/update, never overwritten) so a fresh server runs with the documented defaults instead of warnings.
Get-ChildItem "$Out/Core/configs/modules/*.conf.dist" | ForEach-Object {
    Copy-Item $_.FullName ($_.FullName -replace '\.dist$', '') -Force
}
Copy-Item "$Bots/dist/reference/*" "$Out/Core/reference/" -Recurse -Force
if (Test-Path "$Core/modules/mod-coa-custom-races/data/dbc") {
    New-Item -ItemType Directory -Force -Path "$Out/Data/dbc_races" | Out-Null
    Copy-Item "$Core/modules/mod-coa-custom-races/data/dbc/*" "$Out/Data/dbc_races/" -Force
}
New-Item -ItemType Directory -Force -Path "$Out/Data/dbc" | Out-Null
Copy-Item "$Bots/reference/coa_missing_equipment_displays.txt" "$Out/Data/dbc/" -Force
Copy-Item "$Bots/addon/CoABotUI" "$Out/Extras/CoABotUI" -Recurse -Force
$manastormClient = "$Core/modules/mod-manastorm-endless/client"
if (Test-Path "$manastormClient/overlay") {
    New-Item -ItemType Directory -Force -Path "$Out/Extras/Manastorm" | Out-Null
    Copy-Item "$manastormClient/overlay" "$Out/Extras/Manastorm/overlay" -Recurse -Force
    Copy-Item "$manastormClient/Readme.txt" "$Out/Extras/Manastorm/UPSTREAM-README.txt" -Force
    @"
Matching client corrections for the included Manastorm module are in overlay/.
Keep their exact Interface/ paths when adding them to the client archive.
Alternatively, set Manastorm.ClientUIFixes = 15 in Core/configs/modules/manastorm-endless.conf
to send all four corrections from the server at login. Choose one method.
UPSTREAM-README.txt describes the source repository's archive builder.
"@ | Set-Content "$Out/Extras/Manastorm/README.txt" -Encoding utf8
}
# The offline bot factory: creates fully equipped bots straight in the database while the server is stopped.
New-Item -ItemType Directory -Force -Path "$Out/Extras/CoABotTools" | Out-Null
Copy-Item "$Bots/tools/offline_bot_factory.py" "$Out/Extras/CoABotTools/" -Force

# Licences and the pointer to the exact sources of what was compiled (AGPL/GPL source availability).
if ($Manager -and (Test-Path "$Manager/LICENSE")) { Copy-Item "$Manager/LICENSE" "$Out/Licenses/CoA-Server-Manager-AGPL-3.0.txt" -Force }
if (Test-Path "$Bots/LICENSE") { Copy-Item "$Bots/LICENSE" "$Out/Licenses/mod-coa-playerbots-AGPL-3.0.txt" -Force }
if (Test-Path "$Core/modules/mod-coa-content-scaling/LICENSE") { Copy-Item "$Core/modules/mod-coa-content-scaling/LICENSE" "$Out/Licenses/mod-coa-content-scaling-GPL-2.0.txt" -Force }
if (Test-Path "$Core/LICENSE") { Copy-Item "$Core/LICENSE" "$Out/Licenses/AzerothCore-fork-LICENSE.txt" -Force }
@"
CoA Server Manager - notice

Server binaries (Core\worldserver.exe, Core\authserver.exe) were built from:
  core  https://github.com/Corfirean/azerothcore-wotlk-coa   commit $CoreSha
  bots  https://github.com/Corfirean/mod-coa-playerbots       commit $BotsSha
  squid https://github.com/Zyth45/mod-playerbots             commit $SquidSha (with the CoA validation patch)
  dungeon-clear https://github.com/Zyth45/mod-dungeon-clear  commit $dungeonSha (with the CoA activation guard)
  mod-pbc https://github.com/deseven/mod-pbc                 commit $pbcSha (with the CoA database migration)
  patches https://github.com/Corfirean/coa-server-build/tree/$pipelineSha/patches
  scaling https://github.com/Corfirean/mod-coa-content-scaling commit $ScalingSha (with its TBC and WotLK content packs)
The core keeps its upstream licences (GPL-2.0-or-later for the MaNGOS-derived parts, AGPL-3.0 for AzerothCore-original
files); the bots module and CoA Server Manager are AGPL-3.0; the Content Scaling module is GPL-2.0; mod-pbc is distributed
under the Unlicense. The complete corresponding source is at the links above.

Custom races integration includes contributions from ilusixn and Kalibros / Esteria.

The bundled MySQL is GPL-2.0 (see MySQL-LICENSE.txt in this folder).

The game data in the Data folder (dbc, maps, vmaps, mmaps) comes from the discontinued Ascension "Conquest of Azeroth"
realm client and is not covered by any of the licences above.
"@ | Set-Content "$Out/Licenses/NOTICE.txt" -Encoding utf8

"assembled:"
Get-ChildItem $Out -Recurse -File | Measure-Object | ForEach-Object { "$($_.Count) files" }
