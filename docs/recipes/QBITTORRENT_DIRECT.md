# qBittorrent 5.3.1 x64 · Direct — прямой запуск `qbittorrent.exe`

В отдельной папке Lab выполни разделы «Исходные материалы» и «Подготовка» [рецепта Start](QBITTORRENT_START.md). Используй ту же базу реестра и правила перенаправления.

## Переходник

Для прямого запуска — `artifacts/runtime/proxy-x64/VERSION.dll`, собираемый
  штатной сборкой NTBox или командой:

```powershell
python -B scripts/build_proxy.py --arch x64 --definition src/runtime/bootstrap/version.def --dll-name VERSION.dll --export-wrapper src/runtime/bootstrap/version.c
```

Для прямого варианта скопируй собранный `VERSION.dll` в `App`; если файл с
таким именем уже присутствует, сначала выясни его назначение. В `[application]`
добавь:

```toml
bootstrap = "export-proxy"
bootstrap_dll = "App/VERSION.dll"
```

## Упаковка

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

Запусти `App/qbittorrent.exe` напрямую. Отчёт `.ntbox/reports/proxy-bootstrap-*.json` подтверждает подключение при `stage=4/status=0`. Подробности и ограничения совместного прогона приведены в [рецепте Start](QBITTORRENT_START.md).
