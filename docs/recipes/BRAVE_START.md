# Brave 1.100.62 x64 · Start — запуск через `Start.exe`

Для запуска через оригинальный EXE см. [Brave Direct](BRAVE_DIRECT.md).

## Входные материалы

- NTBox, собранный по [инструкции подготовки](../management/PREPARATION.md),
  Python и x64-компоненты рантайма.
- [Официальный полный установщик Brave 1.100.62](https://github.com/brave/brave-browser/releases/download/v1.100.62/BraveBrowserStandaloneSetup.exe),
  173 620 064 байта. SHA-256:
  `66e10718e68471d8589cdafae600aba1304565a32e37454e0706e253b5fd0809`.
  Проверенная подпись: Brave Software, Inc., `Valid`. На этом хосте он сохранён
  в архиве `E:/Dev/NTBox/Installers/Brave/1.100.62/66e10718e684`.
## Установка и подготовка

На тестовой Windows проверь хеш и подпись установщика и установи Brave обычным
способом. На ВМ тихая установка ожидала завершения; обычная установка прошла.
Найди папку `Application` с `brave.exe` и папкой версии. В опыте это был
`C:/Program Files/BraveSoftware/Brave-Browser/Application`, версия EXE —
`158.1.100.62`. Не путай установленную копию с готовой портативкой.

Для каждого варианта создай отдельную новую папку исходника в Lab, скопируй
в неё `Application` целиком как `App` и выполни из корня исходников NTBox:

```powershell
$source = '<новая папка исходника в Lab>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $python -B src/management/tools/bundle.py init $source --exe App/brave.exe --id 'Brave 1.100.62'
if ($LASTEXITCODE -ne 0) { throw 'Ошибка init' }
```

Замени `ntbox.toml` в исходнике следующим профилем. Сохрани файл в UTF-8 без BOM.
Созданные `init` файлы `.ntbox/registry/base.reg`, `paths.json` и идентификатор
проекта сохрани. Этот профиль задаёт ветку и перенаправление, использованные в
опыте; его полнота для Brave не доказана.

```toml
version = 1
[application]
id = "Brave 1.100.62"
executable = "App/brave.exe"
working_directory = "App"
arguments = []
mode = "portable"
children = "inherit"

[storage]
payload = "App"
state = ".ntbox/state"
logs = ".ntbox/logs"

[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = ['HKEY_CURRENT_USER\Software\BraveSoftware']

[processes]
restricted_token = "host"
prefer_system32 = true

[[redirects]]
source = '%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data'
target = '.ntbox/state/User Data'
```

## Общие настройки независимых экземпляров

При `storage.state = ".ntbox/state"` направь
`%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data` в
`.ntbox/state/AppDataLocal/BraveSoftware/Brave-Browser/User Data`.
Добавь в `owned_keys` ветки
`HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run` и
`HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders`.
В исходной базе оставь `Run` пустой. В секции `User Shell Folders` добавь
`"Local AppData"=""` и соответствующий элемент в `paths.json`, `state_values`,
с именем `Local AppData` и целью `.ntbox/state/AppDataLocal`.

## Независимые экземпляры через Start.exe

После настройки профиля и веток реестра в секции
`[application]` задай `instance_policy = "brave-profile"` и оставь
`arguments = []`. Упакуй вариант с лончером без полей `bootstrap` и
`bootstrap_dll`, используя содержимое приложения без переходника NTBox
`App/VERSION.dll`.

Для обычного запуска открой `Start.exe`. Чтобы передать одну HTTP(S)-ссылку,
используй `Start.exe -- <URL>`. В проверке комплект Start работал рядом с
Direct, обе копии получили свои ссылки и сохранили по одному брокеру.

## Сборка

```powershell
$output = '<новая папка комплекта в Portables>'
$checkout = (Get-Location).Path
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'Ошибка package' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'Ошибка check' }
```

Запусти `Start.exe`.

## Что проверено и что ещё нужно проверить

На ВМ оба комплекта прошли `package/check`, открыли окно и при отдельных
обычных запусках создали профиль в `.ntbox/state/User Data`. В прямом варианте
отчёт `proxy-bootstrap-*.json` показал `stage=4/status=0`. При первой пробе
прямого варианта с другими работающими процессами Brave локальный профиль не
появился; при повторе без других процессов появился. В headless-пробах профили
также не появились. Причины не установлены.

До вывода о портативности проверь одновременные запуски, сохранение данных,
перезапуск и перенос комплекта, дочерние процессы и изменения файлов, реестра,
автозапуска, задач и служб на системе без исходной установки. Исходная установка
Brave и её обновлятор после опыта остались в ВМ. Для обновлённого Brave повтори
проверки подключения DLL и поведения профиля.
