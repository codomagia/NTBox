# qBittorrent 5.3.1 x64 с NTBox

Два отдельных экспериментальных комплекта: со `Start.exe` и с прямым
запуском `App/qbittorrent.exe` через `VERSION.dll`. Штатный переносимый режим
qBittorrent в этом опыте не включён: папка `profile` рядом с EXE не создавалась.
Сам qBittorrent также поддерживает [собственный portable mode](https://github.com/qbittorrent/wiki/blob/master/How-to-use-portable-mode.md).

## Исходные материалы

- NTBox с x64-компонентами и Python, собранный по
  [руководству](../management/PREPARATION.md).
- [Официальный установщик qBittorrent 5.3.1 x64](https://sourceforge.net/projects/qbittorrent/files/qbittorrent-win32/qbittorrent-5.3.1/qbittorrent_5.3.1_x64_setup.exe/download),
  50 567 475 байт; SHA-256 `836d0f415fdf195cb861a3bc88ac603d2bf4480f78a334d512ad0e458e7c8db5`.
  Хеш проверен по [официальной странице проекта](https://www.qbittorrent.org/download).
  Authenticode у проверенного установщика отсутствует; проект публикует PGP-подпись.
- Для прямого запуска — `artifacts/runtime/proxy-x64/VERSION.dll`, собираемый
  штатной сборкой NTBox или командой:

```powershell
python -B scripts/build_proxy.py --arch x64 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c
```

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

Для прямого варианта скопируй собранный `VERSION.dll` в `App`; если файл с
таким именем уже присутствует, сначала выясни его назначение. В `[application]`
добавь:

```toml
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"
```

В варианте со `Start.exe` переходник и эти параметры не нужны.

## Упаковка

Для каждого исходника выбери новую папку результата:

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

Первый комплект запускается через `Start.exe`, второй — через
`App/qbittorrent.exe`. Они хранят настройки в собственных `.ntbox/state`.
Путь сохранения скачанных файлов задаётся в самом qBittorrent; это отдельные
данные, и их наличие внутри комплекта автоматически не гарантируется.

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
