# Google Chrome 158.0.8127.108 x64 · Start — запуск через `Start.exe`

Для готового комплекта без `Start.exe` см. [рецепт прямого запуска](CHROME_DIRECT.md).

## Входные файлы

- Полный комплект NTBox Studio, собранный из исходников по [руководству](../management/PREPARATION.md). Для запуска отдельных CLI из `artifacts/cli` см. [параметры backend и Python](../management/PREPARATION.md#запуск-cli-и-подготовка-профиля).
- Официальный [Chrome Enterprise x64 MSI](https://dl.google.com/dl/chrome/install/googlechromestandaloneenterprise64.msi). Это ссылка на текущий пакет. Для точного повтора нужен сохранённый MSI с SHA-256 `e2203d4eb872e45ab6ccae4e83a4835be62b79a9a9da63fd2446b108628af86e`. Если хеш отличается, зафиксируй новую версию установленного EXE и проверь её отдельно. [Страница Google](https://chromeenterprise.google/download/).

## Подготовка

1. На тестовой Windows проверь Authenticode MSI и зафиксируй SHA-256. Установи браузер штатно. В проверенном прогоне файлы были в `C:\Program Files\Google\Chrome\Application`. Проверь версию `chrome.exe` и наличие папки версии с `chrome.dll`.
2. Создай проект через Projects CLI. Копируй каталог `Application` целиком в `App` отдельного исходника в Lab. Создай профиль через `backend/tools/bundle.py init <Source> --exe App/chrome.exe --id "Chrome 158.0.8127.108" --project-file <Lab-проект/project.json>`, используя Python из готовой Studio. Выставь `storage.payload = "App"` и `application.working_directory = "App"`.
3. Оставь исходную базу реестра пустой. В `registry.owned_keys` укажи `HKEY_CURRENT_USER\Software\Google\Chrome`. Перенаправь `%LOCALAPPDATA%\Google\Chrome\User Data` в `.ntbox/state/User Data`. Дополнительные параметры профиля:

```toml
[processes]
restricted_token = "host"
prefer_system32 = true
```

4. Запусти `NTBox Studio CLI.exe package --bundle <Source> --output <новая папка> --arch x64 --project-file <Lab-проект/project.json> --no-history`. Проверь планы через `check --bundle <комплект> --no-history` и запусти браузер через `Start.exe`. В проверенном варианте дополнительных постоянных аргументов для пути профиля не было.

## Проверка

Проверь открытие тестовой страницы, сохранение `localStorage` после полного выхода и повторного запуска, затем перенеси весь комплект и повтори запуск. Сравни каталог `User Data` установленного Chrome до и после. Сервисы обновления и регистрации исходной установки в комплект не входят.

**Что проверено.** В ВМ прошли три запуска и сохранение `localStorage` после переноса. Исходный `User Data` не изменился. Chrome в той ВМ был установлен, проверка на Windows без Chrome ещё нужна.

## Независимый экземпляр на папку

Перед сборкой укажи `application.instance_policy = "chrome-profile"` и оставь
`application.arguments = []`. При `storage.state = ".ntbox/state"` направь
`%LOCALAPPDATA%/Google/Chrome/User Data` в
`.ntbox/state/AppDataLocal/Google/Chrome/User Data`.

Добавь в исходный REG значение `"UserDataDir"=""` в
`HKEY_CURRENT_USER\Software\Policies\Google\Chrome`. В `paths.json` создай
элемент `state_values` с этим ключом, `name: "UserDataDir"` и тем же путём в
`target`. Добавь ветку Chrome Policies и ветку `Run` в `owned_keys`, как в
[описании формата](../management/PROFILE_OPTIONS.md#поведение-экземпляров-chrome).

Для Start исключи поля `bootstrap` прямого переходника и добавленный
`App/VERSION.dll` из исходника. Собери профиль и проверь повторный запуск с
`Start.exe -- <URL>`. Для сравнения разных копий используй разные ссылки и
сверь их по историям браузера.
