# Picasa 3.9 x86 с NTBox

Экспериментальные варианты со `Start.exe` и с прямым запуском `App/Picasa3.exe`
через x86-переходник `VERSION.dll`. Это два отдельных комплекта с раздельными
данными. Профиль подготовлен по наблюдению, а не по полному захвату установки.

## Исходные материалы

- Windows x64, исходники и x86-компоненты NTBox, Python и Zig. Порядок сборки —
  в [руководстве](../management/PREPARATION.md).
- Пользовательский `picasa39-setup.exe`, версия файла `3.9.139.1610`,
  17 385 800 байт, SHA-256
  `06522d0f68e080c93a75516eaaf2146582c243112ec6f7ba4de4b018f845c602`;
  Authenticode: `Valid`, Google Inc. На исходном компьютере установщик был в
  `G:/Distrib`; в Git он не входит. Для другой копии проверь её версию и хеш.
- Для прямого варианта нужен x86 `VERSION.dll` с запуском на точке входа EXE.
  Штатная сборка NTBox создаёт `artifacts/runtime/proxy-x86/entry/VERSION.dll`;
  отдельно его можно собрать так:

```powershell
python -B scripts/build_proxy.py --arch x86 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c --entry-mode entry
```

## Подготовка

На тестовой Windows установи Picasa обычным способом. В опыте она находилась в
`C:/Program Files (x86)/Google/Picasa3`. Установщик меняет Windows; исходную
установку и её следы не удаляй без отдельного согласования.

Для каждого варианта создай новый исходник в Lab и скопируй установленную папку
программы целиком как `App`. Проверь, что внутри есть `Picasa3.exe`. Для
повторения состава проверенных кандидатов не удаляй файлы из копии. В том числе
в ней могут присутствовать `Uninstall.exe` и `GPAutoBackup_Setup.exe` — это
компоненты установленной программы, а не инструменты удаления портативки.

Из корня исходников NTBox выполни отдельно для каждого исходника:

```powershell
$source = '<новая папка исходника в Lab>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $python -B src/management/tools/bundle.py init $source --exe App/Picasa3.exe --id 'Picasa 3.9'
if ($LASTEXITCODE -ne 0) { throw 'Ошибка init' }
```

Замени `ntbox.toml` следующим текстом, сохранив UTF-8 без BOM. База реестра
остаётся пустой, а созданные `init` файлы `.ntbox/registry/base.reg`,
`paths.json` и идентификатор проекта остаются на месте. Снятые при установке
ветки в эти кандидаты не импортировались.

```toml
version = 1
[application]
id = "Picasa 3.9"
executable = "App/Picasa3.exe"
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
owned_keys = ['HKEY_CURRENT_USER\Software\Google\Picasa', 'HKEY_LOCAL_MACHINE\Software\Google\Picasa', 'HKEY_CURRENT_USER\Software\Google\Photos', 'HKEY_CURRENT_USER\Software\Google\Google+ Auto Backup', 'HKEY_LOCAL_MACHINE\Software\Microsoft\Tracing\Picasa3_RASAPI32']

[[redirects]]
source = '%LOCALAPPDATA%\Google\Picasa2'
target = '.ntbox/state/local/Picasa2'

[[redirects]]
source = '%LOCALAPPDATA%\Google\Picasa2Albums'
target = '.ntbox/state/local/Picasa2Albums'

[[redirects]]
source = '%APPDATA%\Google\Picasa2'
target = '.ntbox/state/roaming/Picasa2'

[[redirects]]
source = '%TEMP%\Picasa3'
target = '.ntbox/state/temp/Picasa3'
```

Для прямого варианта скопируй x86 `entry/VERSION.dll` в `App`. Если такой файл уже
есть в исходной папке, не перезаписывай его без анализа. Добавь в
`[application]`:

```toml
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"
```

В варианте со `Start.exe` переходник и эти параметры не используются.

## Сборка

Для каждого исходника выбери новую папку результата:

