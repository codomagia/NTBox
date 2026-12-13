# Mozilla Firefox 158.0.1 x64 с прямым запуском

Результат — отдельная папка с запуском через `App\firefox.exe` без `Start.exe`.
Рецепт использует `named-export` через x64-переходник `App\VCRUNTIME140_1.dll`
с привязкой к `App/mozglue.dll!jemalloc_set_main_thread`. Для обычной сборки с
лаунчером есть [отдельный рецепт](../../recipes/FIREFOX_START.md).

Почему именно `VCRUNTIME140_1.dll` + `mozglue.dll`: `firefox.exe` не импортирует
`DWRITE.dll` и `VERSION.dll` напрямую, `SHLWAPI.dll` заблокирована в `KnownDLLs`,
а `xul.dll` загружается после `SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32)`,
из-за чего локальные `App\DWRITE.dll` и `App\VERSION.dll` игнорируются. При этом
`firefox.exe` статически импортирует `VCRUNTIME140_1.dll` (3 экспорта, нет в
`KnownDLLs`) и `mozglue.dll` (уже в памяти при старте процесса).

## 1. Подготовь исходные файлы и переходник

Возьми [официальный установщик Firefox 158.0.1 x64](../../recipes/FIREFOX_START.md#входные-файлы)
и распакуй его параметром `/ExtractDir=<абсолютный путь>` (нужен каталог `core`
с `firefox.exe` и `application.ini`).

Собери NTBox по [руководству](../../management/PREPARATION.md), затем собери
x64-переходник `VCRUNTIME140_1.dll` из корня исходников NTBox:

```powershell
python -B scripts/build_proxy.py --arch x64 --dll-name VCRUNTIME140_1.dll `
  --definition src/runtime/bootstrap/vcruntime140_1.def `
  --export-wrapper src/runtime/bootstrap/vcruntime140_1.c `
  --entry-mode named-export
```

## 2. Создай профиль и собери портативку

Запусти следующий блок из корня собранных исходников NTBox. Укажи распакованный
каталог `core`, новый исходник для подготовки в `Lab` и новый каталог результата
в `Portables`.

```powershell
$ErrorActionPreference = 'Stop'
$checkout = (Get-Location).Path
$extractedCore = '<путь к распакованной папке core Firefox>'
$source = '<новый каталог исходника в Lab>'
$output = '<новый каталог результата в Portables>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
$adapter = Join-Path $checkout 'artifacts\runtime\proxy-x64\named-export\VCRUNTIME140_1.dll'

if ((Test-Path -LiteralPath $source) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose new source and output directories'
}
foreach ($file in @((Join-Path $extractedCore 'firefox.exe'), (Join-Path $extractedCore 'vcruntime140_1.dll'), (Join-Path $extractedCore 'mozglue.dll'), $adapter, $cli, $backend)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
New-Item -ItemType Directory -Path $source | Out-Null
$app = Join-Path $source 'App'
Copy-Item -LiteralPath $extractedCore -Destination $app -Recurse
Move-Item -LiteralPath (Join-Path $app 'vcruntime140_1.dll') -Destination (Join-Path $app 'ntbox_vcruntime140_1.dll') -Force
Copy-Item -LiteralPath $adapter -Destination (Join-Path $app 'VCRUNTIME140_1.dll') -Force

$distDir = Join-Path $app 'distribution'
New-Item -ItemType Directory -Path $distDir -Force | Out-Null
[IO.File]::WriteAllText(
    (Join-Path $distDir 'policies.json'),
    '{"policies":{"DisableAppUpdate":true,"DisableDefaultBrowserAgent":true,"DontCheckDefaultBrowser":true}}',
    [Text.UTF8Encoding]::new($false)
)

& $python -B (Join-Path $checkout 'src\management\tools\bundle.py') init $source --exe App/firefox.exe --id 'Firefox 158.0.1 x64 direct DLL'
if ($LASTEXITCODE -ne 0) { throw 'NTBox init failed' }

$toml = @'
version = 1

[application]
id = "Firefox 158.0.1 x64 direct DLL"
executable = "App/firefox.exe"
working_directory = "App"
arguments = []
mode = "portable"
children = "inherit"
bootstrap = "named-export"
bootstrap_dll = "App/VCRUNTIME140_1.dll"
bootstrap_module = "App/mozglue.dll"
bootstrap_export = "jemalloc_set_main_thread"

[processes]
restricted_token = "host"

[storage]
payload = "App"
state = ".ntbox/state"
logs = ".ntbox/logs"

[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = [
  'HKEY_CURRENT_USER\Software\Mozilla\Firefox',
  'HKEY_CURRENT_USER\Software\Mozilla\Mozilla Firefox',
  'HKEY_LOCAL_MACHINE\Software\Mozilla\Firefox',
  'HKEY_LOCAL_MACHINE\Software\Mozilla\Mozilla Firefox',
]

[[redirects]]
source = '%APPDATA%\Mozilla\Firefox'
target = '.ntbox/state/roaming'

[[redirects]]
source = '%LOCALAPPDATA%\Mozilla\Firefox'
target = '.ntbox/state/local'

[[redirects]]
source = '%LOCALAPPDATA%\Mozilla\updates'
target = '.ntbox/state/updates'

[[redirects]]
source = '%PROGRAMDATA%\Mozilla'
target = '.ntbox/state/programdata'
'@
[IO.File]::WriteAllText((Join-Path $source 'ntbox.toml'), $toml, [Text.UTF8Encoding]::new($false))

& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'NTBox package failed' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'NTBox check failed' }
```

## 3. Проверь прямой запуск

1. Убедись, что есть `.ntbox/bootstrap.bin`, `App/VCRUNTIME140_1.dll` и
   `App/ntbox_vcruntime140_1.dll`. Запусти `App\firefox.exe` из рабочей папки
   `App` без аргументов и без `Start.exe`.
2. Проверь отчёт `.ntbox/reports/proxy-bootstrap-*.json`. Для основного процесса
   ожидаются `mode: "proxy-named-export"`, `stage: 4` и `status: 0`.
3. На локальной тестовой странице запиши `localStorage`, закрой окно, дождись
   выхода процесса и повтори запуск после переноса комплекта в другой путь.
4. Сравни `%APPDATA%\Mozilla\Firefox`, `%LOCALAPPDATA%\Mozilla\Firefox`,
   `%LOCALAPPDATA%\Mozilla\updates`, `%PROGRAMDATA%\Mozilla`, ветки Mozilla и
   `Run` в реестре, а также задачи планировщика до запуска и после завершения.

**Проверено в ВМ.** На тестовой сборке прямой запуск `App\firefox.exe` завершился
с кодом `0`, отчёт показал `mode: "proxy-named-export"`, `stage: 4`, `status: 0`,
в `.ntbox\state` создалось 60 элементов. Новых файлов в проверенных путях
AppData/ProgramData, ветках реестра, `Run` и задачах планировщика не появилось.
Длительный интерактивный сеанс с сохранением `localStorage` и переносом папки
отдельно не проверялись.
