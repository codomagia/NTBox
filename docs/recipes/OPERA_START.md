# Opera 138.0.6044.24 x64 · Start — запуск через `Start.exe`

Рецепт для Windows x64. Результат — папка Opera, которая запускается через `Start.exe` и хранит профиль рядом с браузером. Версия зафиксирована для воспроизведения опыта. Используй её в тестовой среде, для повседневной работы нужна актуальная версия браузера с отдельной проверкой.

Для сборки без `Start.exe` есть [рецепт прямого запуска](OPERA_DIRECT.md).

## Что скачать

- **Opera 138.0.6044.24 x64**, полный офлайн-установщик. Имя `Opera_138.0.6044.24_Setup_x64.exe`, размер 144 269 720 байт, SHA-256 `0b2e3b6ba00785c0fa41390816aaf217aae436d69355fd5fdb9cdef741120c64`, подписант Opera Norway AS. [Скачать EXE](https://ftp.opera.com/pub/opera/desktop/138.0.6044.24/win/Opera_138.0.6044.24_Setup_x64.exe) · [Каталог Opera](https://get.geo.opera.com/ftp/pub/opera/desktop/138.0.6044.24/win/)
- **NTBox Studio.** Сначала собери ZIP NTBox Studio из исходников этого репозитория. Порядок локальной сборки и проверки есть в [руководстве](../management/PREPARATION.md#развёртывание-из-локальной-копии-git). Если собираешь из исходников, скачай [Zig 0.17.0](https://ziglang.org/news/0.17.0-released/), [CPython 3.11–3.13 x64](https://www.python.org/downloads/windows/) и [.NET Framework 4.7.2 Developer Pack](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net472).
- **Process Monitor**, если нужен дополнительный трейс. [Скачать с сайта Microsoft Sysinternals](https://learn.microsoft.com/sysinternals/downloads/procmon).

Перед установкой проверь скачанный EXE.

```powershell
$installer = (Resolve-Path '.\Opera_138.0.6044.24_Setup_x64.exe').Path
$expected = '0b2e3b6ba00785c0fa41390816aaf217aae436d69355fd5fdb9cdef741120c64'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $installer).Hash -ne $expected) {
    throw 'Unexpected Opera installer SHA-256'
}
Get-AuthenticodeSignature -LiteralPath $installer | Select-Object Status, SignerCertificate
```

## Подготовка комплекта

1. На тестовой Windows без Opera подготовь общий корень по [схеме развёртывания](../management/PREPARATION.md#структура-рабочего-каталога). Запускай CLI из собранного NTBox или распакуй ZIP в папку прогона в Lab. Создай проект через `NTBox Projects CLI.exe create`. Укажи общий корень через `--workspace` и закрепи `Lab` и `Portables` явными параметрами из [примера CLI](../management/PREPARATION.md#один-backend-для-wpf-и-ии). Укажи установщик через `prepare-configure` и запусти `prepare-before`. Для отдельного каталога установки под `%LOCALAPPDATA%\Programs` стандартные области подходят как отправная точка. Если папки `Programs` ещё нет, создай её **до первого снимка**, чтобы установщик добавил видимый отдельный подкаталог. Если снимки уже сделаны, мастер мог сгруппировать ресурсы по новой родительской папке. Выбирай такую строку только после проверки, что все её файлы и подкаталоги относятся к нужной установке. Формат команд и актуальную `revision` смотри в [руководстве CLI](../management/PREPARATION.md).
2. Установи Opera для текущего пользователя в отдельный каталог под `%LOCALAPPDATA%\Programs`. В установщике отключи назначение браузером по умолчанию, импорт настроек и создание ярлыков. Проверь версию в свойствах установленного `opera.exe`. Затем вызови `prepare-installed` и `prepare-after`. Если не хватает сведений о работе дочерних процессов и записях профиля, запиши запуск установленной Opera, открытие страницы и закрытие через Procmon, затем импортируй CSV с PID из этого сеанса через `prepare-trace-import`.
3. В `prepare-selection` забери каталог установки целиком, включая подкаталоги версии. Для реестра используй кандидатные записи Opera из `HKCU\Software\Opera Software` и `HKLM\Software\Opera Software` в представлении x64. Отметь их для сбора и перенаправления. Записи общих веток Windows, задачи обновления и регистрации браузера по умолчанию в исходную базу не включай.
4. Через `prepare-build` собери в новую папку, например `Portables\Opera-138.0.6044.24-x64`. Передай путь к установленному `opera.exe`, архитектуру `x64` и путь назначения. Используй запуск через `Start.exe`. Подготовленная база реестра и правила преобразования путей создаются из ресурсов текущего проекта. Готовый профиль с чужой машины для этого не требуется.

## Правила профиля из рабочего прогона

Сверь созданный профиль перед первым запуском. Изменения вноси через `profile-import`, `profile-settings`, `profile-preview` и `profile-apply` по [инструкции рабочего профиля](../management/WORKING_PROFILE.md#headless), чтобы планы рантайма соответствовали настройкам.

- Для этой зафиксированной сборки включи `application.arguments = ["--disable-update"]`. Обновляй комплект пересборкой. В испытании без этого аргумента команды двух задач обновления указывали на тестовую папку. С аргументом команды задач и проверенные данные Windows сохранились при двух запусках.
- `application.children = "inherit"`, `processes.restricted_token = "host"` и `processes.prefer_system32 = true`. Это настройки **данного прогона Opera**. Процессы с ограниченным токеном идут по хостовому маршруту с тем же токеном.
- `%APPDATA%\Opera Software` → `<storage.state>/roaming/Opera Software`.
- `%LOCALAPPDATA%\Opera Software` → `<storage.state>/local/Opera Software`.
- В `registry.owned_keys` добавь `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`, если используешь профиль проверенного прогона. В исходной локальной базе для этой ветки оставь пустое состояние. В испытании Opera пыталась создать значение `Opera Stable`. Такое правило перенаправляет **всю ветку Run для подключённых процессов**, поэтому они не увидят значения из Run хоста. Отдельный маршрут для одного значения этот рецепт не использует.

Для `profile-settings` можно начать с такого JSON. После `profile-import` возьми ревизию из результата и передай её через `--revision`. Поля папок и реестра сверяй с итоговым профилем.

```json
{
  "application.children": "inherit",
  "processes.restricted_token": "host",
  "processes.prefer_system32": true
}
```

## Проверка портативки

- Выполни `NTBox Studio CLI.exe check --bundle <папка портативки> --no-history`. Дальше проверяй запуск через `Start.exe` в среде без исходной установки Opera, например на отдельной Windows или после возврата тестовой ВМ к снимку до установки.
- Открой тестовую HTML-страницу с JavaScript. Проверь, что cookie или localStorage сохраняются после полного выхода и повторного запуска. Перенеси весь каталог в другое место и повтори проверку.
- Проверь, что в выбранных каталогах AppData и ветках реестра хоста не появились данные этого запуска. Отдельно сверь значение `Opera Stable` в HKCU Run и задачи обновления. Сохрани результат в Lab.

**Что проверено.** На исходной машине Opera этой версии уже проходила запуск, HTTP/HTTPS, JavaScript и сохранение состояния после выхода. Рецепт перенесён из отчёта того прогона. Повторный сквозной прогон с этим документом и перенос на другую Windows ещё предстоят.
