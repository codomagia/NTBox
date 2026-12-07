# Дистрибутивы для развёртывания NTBox

## Выбор источника до развёртывания

Перед загрузкой или копированием зависимостей агент уточняет у пользователя тип
прогона и источник. Если пользователь уже указал оба, используй его выбор.

> Это внутренний тест или итоговая проверка с нуля? Копируем проверенные
> дистрибутивы из локального архива или скачиваем нужные версии заново
> с официальных источников?

- **Внутренний тест.** Сначала проверь уже доступные инструменты и локальный
  архив `DeploymentPackages`. Скопируй в рабочую среду только нужные файлы
  и сверь их с `SHA256SUMS.txt`. Если чего-то нет, назови недостающие
  пакеты и уточни, можно ли скачать их.
- **Итоговая проверка развёртывания.** Начинай в чистой среде и загружай
  зависимости заново по официальным ссылкам. Используй версии, требуемые
  проверяемым коммитом NTBox. Запиши URL, версию, SHA-256 и коммит NTBox
  в отчёт Lab. Так проверяется путь пользователя от исходников до сборки.
- Если для итоговой проверки пользователь выбрал локальные файлы, обозначь
  это в отчёте. Такой прогон проверяет сборку с подготовленными зависимостями.

Локальный архив располагается рядом с папками исходников, `Lab` и `Installers`.
На другом ПК запроси его путь или следуй выбранному сценарию загрузки.
`DeploymentPackages` содержит исходные ZIP и установщики инструментов. `Tools`
содержит развернутые утилиты. Установщики целевых программ хранятся в `Installers`.
Архив инструментов хранится вне репозитория и комплекта приложения.

## Официальные источники

| Пакет Windows x64 | Версия и применение | Источник |
|---|---|---|
| Zig | 0.17.0 для текущего воспроизводимого прогона | [ZIP](https://ziglang.org/download/0.17.0/zig-x86_64-windows-0.17.0.zip) · [SHA-256 в индексе Zig](https://ziglang.org/download/index.json) |
| CPython | 3.11.9 для повторения теста. Для чистого прогона допустим полный x64 CPython поддерживаемой ветки 3.11–3.13 | [Установщик 3.11.9](https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe) · [Релиз 3.11.9](https://www.python.org/downloads/release/python-3119/) · [Выпуски Windows](https://www.python.org/downloads/windows/) |
| .NET Framework Developer Pack | 4.7.2, офлайн-установщик с reference assemblies | [Developer Pack](https://dotnet.microsoft.com/en-us/download/dotnet-framework/thank-you/net472-developer-pack-offline-installer) |
| Git for Windows | MinGit 2.52.0 для теста. Подходит и уже доступный Git | [ZIP](https://github.com/git-for-windows/git/releases/download/v2.52.0.windows.1/MinGit-2.52.0-64-bit.zip) · [Релиз и SHA-256](https://github.com/git-for-windows/git/releases/tag/v2.52.0.windows.1) |
| MinHook | Точный коммит указан в `scripts/minhook.lock.json` | [ZIP зафиксированного коммита](https://codeload.github.com/TsudaKageyu/minhook/zip/c3fcafdc10146beb5919319d0683e44e3c30d537) |
| Process Monitor | Дополнительный трейс. Для воспроизводимости запиши версию EXE, поскольку ссылка Microsoft обновляется | [ZIP](https://download.sysinternals.com/files/ProcessMonitor.zip) · [Страница Microsoft](https://learn.microsoft.com/en-us/sysinternals/downloads/procmon) |
| .NET Framework 3.5 / компилятор .NET 2.0 | Системный компонент для managed-сборки. Для офлайн-развёртывания на поддерживаемых версиях Windows нужна подходящая к гостевой системе установочная среда с `sources\sxs` | [Microsoft — установка через DISM](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/deploy-net-framework-35-by-using-deployment-image-servicing-and-management--dism?view=windows-11) |

Если после включения NetFx3 Windows требует перезапуск (например, DISM
вернул 3010), перезагрузи Windows перед установкой 4.7.2 Developer Pack.
[Порядок развёртывания](PREPARATION.md#развёртывание-из-локальной-копии-git)

При заготовке архива сверяй хеш с опубликованным SHA-256, если он есть.
У подписанных установщиков проверь Authenticode. Для локальной копии
зафиксируй SHA-256 даже там, где поставщик его отдельно не публикует.

Для MinHook во внутреннем тесте передай скачанный ZIP напрямую. Скрипт сверит
файлы с `scripts/minhook.lock.json` без скачивания архива:

```powershell
python -B scripts/fetch_minhook.py --archive '<путь к ZIP MinHook>'
```
