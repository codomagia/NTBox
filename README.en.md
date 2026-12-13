# NTBox

**For supported applications, NTBox helps package portable Windows applications without Turbo Studio or VMware ThinApp.** The application stays in an ordinary folder with its original EXE and DLL files. The NTBox profile, local registry database, and user data sit alongside them. Move the entire folder to take the application with you. NTBox preserves the original binaries byte for byte, keeping their existing digital signatures intact.

**Direct is the preferred launch method.** Open the original executable, such as `firefox.exe`, and NTBox loads automatically. The optional `Start.exe` launcher supports applications that require a different startup sequence.

[Русский](README.md) · [English](README.en.md)

NTBox source code is available under the [MIT License](LICENSE). Third-party dependencies and packaged applications have their own licenses.

**Status — experimental prototype.** The primary authoring workflow uses the **CLI with an AI coding agent**. The experimental Studio wizard can inspect projects and perform manual operations. Finished bundles run without Studio, the CLI, or Python.

## How NTBox redirects requests

The approach uses **NT APIs in `ntdll.dll`** and Win32 hooks. Many file and registry requests reach this layer. For example, a file open can reach `NtCreateFile`, and a registry key open can reach `NtOpenKeyEx`. Adapters inside `ntbox_runtime.dll` intercept supported calls, match them against the profile rules, and redirect selected requests to resources in the bundle. Windows handles requests outside the profile. The same runtime works across application profiles.

| Component | Role |
| --- | --- |
| `ntbox_runtime.dll` | Maps file paths to bundle directories, routes registry access, and applies child-process rules and supported local COM activation. |
| `ntbox_broker.exe` | Coordinates local registry state across attached processes over a named pipe. Writes are saved in a copy-on-write layer over the initial database. |
| `ntbox.toml` and prepared plans | TOML defines the executable, arguments, directory mappings, registry scopes, and child-process policy. Authoring tools generate plans for the native runtime. |

Suppose an application requests `%APPDATA%\Vendor\App\settings.ini`. The file adapter matches the path against the profile and routes it to a state directory within the bundle. The application keeps using its usual path. After a move, NTBox resolves the effective path relative to the bundle's new location.

For selected registry keys, the registry adapter uses a local database with a persistent copy-on-write layer. An application can write a value and immediately read back the updated data. When several processes attach to one bundle, `ntbox_broker.exe` coordinates their shared registry state over a named pipe. WOW64 registry views are tracked separately.

## Two ways to attach the shared runtime

### 1. Direct — run the original executable

Open the application as usual. For example, launch `App/firefox.exe` or create a shortcut to it. Windows loads a local adapter DLL that attaches the shared NTBox runtime and forwards supported calls to the original library.

Check that the application loads the adapter and that the runtime starts **before the first request that needs redirecting**. If the runtime starts on the first call to an exported function, the application may already have created a profile on the host. Recheck initialization order and child processes after application updates.

[Build and verify Direct (Russian)](docs/management/DLL_BOOTSTRAP.md) · [Firefox example (Russian)](docs/recipes/FIREFOX_DIRECT.md)

### 2. Start — optional launcher

If a suitable adapter is unavailable or loads too late, build a Start bundle. Users launch it by opening `Start.exe`.

`Start.exe` reads the prepared launch plan, starts the bundle's broker, and creates the main process suspended. It attaches `ntbox_runtime.dll` and resumes execution. The profile controls which supported child processes attach to the runtime and which run directly in Windows.

The entry method determines **when the runtime starts**. The runtime adapters and profile rules determine **where requests go**.

## Authoring tools

| Tool | Use |
| --- | --- |
| `NTBox Projects CLI.exe` | Create projects, capture snapshots, import traces, select resources, and build bundles. Mutating `prepare-*` operations accept JSON requests and return machine-readable results. |
| `NTBox Studio CLI.exe` | Check and diagnose bundles. `capabilities` lists operations, `check` checks a prepared bundle, and `diagnostics` exports a diagnostic archive. |
| **Process Monitor (Procmon, Sysinternals)** | Optionally trace the installed application. Record in Procmon, then import the CSV and the relevant process IDs from that session into NTBox. |
| `NTBox Studio.exe` | Experimental WPF GUI. Its preparation wizard and Projects CLI use the same Python backend. |
| **Zig, Python, and the .NET Framework C# compiler** | Zig builds the native C components, Python powers analysis and preparation, and the C# compiler builds Studio and the CLI tools. |

## From installation to a portable bundle

1. Create a project and capture a baseline before installing the application. The default scan covers a defined set of areas. An expanded scan covers accessible areas on local fixed drives and in the registry.
2. Run the original installer and capture the second snapshot. The comparison shows observed changes. File comparison uses metadata. Selected files are checked with SHA-256 when copied into the bundle.
3. If needed, perform the target workflow under Procmon and import the CSV. Snapshots show state changes. Traces show observed operations. NTBox retains them as separate sources of evidence.
4. Make two independent decisions for each candidate. **Collect** includes the initial data in the bundle. **Redirect** routes future requests to bundle resources. The current wizard labels the second option `Виртуализируем` (Virtualize), and Projects CLI uses the JSON field `virtualize`. Choose the main executable and build into a new directory.
5. Open the original EXE for Direct or `Start.exe` for Start. Test the required features, persistence, and moving the folder. Test on a Windows system without the original installation to check for external dependencies.

`Lab` holds the working project, snapshots, traces, and selection decisions. `Portables` holds finished bundles. [Commands, JSON requests, and preparation limits](docs/management/PREPARATION.md) · [Minimal profile](examples/minimal/README.md)

### Recipes

Select the executable you want to launch to open the corresponding build recipe in Russian.

