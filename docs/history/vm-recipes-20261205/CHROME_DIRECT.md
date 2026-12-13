# Google Chrome 158.0.8127.108 x64 с прямым запуском

Результат — отдельная папка с запуском через `App\chrome.exe` без `Start.exe`.
Рецепт использует `export-proxy` через `App\VERSION.dll` для тестовой Windows x64.
Для обычной установки с лаунчером есть [отдельный рецепт](../../recipes/CHROME_START.md).

Почему именно `VERSION.dll`: `chrome.exe` и `chrome_elf.dll` импортируют `VERSION.dll`
напрямую при старте процесса, тогда как `DWrite.dll` импортирует только
`158.0.8127.108\chrome.dll` уже после инициализации Crashpad. Переходник `VERSION.dll`
активирует рантайм NTBox до создания `Crashpad\settings.dat` на хосте.

## 1. Подготовь исходные файлы и переходник

Возьми [официальный Chrome Enterprise x64 MSI и контрольную сумму](../../recipes/CHROME_START.md#входные-файлы).
Установи браузер штатно в `C:\Program Files\Google\Chrome\Application` или используй
уже полученный неизменённый каталог `Application` версии `158.0.8127.108`.

Собери NTBox по [руководству](../../management/PREPARATION.md), затем собери x64-переходник
`VERSION.dll` из корня исходников NTBox:

```powershell
python -B scripts/build_proxy.py --arch x64 --dll-name VERSION.dll `
  --definition src/runtime/bootstrap/version.def `
  --export-wrapper src/runtime/bootstrap/version.c `
  --entry-mode export-proxy
```

## 2. Создай профиль и собери портативку

Запусти следующий блок из корня собранных исходников NTBox. Укажи каталог
`Application`, новый исходник для подготовки в `Lab` и новый каталог результата
в `Portables`.

```powershell
$ErrorActionPreference = 'Stop'
$checkout = (Get-Location).Path
$installed = 'C:\Program Files\Google\Chrome\Application'
$source = '<новый каталог исходника в Lab>'
$output = '<новый каталог результата в Portables>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
$adapter = Join-Path $checkout 'artifacts\runtime\proxy-x64\VERSION.dll'

if ((Test-Path -LiteralPath $source) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose new source and output directories'
}
foreach ($file in @((Join-Path $installed 'chrome.exe'), (Join-Path $installed '158.0.8127.108\chrome.dll'), $adapter, $cli, $backend)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
New-Item -ItemType Directory -Path $source | Out-Null
$app = Join-Path $source 'App'
Copy-Item -LiteralPath $installed -Destination $app -Recurse
Copy-Item -LiteralPath $adapter -Destination (Join-Path $app 'VERSION.dll')

& $python -B (Join-Path $checkout 'src\management\tools\bundle.py') init $source --exe App/chrome.exe --id 'Chrome 158.0.8127.108 VERSION.dll direct'
if ($LASTEXITCODE -ne 0) { throw 'NTBox init failed' }

$toml = @'
version = 1

[application]
id = "Chrome 158.0.8127.108 VERSION.dll direct"
executable = "App/chrome.exe"
working_directory = "App"
arguments = []
mode = "portable"
children = "inherit"
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"

[storage]
payload = "App"
state = ".ntbox/state-profile"
logs = ".ntbox/logs"

[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = ['HKEY_CURRENT_USER\Software\Google\Chrome']

[[redirects]]
source = '%LOCALAPPDATA%\Google\Chrome\User Data'
target = '.ntbox/state-profile/User Data'

[processes]
restricted_token = "host"
prefer_system32 = true
'@
[IO.File]::WriteAllText((Join-Path $source 'ntbox.toml'), $toml, [Text.UTF8Encoding]::new($false))

& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'NTBox package failed' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'NTBox check failed' }
```

## 3. Проверь прямой запуск

1. Запусти `App\chrome.exe` из рабочей папки `App` без аргументов и без `Start.exe`.
2. Проверь отчёт `.ntbox/reports/proxy-bootstrap-*.json`. Для основного процесса
   ожидаются `mode: "proxy-export"`, `stage: 4` и `status: 0`.
3. На локальной тестовой странице запиши `localStorage`, закрой окно, дождись
   выхода процесса и повтори запуск. Повтори проверку после переноса комплекта
   в другой путь.
4. Сравни `%LOCALAPPDATA%\Google\Chrome\User Data` (включая `Crashpad`),
   `HKCU\Software\Google\Chrome`, `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
   и задачи обновления до запуска и после завершения.

**Проверено в ВМ.** На тестовой сборке прямой запуск `App\chrome.exe` поднял 11
процессов `chrome`, отчёт показал `mode: "proxy-export"`, `stage: 4`, `status: 0`,
в `.ntbox\state-profile\User Data` создалось 806 элементов. За 6-секундный запуск
изменений в `Crashpad`, `HKCU\Software\Google\Chrome`, `Run` и задачах планировщика
на хосте не обнаружено. Длительный сеанс с сохранением `localStorage`, закрытием
окна вручную и переносом папки отдельно не проверялись.
