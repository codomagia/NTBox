# Obsidian 1.15.1 x64 · Start — запуск через `Start.exe`

Экспериментальный рецепт. Проверены открытие и закрытие окна на тестовой ВМ; создание заметки и открытие внешнего хранилища после копирования портативки проверены. Перенос самого хранилища, плагины и обновление пока не проверены. Для прямого запуска см. [Obsidian Direct](OBSIDIAN_DIRECT.md).

## Ограничение переноса хранилища

Obsidian сохраняет абсолютные пути к хранилищам. После перемещения портативки хранилище, расположенное внутри её папки, может не открыться автоматически или программа может открыть прежнюю папку, если она ещё существует. При необходимости выбери хранилище вручную в новом расположении. Внешние хранилища остаются по указанным для них путям и не переносятся вместе с комплектом. Автоматическое исправление внутренних путей пока не реализовано и отложено для дальнейшего исследования.

## Исходные данные

[Официальный установщик Obsidian 1.15.1](https://github.com/obsidianmd/obsidian-releases/releases/download/v1.15.1/Obsidian-1.15.1.exe), 339 406 872 байта, SHA-256 `218c7d30acc065355ce94719dd996d5e2a2347cde3811ea5dc29380583f02b58`. При проверке подпись Dynalist Inc. была действительной. На ВМ установка выполнена для текущего пользователя; установленная папка `AppData/Local/Programs/obsidian` целиком скопирована как `App`.

Собери NTBox по [инструкции подготовки](../management/PREPARATION.md). В отдельной папке Lab создай исходник и выполни из корня исходников NTBox:

```powershell
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$source = '<папка исходника в Lab>'
& $python -B src/management/tools/bundle.py init $source --exe App/Obsidian.exe --id 'Obsidian 1.15.1'
```

Скопируй установленные файлы в `$source/App`. Замени `ntbox.toml` следующим текстом, сохранив UTF-8 без BOM. Базу реестра и идентификатор, созданные `init`, оставь на месте.

```toml
version = 1
[application]
id = "Obsidian 1.15.1"
executable = "App/Obsidian.exe"
working_directory = "App"
arguments = ["--user-data-dir=../.ntbox/state/obsidian"]
mode = "portable"
children = "inherit"
[storage]
payload = "App"
state = ".ntbox/state"
logs = ".ntbox/logs"
[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = ['HKEY_CURRENT_USER\Software\Obsidian', 'HKEY_CURRENT_USER\Software\Classes\obsidian']
[processes]
restricted_token = "host"
prefer_system32 = true
[[redirects]]
source = '%APPDATA%\obsidian'
target = '.ntbox/state/obsidian'
[[redirects]]
source = '%LOCALAPPDATA%\obsidian-updater'
target = '.ntbox/state/obsidian-updater'
```

Собери в новую папку и проверь:

```powershell
$output = '<новая папка портативки>'
$cli = Join-Path (Get-Location) 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path (Get-Location) 'src\management\tools\operations_backend.py'
& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
& $cli check --bundle $output --no-history
```

Запусти `Start.exe`. Выбирай расположение хранилища заметок осознанно: этот рецепт перенаправляет профиль Obsidian, но не переносит автоматически выбранное пользователем хранилище заметок.

## Независимые экземпляры

`Start.exe` передаёт Obsidian штатный параметр `--user-data-dir`. Путь
`../.ntbox/state/obsidian` разрешается от `working_directory = "App"`,
поэтому каждая папка комплекта получает свой профиль. Две копии Obsidian
1.15.1 на Windows x64 открыли окна одновременно. Повторный запуск
`Start.exe` из каждой папки активировал её прежнее окно и оставил один
брокер. Тест использовал обычный режим запуска NTBox. В этом сценарии
файлы Obsidian и общие компоненты NTBox не менялись.

Проверка относится к режиму Start. Перенос ссылок на хранилища и одновременная
работа с одним хранилищем остаются отдельными сценариями.

## Результат опыта

Первый запуск без правила `Software\Classes\obsidian` создал эту регистрацию протокола в HKCU. После сохранения и удаления записи добавлено правило; при повторном открытии и закрытии ветка не появилась в контрольном сравнении. `%APPDATA%\obsidian` на хосте отсутствовала, данные профиля находились в комплекте. Windows оставила историю запуска. Снимки имели 81 замечание, включая 36 ошибок области реестра, поэтому отсутствие всех возможных следов не доказано. Данные опыта: `F:/NTBox/Lab/.runs/obsidian-20261207` на тестовой ВМ.
Пользователь создал внешнее хранилище `D:/TestVault/qwerr` и заметку. После копирования комплекта в Lab Obsidian открыл эту заметку; абсолютный путь к хранилищу остался прежним, сами заметки вместе с комплектом не переносились.
