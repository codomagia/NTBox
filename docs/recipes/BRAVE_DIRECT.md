# Brave 1.100.62 x64 · Direct — прямой запуск `brave.exe`

Подготовь отдельный исходник по разделу «Установка и подготовка» [рецепта Start](BRAVE_START.md). Настрой профиль по разделу «Общие настройки независимых экземпляров» этого же рецепта.

## Прямой запуск независимых копий

Для двух независимых комплектов Brave 1.100.62 x64 используй ранний переходник.
Аргументы в `ntbox.toml` остаются пустыми, пользователь запускает оригинальный
`App/brave.exe`.

```powershell
python -B scripts/build_proxy.py --arch x64 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c --entry-mode entry --activate-existing --local-appdata --chromium-profile-dir "BraveSoftware/Brave-Browser/User Data"
```

Скопируй `artifacts/runtime/proxy-x64/entry-activate-existing/local-appdata/chromium-url/BraveSoftware/Brave-Browser/User Data/VERSION.dll`
в `App/VERSION.dll` рабочего исходника. Переходник задаёт `LOCALAPPDATA`
процесса как `AppDataLocal` внутри `storage.state` до выбора экземпляра.

Проверены две одновременно открытые копии. Повторный запуск без аргументов
активировал нужное окно и сохранил один брокер на папку. Через штатный
ProcessSingleton Chromium проверена доставка одиночной HTTP(S)-ссылки
в экземпляр этой же папки. Каталог профиля выбирается параметром сборки
переходника. В ярлыке или `ntbox.toml` параметр профиля не требуется.
Закрепление на панели задач отдельно не проверялось.

В секцию `[application]` добавь:

```toml
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"
```

## Сборка

```powershell
$output = '<новая папка Direct в Portables>'
$checkout = (Get-Location).Path
$cli = Join-Path $checkout 'artifacts\cli\NTBox Studio CLI.exe'
$backend = Join-Path $checkout 'src\management\tools\operations_backend.py'
& $cli package --bundle $source --output $output --arch x64 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'Ошибка package' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'Ошибка check' }
```

Запусти `App/brave.exe`. Общие результаты и ограничения приведены в [рецепте Start](BRAVE_START.md).
