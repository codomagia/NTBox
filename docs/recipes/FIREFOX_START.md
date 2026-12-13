# Mozilla Firefox 158.0.1 x64 · Start — запуск через `Start.exe`

Для готового комплекта без лаунчера см. [рецепт прямого запуска](FIREFOX_DIRECT.md).

## Входные файлы

- Полный комплект NTBox Studio, собранный из исходников по [руководству](../management/PREPARATION.md). Для запуска отдельных CLI из `artifacts/cli` см. [параметры backend и Python](../management/PREPARATION.md#запуск-cli-и-подготовка-профиля).
- Полный подписанный установщик Windows x64. Для сверки локальной копии `Firefox Setup 158.0.1.exe` использован SHA-256 `8b86b428e7d42d7a475d3074fd150dd5a3bd8bd9524ce2da08eafb76376cb656` и подписант Mozilla Corporation. Скачивай с [официальной страницы Mozilla](https://www.mozilla.org/firefox/all/) или из [архива выпусков](https://archive.mozilla.org/pub/firefox/releases/). Версия и язык могут менять SHA-256. Для другой копии запиши источник, подпись, фактическую версию и хеш.

## Подготовка

1. Для автономной сборки возьми файлы официальным параметром `/ExtractDir=<абсолютный путь>`. Передай его как единственный аргумент установщика. Найди извлечённый каталог, содержащий `firefox.exe` и `application.ini`, и перенеси его целиком в `App` исходника в Lab. Проверь версию в `application.ini`. [Документация Mozilla](https://firefox-source-docs.mozilla.org/browser/installer/windows/installer/FullConfig.html#command-line-options)
2. Создай проект через Projects CLI. Используй `backend/tools/bundle.py init <Source> --exe App/firefox.exe --id "Firefox 158.0.1 x64" --project-file <Lab-проект/project.json>` через Python готовой Studio. В профиле установи `storage.payload = "App"`, `application.working_directory = "App"`, `application.arguments = ["-no-remote", "-profile", "../.ntbox/state/firefox-profile"]` и `processes.restricted_token = "host"`. Оставь пустую базу реестра. Добавь виртуальное владение ветками `Software\Mozilla\Firefox` и `Software\Mozilla\Mozilla Firefox` в HKCU и HKLM.
3. Перенаправь `%APPDATA%\Mozilla\Firefox`, `%LOCALAPPDATA%\Mozilla\Firefox`, `%LOCALAPPDATA%\Mozilla\updates` и `%PROGRAMDATA%\Mozilla` в соответствующие папки `roaming`, `local` и `programdata` внутри `.ntbox/state`. В `App/distribution/policies.json` положи настройки Firefox, управляющие фоновой интеграцией:

```json
{"policies":{"DisableAppUpdate":true,"DisableDefaultBrowserAgent":true,"DontCheckDefaultBrowser":true}}
```

Обновляй такой комплект пересборкой с проверенной новой версией Firefox. [Политика обновлений](https://firefox-admin-docs.mozilla.org/reference/policies/disableappupdate/) · [Политика Default Browser Agent](https://firefox-admin-docs.mozilla.org/reference/policies/disabledefaultbrowseragent/)

4. Собери `NTBox Studio CLI.exe package --bundle <Source> --output <новая папка> --arch x64 --project-file <Lab-проект/project.json> --no-history`. Создай пустой каталог `.ntbox/state/firefox-profile` внутри готового комплекта перед первым запуском. Относительный аргумент `-profile` разрешается от `App`. Проверь `check --bundle <комплект> --no-history` и запускай через `Start.exe`.

## Проверка

Дополнительные аргументы Firefox передавай через `Start.exe --taskbar`,
например `Start.exe --taskbar --headless --screenshot <путь.png> about:blank`.
Без `--taskbar` лаунчер отклоняет произвольные аргументы с кодом 64.

Открой локальную страницу с JavaScript и `localStorage`. Закрой Firefox, перенеси весь комплект и проверь, что данные прочитались. Сравни до и после AppData и ProgramData Mozilla, ветки Mozilla в HKCU/HKLM, записи Run и задачи Mozilla/Firefox. У прежней сборки повторно появлялись задача обновления и файлы ProgramData.

**Результат проверки:** в ВМ без обычной установки Firefox два запуска через `Start.exe` с `--headless --screenshot` завершились с кодом 0. Второй запуск из копии в другой папке прочитал значение `localStorage` первого. В проверенных путях AppData и ProgramData, ветках Mozilla, Run и задачах изменений не обнаружено. При попытке переименовать исходную тестовую папку сразу после выхода Windows вернула `WinError 5`, поэтому перенос проверен копированием. Полный обычный установочный цикл и длительная фоновая работа отдельно не проверялись.

### Общая настройка экземпляров

Если нужно запускать несколько копий и передавать ссылки уже открытой копии,
задай `application.instance_policy = "firefox-profile"` и `arguments = []`
перед упаковкой с актуальными компонентами. Используй
[правила хранения профиля и запуска](../management/PROFILE_OPTIONS.md#поведение-экземпляров-firefox).
Для Direct собери переходник заново с именованным экспортом по шагам выше.
