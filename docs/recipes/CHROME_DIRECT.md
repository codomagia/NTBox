# Google Chrome 158.0.8127.108 x64 · Direct — прямой запуск `chrome.exe`

[Предыдущая инструкция из опыта на ВМ](../history/vm-recipes-20261205/CHROME_DIRECT.md) сохранена для справки: её шаги и выводы относятся к тому прогону.

Этот рецепт переупаковывает проверенный комплект прямого Chrome с NTBox 1.0.6
и добавляет проверенное правило для автозапуска. Для запуска используется
`App\chrome.exe`. Вход — готовый прямой комплект этой версии со своим
профилем и переходником. Для сборки из оригинального MSI с чистого листа
см. [рецепт с Start.exe](CHROME_START.md).

## Сборка

Собери NTBox по [руководству](../management/PREPARATION.md). Из готового
прямого комплекта скопируй в новую рабочую папку в Lab каталог `App`,
файл `ntbox.toml` и каталог `.ntbox/registry`. Состояние браузера и
журналы для свежей сборки не нужны.

В секции `[registry]` дополни список `owned_keys`:

```toml
owned_keys = [
    'HKEY_CURRENT_USER\Software\Google\Chrome',
    'HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run',
]
```

Сохрани файл в UTF-8 без BOM. Ветка `Run` перенаправляется целиком для
подключённых процессов. В виртуальную базу записи автозагрузки Windows
не импортируются. Перенаправление данных Chrome оставь из исходного профиля:
`%LOCALAPPDATA%\Google\Chrome\User Data` → `.ntbox/state-profile/User Data`.

Из корня собранных исходников выполни команды, подставив свои пути:

```powershell
$checkout = (Get-Location).Path
$source = '<рабочая папка с ntbox.toml>'
$output = '<новая папка в Portables>'
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'NTBox package failed' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'NTBox check failed' }
```

При использовании полного комплекта Studio backend и Python подхватываются
автоматически. См. [проверку прямого запуска](../management/DLL_BOOTSTRAP.md#3-собери-и-проверь-комплект).

## Автозапуск по желанию

Комплект по умолчанию запускается вручную. Чтобы запускать его при входе в
Windows, пользователь может добавить обычный ярлык в свою папку автозагрузки
(Win+R → `shell:startup`). Для прямой сборки цель ярлыка — её
`App\chrome.exe`, рабочая папка — `App`. Для комплекта с лаунчером
цель — `Start.exe` в корне. После переноса комплекта обнови пути в ярлыке.
Чтобы убрать автозапуск, удали созданный ярлык. [Инструкция Microsoft](https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows)

Этот ярлык хранится в Windows. Chrome внутри NTBox по-прежнему обращается
к виртуальной ветке `Run`. В испытании запрос удаления
`GoogleChromeAutoLaunch_*` ушёл в виртуальный реестр, а в трассе Windows
обращения к физическому значению от этого процесса не было. Автозапуск
самого комплекта при входе в Windows отдельно не прогонялся.

## Что подтверждено и где остались ограничения

- Оригинальный подписанный Chrome открыл окно без аргументов и создал
  локальный профиль. При ручном закрытии крестиком на хосте все процессы
  этого комплекта завершились. Автоматический тест с `WM_CLOSE` на ВМ
  доходил до тайм-аута.
- Сохранение `localStorage` после переноса подтверждено с явно заданным
  локальным профилем. Повторный запуск в headless с профилем по умолчанию
  тестовую метку не прочитал.
- `HKCU\Software\Google\Chrome\BLBeacon\failed_count` меняется в Windows
  до загрузки рантайма и при прямом запуске, и через `Start.exe`.
  Это счётчик ранней инициализации защиты Chrome. Проверенная конфигурация
  `Run` эту запись не затрагивает.
- Прямой запуск проверен на указанной версии. После обновления браузера
  повтори проверку запуска, профиля и обращения к реестру. Обновлятор,
  регистрация браузера по умолчанию и перенос профиля между учётными
  записями в этом сценарии отдельно не проверялись.

## Независимый профиль и повторное открытие ссылок

Для Chrome 158.0.8127.108 x64 используй рецепт
[независимого экземпляра на папку](CHROME_START.md#независимый-экземпляр-на-папку)
для параметров профиля, виртуальной политики `UserDataDir` и путей. В исходнике
Direct задай `bootstrap = "export-proxy"` и `bootstrap_dll = "App/VERSION.dll"`.

Штатная сборка NTBox создаёт адаптер в
`artifacts/runtime/proxy-x64/chrome-profile/VERSION.dll`. В комплекте Studio
он лежит в `proxy-x64/chrome-profile/VERSION.dll`. Скопируй эту сборку
в `App/VERSION.dll` новой портативки, упакуй и запусти `check`. Проверь
`App/chrome.exe <URL>` при открытом Chrome из той же папки.
