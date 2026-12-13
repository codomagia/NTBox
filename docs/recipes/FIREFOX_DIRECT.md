# Mozilla Firefox 158.0.1 x64 · Direct — прямой запуск `firefox.exe`

[Предыдущая инструкция из опыта на ВМ](../history/vm-recipes-20261205/FIREFOX_DIRECT.md) сохранена для справки: её шаги и выводы относятся к тому прогону.

Firefox запускается через `App\firefox.exe`, а рантайм NTBox подключается
через локальный переходник `VCRUNTIME140_1.dll` перед вызовом
`mozglue.dll!jemalloc_set_main_thread`. Рецепт рассчитан на Windows x64 и
зафиксированную версию Firefox. Для другой версии нужна отдельная проверка
порядка загрузки, экспорта и дочерних процессов.

## Исходники и установщик

Собери NTBox по [руководству](../management/PREPARATION.md). Понадобятся
Zig 0.17.0, Python 3.11–3.13 и собранный Studio CLI. Скачай полный
[установщик Firefox 158.0.1 x64](https://archive.mozilla.org/pub/firefox/releases/158.0.1/win64/) и
сверь подпись Mozilla и SHA-256. Для проверенной копии SHA-256 равен
`8b86b428e7d42d7a475d3074fd150dd5a3bd8bd9524ce2da08eafb76376cb656`.
Язык и версия влияют на хеш. Зафиксируй фактические данные своего файла.

## Сборка

Выполни команды из корня исходников NTBox. Подставь путь установщика и новые
папки в Lab и Portables. Используй тестовую Windows для проверки запуска.

```powershell
$ErrorActionPreference = 'Stop'
$checkout = (Get-Location).Path
$installer = '<путь к полному установщику Firefox>'
$work = '<новая папка опыта в Lab>'
$output = '<новая папка результата в Portables>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
if ((Test-Path -LiteralPath $work) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose new work and output folders'
}

$extract = Join-Path $work 'extracted'
New-Item -ItemType Directory -Path $extract -Force | Out-Null
$extractArgument = '/ExtractDir=' + $extract
if ($extract.Contains(' ')) { $extractArgument = '"' + $extractArgument + '"' }
$installProcess = Start-Process -FilePath $installer -ArgumentList $extractArgument -PassThru -Wait -WindowStyle Hidden
if ($installProcess.ExitCode -ne 0) { throw 'Firefox extraction failed' }
$core = Join-Path $extract 'core'
if (!(Test-Path -LiteralPath (Join-Path $core 'firefox.exe'))) { throw 'Firefox files not found' }

& $python -B scripts/build_proxy.py --arch x64 --definition src/runtime/bootstrap/vcruntime140_1.def --dll-name VCRUNTIME140_1.dll --export-wrapper src/runtime/bootstrap/vcruntime140_1.c --entry-mode named-export
if ($LASTEXITCODE -ne 0) { throw 'Adapter build failed' }
$adapter = Join-Path $checkout 'artifacts\runtime\proxy-x64\named-export\VCRUNTIME140_1.dll'
$source = Join-Path $work 'Source'
New-Item -ItemType Directory -Path $source | Out-Null
$app = Join-Path $source 'App'
Copy-Item -LiteralPath $core -Destination $app -Recurse
Copy-Item -LiteralPath (Join-Path $app 'vcruntime140_1.dll') -Destination (Join-Path $app 'ntbox_vcruntime140_1.dll')
Copy-Item -LiteralPath $adapter -Destination (Join-Path $app 'VCRUNTIME140_1.dll') -Force
$distribution = Join-Path $app 'distribution'
New-Item -ItemType Directory -Path $distribution -Force | Out-Null
$policies = '{"policies":{"DisableAppUpdate":true,"DisableDefaultBrowserAgent":true,"DontCheckDefaultBrowser":true}}'
[IO.File]::WriteAllText((Join-Path $distribution 'policies.json'), $policies, [Text.UTF8Encoding]::new($false))

& $python -B (Join-Path $checkout 'src\management\tools\bundle.py') init $source --exe App/firefox.exe --id 'Firefox 158.0.1 direct'
if ($LASTEXITCODE -ne 0) { throw 'NTBox init failed' }
$toml = @'
version = 1

[application]
id = "Firefox 158.0.1 x64 VCRUNTIME140_1 direct"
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

Переходник передаёт экспорты оригинальной библиотеке
`ntbox_vcruntime140_1.dll`, скопированной из установщика этой версии Firefox.
`bundle.py init` создаёт пустую базу реестра.

## Проверка

На тестовой Windows запусти `App\firefox.exe` и проверь в
`.ntbox/reports/proxy-bootstrap-*.json` значения `stage=4` и `status=0`.
Открой локальную страницу, сохрани метку в `localStorage`, закрой окно,
перенеси комплект и проверь метку. Сравни файлы Mozilla в AppData и
ProgramData, ветки реестра, автозапуск и задачи до и после.

На хосте тестовая копия с переходником, собранным этими исходниками, запущена
в headless с отдельным профилем. Создан скриншот, код выхода `0`, рантайм
сообщил `stage=4/status=0`. Обычный запуск без аргументов, перенос профиля
и отсутствие следов Windows требуют отдельной проверки.

### Дополнительный опыт с двумя копиями

9 декабря 2026 года отдельный лабораторный переходник для Firefox 158.0.1
открыл две копии с разными профилями. Повторный запуск каждой копии с HTTP-ссылкой
передал её уже открытому окну. Это подтверждено по истории обоих профилей.
Переименование каталога и возврат к окну без аргументов проверены на предыдущем
варианте того же лабораторного переходника. Закрепление, запуск рядом с
установленным Firefox и прочие аргументы в этом опыте не проверялись.
Обычный рецепт выше собирает стандартный переходник. Экспериментальный
исходник и отчёты сохранены в Lab/.runs/firefox-direct-profile-20261208-0euykm5n/url-probe.

### Общая настройка экземпляров

Если нужно запускать несколько копий и передавать ссылки уже открытой копии,
задай `application.instance_policy = "firefox-profile"` и `arguments = []`
перед упаковкой с актуальными компонентами. Используй
[правила хранения профиля и запуска](../management/PROFILE_OPTIONS.md#поведение-экземпляров-firefox).
Для Direct собери переходник заново с именованным экспортом по шагам выше.
