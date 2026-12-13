# Vivaldi 8.3.4191.52 x64 · Start — запуск через `Start.exe`

Для готового комплекта с самоподхватом NTBox см. [рецепт прямого запуска](VIVALDI_DIRECT.md).

## Входные файлы

- Полный комплект NTBox Studio, собранный из исходников по [руководству](../management/PREPARATION.md). Для запуска отдельных CLI из `artifacts/cli` см. [параметры backend и Python](../management/PREPARATION.md#запуск-cli-и-подготовка-профиля).
- Официальный установщик `Vivaldi.8.3.4191.52.x64.exe`, 160 177 064 байта.
  SHA-256 `1569743dfbaeccbf968767e661c4899e7e6c3dfb383295a69b8ec7d33f98a77d`.
  Проверь Authenticode. Подписант проверенной копии — Vivaldi Technologies AS.
  [Скачать EXE x64](https://downloads.vivaldi.com/stable/Vivaldi.8.3.4191.52.x64.exe) · [Примечания к выпуску](https://vivaldi.com/blog/desktop/minor-update-six-8-3/).

## Подготовка

1. Получи каталог `Application` штатным установщиком в отдельной тестовой папке.
   Для получения отдельной копии в окне установки выбери Advanced → Install
   Standalone. Если Windows-интеграция для опыта не нужна, оставь регистрацию
   standalone выключенной. [Инструкция Vivaldi](https://help.vivaldi.com/desktop/install-update/standalone-version-of-vivaldi/).
2. Создай проект через Projects CLI. Скопируй `Application` целиком в `App`
   отдельного исходника в Lab. Убедись, что есть `App/vivaldi.exe` и папка
   `App/8.3.4191.52`. Создай профиль инструментом `backend/tools/bundle.py init
   <Source> --exe App/vivaldi.exe --id "Vivaldi 8.3.4191.52" --project-file
   <Lab-проект/project.json>` через Python Studio. В готовом профиле должны быть
   `application.working_directory = "App"`, `application.children = "inherit"`,
   `application.arguments = []`, `storage.payload = "App"` и
   `storage.state = ".ntbox/state"`.
3. Оставь исходную базу реестра пустой. В существующей секции `[registry]`
   укажи `owned_keys = ['HKEY_CURRENT_USER\Software\Vivaldi']`, затем добавь
   параметры процессов и перенаправление профиля:

```toml
[processes]
restricted_token = "host"
prefer_system32 = true

[[redirects]]
source = '%LOCALAPPDATA%\Vivaldi\User Data'
target = '.ntbox/state/User Data'
```

4. Собери `NTBox Studio CLI.exe package --bundle <Source> --output <новая папка>
   --arch x64 --project-file <Lab-проект/project.json> --no-history`.
   Выполни `check --bundle <комплект> --no-history`, затем запускай через `Start.exe`.

## Проверка и границы

Открой локальную страницу после появления окна, запиши метку в `localStorage`
и полностью закрой браузер. Скопируй комплект в другую папку, открой ту же
страницу и проверь метку. Убедись, что профиль появился в `.ntbox/state/User Data`.
Сравни каталоги Vivaldi в AppData и ProgramData, ветки Vivaldi в HKCU/HKLM,
соответствующие записи Run и задачи планировщика.

**Проверено в ВМ.** На тестовой копии два запуска завершились кодом 0.
При втором запуске из другой папки JavaScript прочитал сохранённую метку.
Проверенные файлы, реестр, автозапуск и задачи остались без изменений.
Страницу в успешном тесте открывали после запуска. При первом запуске
переданный в командной строке URL не открылся, а в логе были ошибки запуска
`update_notifier.exe`. Автообновление и перенос зашифрованных паролей между
разными учётными записями отдельно не проверялись.
