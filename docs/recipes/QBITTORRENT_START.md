# qBittorrent 5.3.1 x64 · Start — запуск через `Start.exe`

Экспериментальный комплект запускается через `Start.exe`. Для прямого запуска см. [qBittorrent 5.3.1 Direct](QBITTORRENT_DIRECT.md).

## Исходные материалы

- NTBox с x64-компонентами и Python, собранный по
  [руководству](../management/PREPARATION.md).
- [Официальный установщик qBittorrent 5.3.1 x64](https://sourceforge.net/projects/qbittorrent/files/qbittorrent-win32/qbittorrent-5.3.1/qbittorrent_5.3.1_x64_setup.exe/download),
  50 567 475 байт; SHA-256 `836d0f415fdf195cb861a3bc88ac603d2bf4480f78a334d512ad0e458e7c8db5`.
  Хеш проверен по [официальной странице проекта](https://www.qbittorrent.org/download).
  Authenticode у проверенного установщика отсутствует; проект публикует PGP-подпись.
## Подготовка

Установи qBittorrent на тестовой Windows. Скопируй установленную папку
`C:/Program Files/qBittorrent` в новую папку исходника в Lab как `App`.
Для каждого из двух способов подготовь отдельный исходник. В ВМ исходная
установка включала `qbittorrent.exe`, `qt.conf`, `translations`, PDB и
`uninst.exe`. Последний относится к установленной программе Windows, а не
к самостоятельному удалению портативки.

Из корня исходников NTBox выполни для каждого подготовленного исходника:

```powershell
$source = '<новый исходник в Lab>'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $python -B src/management/tools/bundle.py init $source --exe App/qbittorrent.exe --id 'qBittorrent 5.3.1'
if ($LASTEXITCODE -ne 0) { throw 'Ошибка init' }
```

Замени `ntbox.toml` следующим содержимым, сохранив UTF-8 без BOM. Базу
`.ntbox/registry/base.reg`, правила `paths.json` и идентификатор проекта,
созданные `init`, оставь на месте.

```toml
version = 1
[application]
id = "qBittorrent 5.3.1"
executable = "App/qbittorrent.exe"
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
owned_keys = ['HKEY_CURRENT_USER\Software\qBittorrent']

[[redirects]]
source = '%APPDATA%\qBittorrent'
target = '.ntbox/state/roaming'

[[redirects]]
source = '%LOCALAPPDATA%\qBittorrent'
target = '.ntbox/state/local'
```

## Упаковка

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

Запусти `Start.exe`. Результат совместного прогона приведён ниже.

## Проверка на ВМ

Оба комплекта прошли `package/check`, открыли приложение и создали состояние
внутри комплекта; прямой переходник сообщил `stage=4/status=0`. Для проверки
использовались отдельные копии в Lab и временный WebUI только на `127.0.0.1`.
В каждой копии добавлен тестовый торрент с локальным HTTP web seed: файл
57 834 байта скачался и совпал по SHA-256
`474613f76f2d26e4f0de7723dc4fb033f8fffef0906849af54be81677acd775f`.
После копирования комплекта в другую папку повторный запуск прочитал изменённую
настройку. Это проверка получения данных через web seed, а не полноценного
обмена с BitTorrent-пирами.

До и после этих прогонов не изменились метаданные файлов в выбранных папках
`%APPDATA%/qBittorrent` и `%LOCALAPPDATA%/qBittorrent`, а также результаты
запроса веток `HKCU/Software/qBittorrent` и `HKCU/.../CurrentVersion/Run`.
Система уже содержала обычную установку и её файлы. Другие ветки и системные
ресурсы, сетевые разрешения брандмауэра, ассоциации и Windows без установки не
проверялись; нулевого общего следа на хосте этот опыт не доказывает.
