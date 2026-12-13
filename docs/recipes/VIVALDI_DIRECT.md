# Vivaldi 8.3.4191.52 x64 · Direct — прямой запуск `vivaldi.exe`

Рецепт переупаковывает имеющийся прямой комплект Vivaldi с NTBox 1.0.6
в новую папку. Для запуска используется `App\vivaldi.exe`. Входом служит
готовый прямой комплект этой версии со своим `App` и профилем NTBox.
Сборка из оригинального установщика описана в [рецепте с Start.exe](VIVALDI_START.md).

## Сборка

Собери Studio CLI по [руководству](../management/PREPARATION.md). Выполни
блок из корня собранных исходников. Укажи абсолютные пути к готовому
комплекту, новой рабочей папке в `Lab` и новому результату в `Portables`.
Из прежней сборки нужны файлы приложения и настройки. Пользовательский
профиль, сессии, журналы и старые двоичные планы не копируются.

```powershell
$ErrorActionPreference = 'Stop'
$checkout = (Get-Location).Path
$existing = '<имеющийся прямой комплект Vivaldi>'
$source = '<новая рабочая папка в Lab>'
$output = '<новая папка в Portables>'
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source

if ((Test-Path -LiteralPath $source) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose new source and output directories'
}
$exe = Join-Path $existing 'App\vivaldi.exe'
if ((Get-Item -LiteralPath $exe).VersionInfo.ProductVersion -ne '8.3.4191.52') {
    throw 'Unexpected Vivaldi version'
}
if (Test-Path -LiteralPath (Join-Path $existing 'Start.exe')) {
    throw 'Use the existing direct-launch bundle'
}
New-Item -ItemType Directory -Path (Join-Path $source '.ntbox') -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $existing 'App') -Destination $source -Recurse
Copy-Item -LiteralPath (Join-Path $existing 'ntbox.toml') -Destination $source
Copy-Item -LiteralPath (Join-Path $existing '.ntbox\registry') -Destination (Join-Path $source '.ntbox') -Recurse

& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'NTBox package failed' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'NTBox check failed' }
if (Test-Path -LiteralPath (Join-Path $output 'Start.exe')) { throw 'Expected a direct-launch bundle' }
```

Исходный профиль направляет `%LOCALAPPDATA%\Vivaldi\User Data` в
`.ntbox/state/User Data` и отдаёт NTBox ветку `HKCU\Software\Vivaldi`.
Ветка `Run` в проверенном профиле Vivaldi отсутствует. Поведение правила
`Run` в опыте с Chrome не переносится автоматически на Vivaldi.

## Проверка и ограничения

1. На тестовой Windows запусти `App\vivaldi.exe` без аргументов. Проверь
   окно и отчёт `.ntbox/reports/proxy-bootstrap-*.json`. Успешное
   подключение рантайма отмечается `stage=4` и `status=0`.
2. Запиши метку в `localStorage` на локальной странице. Закрой Vivaldi
   крестиком и дождись завершения процессов этого комплекта. Скопируй
   папку в другое место и проверь чтение метки.
3. Сравни до и после запусков каталоги Vivaldi в AppData и ProgramData,
   его ветки реестра, записи автозагрузки и задачи обновления.

На хосте подпись исходного `vivaldi.exe` действительна, `package` и
`check` прошли. В тесте без окна рантайм подключился, но браузер
не завершился за 60 секунд, и тестовые процессы были остановлены.
Отдельный ручной запуск на хосте открыл окно и подтвердил
подключение NTBox. После закрытия крестиком все процессы данного
комплекта завершились, файл Local State есть внутри комплекта.
В отдельном ручном прогоне после переноса прочитана метка localStorage.
Проверенные AppData, ProgramData, ветки Vivaldi и Run не изменились.
В отдельном коротком запуске с окном все 187 определений задач планировщика
совпали до и после. Задачи Vivaldi отсутствовали. Ручная проверка обновлений
и длительная фоновая работа в этот прогон не входили. Для новой версии Vivaldi повтори проверки.