| Application | Direct · original EXE | Start · launcher |
| --- | --- | --- |
| Opera | [`opera.exe`](docs/recipes/OPERA_DIRECT.md) | [`Start.exe`](docs/recipes/OPERA_START.md) |
| Google Chrome | [`chrome.exe`](docs/recipes/CHROME_DIRECT.md) | [`Start.exe`](docs/recipes/CHROME_START.md) |
| Mozilla Firefox | [`firefox.exe`](docs/recipes/FIREFOX_DIRECT.md) | [`Start.exe`](docs/recipes/FIREFOX_START.md) |
| Vivaldi | [`vivaldi.exe`](docs/recipes/VIVALDI_DIRECT.md) | [`Start.exe`](docs/recipes/VIVALDI_START.md) |
| Brave | [`brave.exe`](docs/recipes/BRAVE_DIRECT.md) | [`Start.exe`](docs/recipes/BRAVE_START.md) |
| Obsidian | [`Obsidian.exe`](docs/recipes/OBSIDIAN_DIRECT.md) | [`Start.exe`](docs/recipes/OBSIDIAN_START.md) |
| Picasa | [`Picasa3.exe`](docs/recipes/PICASA_DIRECT.md) | [`Start.exe`](docs/recipes/PICASA_START.md) |
| qBittorrent | [`qbittorrent.exe`](docs/recipes/QBITTORRENT_DIRECT.md) | [`Start.exe`](docs/recipes/QBITTORRENT_START.md) |

Results apply to the versions and scenarios documented in each recipe.

Recipes for **Premiere Pro and GX Works2** are available in the [Telegram discussion](https://t.me/codomagia/5497).

## Quick start

Choose a workspace root, for example `D:\NTBox`, and follow the
[workspace layout](docs/management/PREPARATION.md#структура-рабочего-каталога).
Build NTBox in the checkout and run the CLI from `artifacts/cli`.

```powershell
& '.\NTBox Studio CLI.exe' capabilities
$workspace = 'D:\NTBox'
$roots = @('--workspace', $workspace, '--lab', (Join-Path $workspace 'Lab'),
           '--portables', (Join-Path $workspace 'Portables'))
$project = & '.\NTBox Projects CLI.exe' create @roots --name 'My application' | ConvertFrom-Json
$id = (Get-Content -LiteralPath (Join-Path $project.path 'project.json') -Raw | ConvertFrom-Json).project_id
& '.\NTBox Projects CLI.exe' prepare-status @roots --project-id $id
```

Continue with `prepare-configure`, `prepare-before`, `prepare-installed`, `prepare-after`, optionally `prepare-runtime` and `prepare-trace-import`, then `prepare-selection` and `prepare-build`. Each mutating request uses the `revision` from the current project state.

## First task for an AI coding agent

Paste this into Codex, Antigravity, or Claude Code with access to files and PowerShell on Windows.
[Dependency downloads and run modes](docs/management/DEPENDENCIES.md).

```text
Read README.en.md and the workspace layout in docs/management/PREPARATION.md.
Workspace root: <for example D:\NTBox>. Clone <repository URL or local path>
into the NTBox-source child directory once per version. Reuse that checkout
for later runs and record its commit. Use tools from PATH or the shared Tools
directory and keep caches in .cache. Store installers in Installers, projects
and test copies in Lab, and validated bundles in Portables. Start a new
workspace with empty Lab and Portables directories. Pass --workspace and
explicit --lab and --portables to Projects CLI. Read the Lab layout in
docs/management/PREPARATION.md and read docs/management/DEPENDENCIES.md. Before copying
or downloading dependencies, ask whether this is an internal test using
the local archive or a final clean run with fresh official downloads.
Use the mode and source if I already specified them. Check Zig, Python,
and the .NET Framework compiler. For a local MinHook ZIP, use
scripts/fetch_minhook.py --archive <ZIP path>. Build from source and run tests.

Application and version: <name and version>
Original installer: <path to EXE/MSI>
Acceptance checks: <e.g. open, edit and save a project, compile it,
close the app, and open the project from the relocated bundle>

Create the project with NTBox Projects CLI and record its path and full
Project ID. Save the run report under the project's runs directory and
test copies in Lab/.runs. Review the baseline scan
scope and capture it before installation. Coordinate installer execution
with me and wait for confirmation before taking the second snapshot.
Propose which resources to collect and which requests to redirect,
with evidence for each decision. Offer Direct first. Verify that the runtime
starts before the first request that needs redirecting. If Direct is
unavailable, explain why and offer the Start.exe launcher.
If a Procmon trace is needed, describe the scenario to record and which
process IDs to import. Build into a new folder in Portables. Run list to
verify the roots, the embedded Project ID and bundle path, and an empty
issues list. Test the required workflows and update the project report.
Ask separately before deleting or rolling back host data.
```

## Build from source

This requires Windows x64, Zig 0.17.0, Python 3.11–3.13, and the .NET Framework 4.7.2 Developer Pack. The managed component also requires the .NET 2.0 compiler, provided on Windows 11 25H2 by the .NET Framework 3.5 feature. Run from the repository root:

```powershell
python -B scripts/fetch_minhook.py
python -B scripts/build.py
python -B scripts/test_all.py
```

For a first deployment, see the .NET installation order in [DEPENDENCIES.md](docs/management/DEPENDENCIES.md). Recipes use the complete Studio kit. For individual CLI executables in `artifacts/cli`, see [CLI flags and profile requirements](docs/management/PREPARATION.md#запуск-cli-и-подготовка-профиля).

## Prototype limits

NTBox redirects requests according to the profile. Operations outside those rules can leave changes on the host. NTBox is not a security sandbox. The wizard does not package or redirect Windows services, drivers, or scheduled tasks. Test COM activation, child processes, and Windows integration for the specific application and version.
