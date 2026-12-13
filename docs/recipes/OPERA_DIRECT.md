# Opera 138.0.6044.24 x64 · Direct — прямой запуск `opera.exe`

Результат — отдельная папка с запуском через `App\opera.exe` без `Start.exe`.
Рецепт фиксирует именно эту версию Opera и вариант `named-export` для тестовой
Windows x64. Для обычной установки с лаунчером есть [отдельный рецепт](OPERA_START.md).

## 1. Подготовь исходные файлы

Возьми [полный установщик Opera и контрольную сумму](OPERA_START.md#что-скачать).
Установи его в тестовой Windows как в [шагах подготовки](OPERA_START.md#подготовка-комплекта)
или используй уже полученный неизменённый каталог установки той же версии.
Входом служит каталог, в котором есть подпапка `138.0.6044.24` с собственным
`opera.exe`. Подходит и каталог `App` комплекта по рецепту с `Start.exe`, если
в нём сохранена эта раскладка.

Собери NTBox по [руководству](../management/PREPARATION.md). Нужен рантайм
с обработкой `FileRenameInformationEx`. В рабочем репозитории исправление в
`8c47dbe`, в локальной публикации оно появилось в `8c3bd4e`. Штатная сборка
подготавливает x64-переходник для `named-export` и отдельный Studio CLI.

## 2. Создай профиль и собери портативку

Запусти следующий блок из корня собранных исходников NTBox. Укажи каталог
установки Opera, новый исходник для подготовки в `Lab` и новый каталог результата
в `Portables`. Профиль браузера из AppData для этого рецепта не нужен.

```powershell
$ErrorActionPreference = 'Stop'
$checkout = (Get-Location).Path
$installed = '<каталог установки Opera или App комплекта с лаунчером>'
$source = '<новый каталог исходника в Lab>'
$output = '<новый каталог результата в Portables>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
$adapter = Join-Path $checkout 'artifacts\runtime\proxy-x64\named-export\DWRITE.dll'
$versionDir = Join-Path $installed '138.0.6044.24'

if ((Test-Path -LiteralPath $source) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose new source and output directories'
}
foreach ($file in @((Join-Path $versionDir 'opera.exe'), (Join-Path $versionDir 'opera_browser.dll'), $adapter, $cli, $backend)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
New-Item -ItemType Directory -Path $source | Out-Null
$app = Join-Path $source 'App'
Copy-Item -LiteralPath $versionDir -Destination $app -Recurse
foreach ($name in @('Assets', 'assistant', 'Resources.pri', 'opera.visualelementsmanifest.xml')) {
    $original = Join-Path $installed $name
    $target = Join-Path $app $name
    if ((Test-Path -LiteralPath $original) -and !(Test-Path -LiteralPath $target)) {
        Copy-Item -LiteralPath $original -Destination $target -Recurse
    }
}
Copy-Item -LiteralPath $adapter -Destination (Join-Path $app 'DWRITE.dll')

& $python -B (Join-Path $checkout 'src\management\tools\bundle.py') init $source --exe App/opera.exe --id 'Opera 138.0.6044.24 direct DLL'
if ($LASTEXITCODE -ne 0) { throw 'NTBox init failed' }
$toml = @'
version = 1

[application]
id = "Opera 138.0.6044.24 direct DLL"
executable = "App/opera.exe"
working_directory = "App"
arguments = []
mode = "portable"
children = "inherit"
bootstrap = "named-export"
bootstrap_dll = "App/DWRITE.dll"
bootstrap_module = "App/opera_browser.dll"
bootstrap_export = "ChromeMain"

[storage]
payload = "App"
state = ".ntbox/state-profile"
logs = ".ntbox/logs"

[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = [
    'HKEY_CURRENT_USER\Software\Opera Software',
    'HKEY_LOCAL_MACHINE\Software\Opera Software',
    'HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run',
]

[[redirects]]
source = '%APPDATA%\Opera Software'
target = '.ntbox/state-profile/roaming/Opera Software'

[[redirects]]
source = '%LOCALAPPDATA%\Opera Software'
target = '.ntbox/state-profile/local/Opera Software'

[diagnostics]
file_trace = "all"
file_trace_max_bytes = 16777216
registry_trace = "all"
registry_trace_max_bytes = 16777216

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

`bundle.py init` оставляет пустую базу реестра и пустой набор преобразований
путей. Правило `Run` перенаправляет всю указанную ветку для процессов под
NTBox. Исходные данные автозапуска из Windows в базу не импортируются.

## 3. Проверь прямой запуск

1. Убедись, что есть `.ntbox/bootstrap.bin`, а хеши `opera.exe`,
   `opera_browser.dll` и `opera_elf.dll` в результате совпадают с файлами из
   исходной подпапки версии. Запускай `App\opera.exe` без аргументов.
2. Проверь отчёт `.ntbox/reports/proxy-bootstrap-*.json`. Для основного
   процесса ожидаются `mode: "proxy-named-export"`, `stage: 4` и `status: 0`.
3. На локальной тестовой странице запиши `localStorage`, закрой окно, дождись
   выхода процесса и повтори запуск. Проверь чтение маркера из профиля внутри
   комплекта. Повтори проверку после копирования комплекта в другой путь.
4. Сравни `%APPDATA%\Opera Software`, `%LOCALAPPDATA%\Opera Software`,
   ветки Opera и `Run` до запуска и после завершения. Отдельно сверь задачи
   обновления. В тестовой ВМ повтори опыт с уже существующим профилем Opera.
   При проверке запиши способ закрытия и код выхода.

На ВМ с исправленным рантаймом прямой запуск без аргументов открыл окно.
В отдельном прогоне `Browser.close` дал код `0` дважды, `localStorage`
сохранился, изменений в проверенных областях не было. При автоматической отправке
`WM_CLOSE` ожидание завершения истекло. Закрытие крестиком и поведение механизма
обновления остаются отдельными проверками для этого рецепта.
