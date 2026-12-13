# Picasa 3.9 x86 · Direct — прямой запуск `Picasa3.exe`

В отдельной папке Lab выполни разделы «Исходные материалы» и «Подготовка» [рецепта Start](PICASA_START.md). Используй ту же базу реестра и правила перенаправления.

## Переходник

Для прямого варианта нужен x86 `VERSION.dll` с запуском на точке входа EXE.
  Штатная сборка NTBox создаёт `artifacts/runtime/proxy-x86/entry/VERSION.dll`;
  отдельно его можно собрать так:

```powershell
python -B scripts/build_proxy.py --arch x86 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c --entry-mode entry
```

Для прямого варианта скопируй x86 `entry/VERSION.dll` в `App`. Если такой файл уже
есть в исходной папке, не перезаписывай его без анализа. Добавь в
`[application]`:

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
& $cli package --bundle $source --output $output --arch x86 --no-history --backend $backend --python $python
if ($LASTEXITCODE -ne 0) { throw 'Ошибка package' }
& $cli check --bundle $output --no-history
if ($LASTEXITCODE -ne 0) { throw 'Ошибка check' }
```

Запусти `App/Picasa3.exe` напрямую. Отчёт `.ntbox/reports/proxy-bootstrap-*.json` подтверждает подключение при `stage=4/status=0`. Для раннего переходника ожидается режим `proxy-entry-x86`. Подробности и ограничения совместного прогона приведены в [рецепте Start](PICASA_START.md).
