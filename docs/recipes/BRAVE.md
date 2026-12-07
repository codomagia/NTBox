# Brave 1.100.62 x64 — два способа запуска

Экспериментальный рецепт создаёт два отдельных комплекта: со `Start.exe` и с
прямым запуском `App/brave.exe` через переходник `VERSION.dll`. Оба используют
общий рантайм NTBox. Результаты и ограничения прогона на ВМ приведены ниже.

## Входные материалы

- NTBox, собранный по [инструкции подготовки](../management/PREPARATION.md),
  Python и x64-компоненты рантайма.
- [Официальный полный установщик Brave 1.100.62](https://github.com/brave/brave-browser/releases/download/v1.100.62/BraveBrowserStandaloneSetup.exe),
  173 620 064 байта. SHA-256:
  `66e10718e68471d8589cdafae600aba1304565a32e37454e0706e253b5fd0809`.
  Проверенная подпись: Brave Software, Inc., `Valid`. На этом хосте он сохранён
  в архиве `E:/Dev/NTBox/Installers/Brave/1.100.62/66e10718e684`.
- Для прямого запуска — переходник `VERSION.dll` x64. Он собирается из
  исходников `src/runtime/bootstrap/version.c` и `version.def` штатной сборкой
  NTBox. При необходимости его можно собрать отдельно из корня исходников:

  ```powershell
  python -B scripts/build_proxy.py --arch x64 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c
  ```

  Результат — `artifacts/runtime/proxy-x64/VERSION.dll`. В опыте на ВМ был
  использован DLL с SHA-256 `52cd4348b607372e94a7161a7b509ef3b44d66c5ac5bdd5ecce19d4cf6fc735c`;
  новая сборка может иметь другой хеш и требует проверки в приложении.
  Бинарники в Git не входят.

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

Для **прямого** варианта скопируй собранный переходник в `App/VERSION.dll`.
Если такой файл уже есть в исходной программе, не перезаписывай его без анализа.
Добавь в секцию `[application]`:

```toml
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"
```

В варианте со `Start.exe` переходник и эти две строки не нужны.

## Сборка

Для каждого подготовленного исходника выбери новую папку результата:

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

Для запуска используй `Start.exe` в первом комплекте или `App/brave.exe` во
втором. Комплекты имеют отдельные состояния; не копируй пользовательский
профиль из другого комплекта без осознанной миграции.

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