```powershell
$output = '<новая папка результата>'
$checkout = (Get-Location).Path
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
& $cli package --bundle $source --output $output --arch x86 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'Ошибка package' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'Ошибка check' }
```

Первый комплект запускается через `Start.exe`, второй — через
`App/Picasa3.exe`. В прямом варианте отчёт `.ntbox/reports/proxy-bootstrap-*.json`
позволяет проверить подключение рантайма (`stage=4`, `status=0`).
Для описанного варианта ожидается `mode=proxy-entry-x86`. Значение профиля
`bootstrap = "export-proxy"` выбирает пакетирование без лаунчера; фактический
момент подключения определяется собранным переходником и его отчётом.

## Результат и дальнейшая проверка

На ВМ с установленной Picasa оба комплекта прошли `package/check`, открыли
библиотеку изображений и создали внутри своего `.ntbox/state/local` каталоги
`Picasa2` и `Picasa2Albums`. Прямой переходник сообщил `stage=4/status=0`.
Пользователь подтвердил, что первое окно прямого варианта, вероятно, закрыл он;
повторный запуск открыл библиотеку. Это не свидетельство обнаруженного сбоя.

Редактирование и сохранение тестового изображения, сохранение базы при переносе,
ассоциации, побочные процессы и следы на системе без исходной установки ещё
нужно проверить. Picasa работает с фотографиями по их существующим путям;
их не следует считать автоматически скопированными в комплект. Установленная
Picasa и её изменения остаются на ВМ. Проверка очистки и чистой Windows отдельно
не проводилась.

## Прогон после отката ВМ — 4 декабря 2026

На Windows после отката оба ранее подготовленных комплекта на диске F: открыли
главное окно и были закрыты пользователем; прямой адаптер сообщил
`stage=4/status=0`. Прямое окно появилось с задержкой.

Снимки до, после Start и после прямого запуска охватывали Program Files,
ProgramData, AppData, задачи, Desktop, Documents, Pictures, HKCU/HKLM Software
в обоих представлениях и Services. Файлы сравнивались по метаданным; снимки
не атомарны и не являются трассировкой. Все три снимка неполные: 68 замечаний
каждый, включая 36 ошибок областей реестра в базовом снимке.

После Start в наблюдаемых областях появлялись `AppData/Local/Temp/Picasa3`,
пустые ключи HKCU `Software/Google/Google+ Auto Backup` и `Software/Google/Photos`,
а также ключ системной трассировки `Picasa3_RASAPI32` в HKLM. После прямого
запуска появились пустые HKCU ключи `Software/Google/Picasa/Picasa2/Preferences`
и его родители, хотя ветка Picasa уже входит в профиль. Снимки не определяют
процесс-источник или точное время вызова; нужна трассировка до вывода о причине.
Помимо этого найдено много системных изменений, которые автоматически относить
к приложению нельзя. База изображений и обработка фотографий отдельно не
проверялись, исходную установку во время этого прогона не выполняли.

### Уточнение по Procmon и проверка исправленного профиля

После очистки известных следов Procmon показал, что `Picasa3.exe` создаёт
HKCU `Google/Photos`, `Google/Google+ Auto Backup`, временный `Temp/Picasa3`;
при запуске через Start также зафиксировано создание HKLM-ключа трассировки.
Для старого прямого переходника `proxy-export` в отдельном контрольном запуске
оставались пустые ключи Picasa и ключ трассировки, хотя они входили в профиль.
Трейс прямого запуска не доказал момент их создания: запись могла начаться
позже старта. Переходник с инициализацией на входе EXE и дополненный профиль
проверены в обоих комплектах на ВМ. При повторном запуске по конечным путям
окна открылись и штатно закрылись; перечисленные ветки и Temp/Picasa3 на хосте
не появились. Это проверка конкретных следов, а не всей системы. Инициализаторы
загруженных DLL и TLS могут выполняться до точки входа EXE.
