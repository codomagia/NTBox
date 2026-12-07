using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

namespace NTBox.Studio {
    public sealed class OperationResult {
        public string format="ntbox-operation-result";
        public int version=1;
        public string task_id,operation,bundle,status="running",summary,error_code,started_utc=DateTime.UtcNow.ToString("o"),finished_utc;
        public int owner_pid=Process.GetCurrentProcess().Id,progress;
        public Dictionary<string,object> result=new Dictionary<string,object>();
        public List<string> errors=new List<string>(),warnings=new List<string>(),artifacts=new List<string>();
    }
    // Shared source compiled into Studio and the console tool; no WPF or Python
    // dependency for check, diagnostics, tasks and runtime updates.
    public static class Operations {
        static string RootPath(string path) {string full=Path.GetFullPath(path);return full.Length>Path.GetPathRoot(full).Length?full.TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar):full;}
        public static string Get(Dictionary<string,string> options,string name,string fallback="") {string value;return options.TryGetValue(name,out value)?value:fallback;}
        public static string Required(Dictionary<string,string> options,string name) {string value=Get(options,name);if(string.IsNullOrWhiteSpace(value))throw new ArgumentException("Missing --"+name);return value;}
        public static string Quote(string value) {
            var output=new StringBuilder("\"");int slashes=0;
            foreach(char c in value) {if(c=='\\') {slashes++;continue;}if(c=='"') {output.Append('\\',slashes*2+1).Append('"');slashes=0;continue;}output.Append('\\',slashes).Append(c);slashes=0;}
            return output.Append('\\',slashes*2).Append('"').ToString();
        }
        public static void SafeTarget(string root,string target) {
            root=RootPath(root);target=Path.GetFullPath(target);string prefix=root.EndsWith(Path.DirectorySeparatorChar.ToString(),StringComparison.Ordinal)?root:root+Path.DirectorySeparatorChar;
            if(!target.Equals(root,StringComparison.OrdinalIgnoreCase) && !target.StartsWith(prefix,StringComparison.OrdinalIgnoreCase))throw new IOException("Target escapes bundle");
            FileSystemInfo current=Directory.Exists(target)?(FileSystemInfo)new DirectoryInfo(target):new FileInfo(target);
            while(current!=null) {
                if(current.Exists && (current.Attributes&FileAttributes.ReparsePoint)!=0)throw new IOException("Linked target is unsupported: "+current.FullName);
                if(current.FullName.Equals(root,StringComparison.OrdinalIgnoreCase))break;
                current=current is DirectoryInfo?((DirectoryInfo)current).Parent:((FileInfo)current).Directory;
            }
        }
        static string Read(string path) {
            using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
            using(var reader=new StreamReader(stream,Encoding.UTF8))return reader.ReadToEnd();
        }
        static void Replace(string source,string target) {if(File.Exists(target))File.Replace(source,target,null);else File.Move(source,target);}
        static void AtomicJson(string path,object data) {
            string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
            try {File.WriteAllText(temp,Profile.Json().Serialize(data),new UTF8Encoding(false));Replace(temp,path);}
            finally {if(File.Exists(temp))File.Delete(temp);}
        }
        public static List<OperationResult> Tasks(string bundle) {
            string root=RootPath(bundle),folder=Path.Combine(root,".ntbox","tasks");SafeTarget(root,folder);
            var tasks=new List<OperationResult>();if(!Directory.Exists(folder))return tasks;
            foreach(string path in Directory.GetFiles(folder,"*.json")) {
                try {
                    SafeTarget(root,path);if(new FileInfo(path).Length>2*1024*1024)continue;
                    string raw=Read(path);var marker=Profile.Json().Deserialize<Dictionary<string,object>>(raw);
                    if(marker==null || !marker.ContainsKey("format") || Convert.ToString(marker["format"])!="ntbox-operation-result" || !marker.ContainsKey("version") || !(marker["version"] is int) || (int)marker["version"]!=1)continue;
                    var record=Profile.Json().Deserialize<OperationResult>(raw);
                    if(record!=null && record.format=="ntbox-operation-result" && record.version==1 && !string.IsNullOrEmpty(record.task_id) && Path.GetFileNameWithoutExtension(path)==record.task_id && new[]{"running","completed","failed"}.Contains(record.status) && record.errors!=null && record.artifacts!=null && record.result!=null && record.progress>=0 && record.progress<=100)tasks.Add(record);
                } catch(IOException) {} catch(ArgumentException) {} catch(InvalidOperationException) {} catch(FormatException) {}
            }
            return tasks.OrderByDescending(t=>t.started_utc,StringComparer.Ordinal).ToList();
        }
        static void TrimHistory(string root) {
            var complete=Tasks(root).Where(t=>t.status!="running").ToList();
            foreach(var task in complete.Skip(40)) {
                string path=Path.Combine(root,".ntbox","tasks",task.task_id+".json");
                try {SafeTarget(root,path);File.Delete(path);}catch(IOException) {}catch(UnauthorizedAccessException) {}
            }
        }
        public static OperationResult Run(string operation,string bundle,Dictionary<string,string> options) {
            var task=new OperationResult {operation=operation,bundle=RootPath(bundle),task_id=DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff")+"-"+Guid.NewGuid().ToString("N").Substring(0,12)};
            string journal=null;
            Action<int,string> progress=(percent,message)=>{task.progress=percent;task.summary=message;if(journal!=null)AtomicJson(journal,task);};
            try {
                if(!new[]{"profile-from-com","com-closure","check","diagnostics","update","prepare-profile","prepare","package","capture-inventory","capture-plan","capture-export","environment-sample","environment-compare","registry-snapshot","registry-compare","selection-from-diff","profile-from-export","capture-rebase","environment-project","audit-profile-draft"}.Contains(operation))throw new ArgumentException("Unknown operation: "+operation);
                if(!Directory.Exists(task.bundle))throw new DirectoryNotFoundException("Bundle directory does not exist");
                if(!File.Exists(Path.Combine(task.bundle,"ntbox.toml")))throw new FileNotFoundException("Bundle ntbox.toml does not exist");
                if(Get(options,"history")!="off") {
                    string folder=Path.Combine(task.bundle,".ntbox","tasks");SafeTarget(task.bundle,folder);Directory.CreateDirectory(folder);
                    journal=Path.Combine(folder,task.task_id+".json");progress(0,"Задача начата");
                }
                if(operation=="check") {
                    progress(20,"Проверяем комплект");var profile=Profile.Open(Path.Combine(task.bundle,"ntbox.toml"));
                    var errors=Support.HealthErrors(profile);task.result["plans_match"]=profile.PlansMatch();task.result["application"]=profile.Get("application","id");
                    task.result["application_tested"]=false;task.errors.AddRange(errors);
                    if(errors.Count>0) {task.status="failed";task.error_code="check_failed";}
                    task.summary=errors.Count==0?"Файлы и настройки запуска найдены":"Найдены проблемы с комплектом";
                } else if(operation=="diagnostics") {
                    string output=Path.GetFullPath(Required(options,"output"));progress(20,"Собираем доступные журналы");
                    Support.Export(Path.Combine(task.bundle,"ntbox.toml"),Get(options,"description"),output);
                    task.artifacts.Add(output);task.result["output"]=output;task.result["bytes"]=new FileInfo(output).Length;task.summary="Отчёт сохранён";
                } else if(operation=="update") {
                    progress(15,"Проверяем обновление файлов NTBox");
                    task.result=Update(task.bundle,options,progress);task.summary=Get(options,"apply")=="true"?"Файлы NTBox обновлены":"Предпросмотр обновления готов; файлы не заменялись";
                    if(Get(options,"apply")=="true")task.artifacts.Add(Path.Combine(task.bundle,".ntbox/reports/runtime-update.json"));
                } else if(operation=="profile-from-com") {
                    foreach(string name in new[]{"inventory","baseline","working","output"})Required(options,name);
                    progress(10,"Сравниваем COM-ветки с эталоном и готовим новый черновик");
                    task.result=Backend(operation,task.bundle,options);AddArtifacts(task);task.summary="COM-черновик сохранён; рабочий профиль не изменён";
                    var counts=task.result["summary"] as Dictionary<string,object>;
                    if(counts!=null && counts.ContainsKey("review"))task.warnings.Add("Спорные COM-ветки оставлены на разбор; см. profile-com.json.");
                } else if(operation=="com-closure") {
                    foreach(string name in new[]{"inventory","snapshot","output"})Required(options,name);
                    progress(10,"Раскрываем наблюдавшиеся COM-регистрации по сохранённому снимку");
                    task.result=Backend(operation,task.bundle,options);AddArtifacts(task);task.summary="COM-ресурсы и спорные зависимости сохранены; профиль не изменён";
                    if(!Convert.ToBoolean(task.result["registration_closure_resolved"]))task.warnings.Add("Есть неразрешённые COM-регистрации; см. review в report.json. Это не готовый профиль.");
                } else if(operation=="audit-profile-draft") {
                    foreach(string name in new[]{"draft","inventory","baseline","working","output"})Required(options,name);
                    progress(10,"Сопоставляем данные и компилируем планы без копии приложения");
                    task.result=Backend(operation,task.bundle,options);AddArtifacts(task);task.summary="Аудит черновика сохранён; приложение не запускалось";
                } else if(operation=="selection-from-diff" || operation=="profile-from-export") {
                    Required(options,"output");
                    if(operation=="selection-from-diff") {Required(options,"inventory");Required(options,"baseline");Required(options,"working");}
                    else Required(options,"archive");
                    progress(10,"Готовим отбор ресурсов и черновик профиля");task.result=Backend(operation,task.bundle,options);AddArtifacts(task);
                    task.summary=operation=="selection-from-diff"?"Точный отбор сохранён; ресурсы не скопированы":"Черновик из архива сохранён; рабочий профиль не изменён";
                } else if(operation.StartsWith("environment-",StringComparison.Ordinal) || operation.StartsWith("registry-",StringComparison.Ordinal)) {
                    Required(options,"output");
                    if(operation=="environment-sample") {Required(options,"inventory");Required(options,"label");}
                    else if(operation=="environment-project") {Required(options,"inventory");Required(options,"snapshot");}
                    else if(operation=="registry-snapshot") {Required(options,"scopes");Required(options,"label");}
                    else {Required(options,"baseline");Required(options,"working");}
                    progress(10,operation=="environment-sample"?"Читаем ресурсы окружения":"Сравниваем сохранённые снимки");
                    task.result=Backend(operation,task.bundle,options);AddArtifacts(task);
                    object incomplete,errors,complete;
                    if(task.result.TryGetValue("complete",out complete) && !Convert.ToBoolean(complete)) {
                        task.status="failed";task.error_code="incomplete_snapshot";task.errors.Add("Реестровый снимок неполон. Отчёт сохранён с ошибками.");
                    }
                    if(task.result.TryGetValue("trace_incomplete",out incomplete) && Convert.ToBoolean(incomplete)) {
                        task.status="failed";task.error_code="incomplete_capture";task.errors.Add("Исходный трейс неполон. Отчёт сохранён; решения требуют проверки.");
                    }
                    if(task.result.TryGetValue("sample_errors",out errors) && Convert.ToInt32(errors)>0) {
                        task.status="failed";task.error_code="sample_read_errors";task.errors.Add("Некоторые ресурсы прочитать не удалось. Снимок сохранён с ошибками, они не считаются отсутствием.");
                    }
                    task.summary=task.status=="failed"?"Снимок или сравнение требует проверки":operation=="registry-snapshot"?"Снимок выбранных веток сохранён":operation=="environment-sample" || operation=="environment-project"?"Выборочный снимок сохранён":"Сравнение окружений сохранено; профиль не изменён";
                } else if(operation.StartsWith("capture-",StringComparison.Ordinal)) {
                    Required(options,"output");
                    if(operation=="capture-inventory")Required(options,"logs");
                    else if(operation=="capture-rebase") {Required(options,"inventory");Required(options,"source-root");}
                    else {Required(options,"inventory");Required(options,"selection");}
                    progress(10,"Обрабатываем Capture-ресурсы");task.result=Backend(operation,task.bundle,options);
                    AddArtifacts(task);
                    object incomplete,exportStatus;
                    if(task.result.TryGetValue("trace_incomplete",out incomplete) && Convert.ToBoolean(incomplete)) {
                        task.status="failed";task.error_code="incomplete_capture";task.errors.Add("Capture-журнал неполон. Отчёт сохранён; экспорт заблокирован.");
                    }
                    if(task.result.TryGetValue("export_status",out exportStatus) && Convert.ToString(exportStatus)!="complete") {
                        task.status="failed";task.error_code="partial_export";task.errors.Add("Экспорт частичный. Ошибки ресурсов указаны в manifest.json.");
                    }
                    task.summary=task.status=="failed"?"Результат Capture требует проверки":operation=="capture-rebase"?"Архивный inventory проверен; пути источников восстановлены":operation=="capture-inventory"?"Список обращений сохранён":operation=="capture-plan"?"План отбора сохранён; ресурсы не скопированы":"Архив выбранных ресурсов сохранён";
                } else {
                    progress(10,"Передаём подготовку сборщику");task.result=Backend(operation,task.bundle,options);
                    string output=Path.GetFullPath(Required(options,"output"));task.artifacts.Add(output);task.summary="Подготовка завершена";
                }
                if(task.status=="running")task.status="completed";task.progress=100;
            } catch(Exception error) {task.status="failed";task.error_code=error.Message.StartsWith("backend_unavailable",StringComparison.Ordinal)?"backend_unavailable":error is ArgumentException?"invalid_arguments":error is FileNotFoundException || error is DirectoryNotFoundException?"input_missing":error is IOException?"io_error":"operation_failed";task.summary="Не выполнено: "+error.Message;task.errors.Add(error.Message);task.result["error_type"]=error.GetType().Name;}
            task.finished_utc=DateTime.UtcNow.ToString("o");
            if(journal!=null)try {AtomicJson(journal,task);TrimHistory(task.bundle);}catch(Exception error) {task.warnings.Add("Не удалось сохранить историю: "+error.Message);}
            return task;
        }
        static ushort Machine(string path) {
            using(var stream=File.OpenRead(path))using(var reader=new BinaryReader(stream)) {
                if(stream.Length<64 || reader.ReadUInt16()!=0x5a4d)throw new IOException("Expected PE: "+path);
                stream.Position=60;uint offset=reader.ReadUInt32();if(offset>stream.Length-6)throw new IOException("Invalid PE header");
                stream.Position=offset;if(reader.ReadUInt32()!=0x4550)throw new IOException("Invalid PE signature");return reader.ReadUInt16();
            }
        }
        static void AddArtifacts(OperationResult task) {
            object artifacts;if(task.result.TryGetValue("artifacts",out artifacts))
                foreach(object path in (System.Collections.IEnumerable)artifacts)task.artifacts.Add(Convert.ToString(path));
        }
        static string HashFile(string path) {using(var stream=File.OpenRead(path))using(var hash=System.Security.Cryptography.SHA256.Create())return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-","").ToLowerInvariant();}
        static Dictionary<string,object> Update(string root,Dictionary<string,string> options,Action<int,string> progress) {
            var profile=Profile.Open(Path.Combine(root,"ntbox.toml"));if(!profile.PlansMatch())throw new IOException("Configuration and launch plan must match; repackage profile changes");
            byte[] header;using(var stream=File.OpenRead(Path.Combine(root,".ntbox","launch.bin"))) {header=new byte[8];if(stream.Read(header,0,8)!=8)throw new IOException("Invalid launch plan");}
            uint version=BitConverter.ToUInt32(header,4);if(version!=2 && version!=3)throw new IOException("Unsupported launch plan version");
            bool proxy=profile.Get("application","bootstrap","launcher")!="launcher";
            ushort machine=Machine(proxy?profile.Local(profile.Get("application","bootstrap_dll")):Path.Combine(root,"Start.exe"));string arch=machine==0x14c?"x86":machine==0x8664?"x64":null;
            if(arch==null || (Get(options,"arch")!="" && Get(options,"arch")!=arch))throw new IOException("Bundle architecture mismatch");
            string source=Path.GetFullPath(Required(options,"source"));
            bool components=Directory.Exists(Path.Combine(source,"artifacts","runtime"));
            string runtimeSource=components?Path.Combine(source,"artifacts","runtime"):source;
            string native=Path.Combine(runtimeSource,components?"native-zig":"runtime",arch);
            var files=new List<Tuple<string,string>> {Tuple.Create(Path.Combine(native,"ntbox_runtime.dll"),".ntbox/runtime/ntbox_runtime.dll")};
            if(proxy) {
                string relative=profile.Get("application","bootstrap_dll");
                files.Add(Tuple.Create(Path.Combine(runtimeSource,"proxy-"+arch,profile.Get("application","bootstrap")=="named-export"?"named-export":"",Path.GetFileName(relative)),relative));
            } else files.Insert(0,Tuple.Create(Path.Combine(native,"Start.exe"),"Start.exe"));
            if(version!=2)files.Add(Tuple.Create(Path.Combine(native,"ntbox_broker.exe"),".ntbox/runtime/ntbox_broker.exe"));
            foreach(var file in files)if(Machine(file.Item1)!=machine)throw new IOException("Build architecture mismatch");
            if(File.Exists(Path.Combine(root,".ntbox/runtime/ntbox_managed.dll")))files.Add(Tuple.Create(Path.Combine(runtimeSource,"managed/ntbox_managed.dll"),".ntbox/runtime/ntbox_managed.dll"));
            var records=new List<object>();var changed=new List<Tuple<string,string>>();var beforeHashes=new Dictionary<string,string>();var afterHashes=new Dictionary<string,string>();
            foreach(var file in files) {
                string target=Path.Combine(root,file.Item2);SafeTarget(root,target);string before=File.Exists(target)?HashFile(target):null,after=HashFile(file.Item1);
                records.Add(new Dictionary<string,object>{{"path",file.Item2},{"before",before},{"after",after}});if(before!=after)changed.Add(file);
                beforeHashes[file.Item2]=before;afterHashes[file.Item2]=after;
            }
            bool apply=Get(options,"apply")=="true";
            var result=new Dictionary<string,object> {{"format","ntbox-runtime-update"},{"version",1},{"architecture",arch},{"applied",apply},{"profile_repackaged",false},{"files",records},{"changed_files",changed.Count}};
            result["source"]=source;
            if(!apply)return result;
            string lockPath=Path.Combine(root,".ntbox/update.lock");SafeTarget(root,lockPath);
            using(var guard=new FileStream(lockPath,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None,4096,FileOptions.DeleteOnClose)) {
                foreach(var file in files) {string target=Path.Combine(root,file.Item2);if((File.Exists(target)?HashFile(target):null)!=beforeHashes[file.Item2])throw new IOException("Bundle changed; retry update");}
                string temp=Path.Combine(root,".ntbox-update-"+Guid.NewGuid().ToString("N"));SafeTarget(root,temp);Directory.CreateDirectory(temp);
                var staged=new List<Tuple<string,string,string>>();var done=new List<Tuple<string,string,string>>();bool cleanup=true;
                try {
                    int i=0;
                    foreach(var file in changed) {
                        string target=Path.Combine(root,file.Item2),next=Path.Combine(temp,i+".new"),old=Path.Combine(temp,i+".old");i++;
                        File.Copy(file.Item1,next);if(HashFile(next)!=afterHashes[file.Item2] || HashFile(file.Item1)!=afterHashes[file.Item2])throw new IOException("Build changed during staging");
                        if(File.Exists(target))File.Copy(target,old);staged.Add(Tuple.Create(target,next,old));
                    }
                    string report=Path.Combine(root,".ntbox/reports/runtime-update.json");SafeTarget(root,report);Directory.CreateDirectory(Path.GetDirectoryName(report));
                    string reportNew=Path.Combine(temp,"report.new"),reportOld=Path.Combine(temp,"report.old");
                    File.WriteAllText(reportNew,Profile.Json().Serialize(result),new UTF8Encoding(false));if(File.Exists(report))File.Copy(report,reportOld);staged.Add(Tuple.Create(report,reportNew,reportOld));
                    if(HashFile(profile.PathName)!=profile.OriginalHash || !Profile.Open(profile.PathName).PlansMatch())throw new IOException("Configuration changed during update");
                    progress(60,"Заменяем файлы NTBox");
                    try {foreach(var file in staged) {Replace(file.Item2,file.Item1);done.Add(file);}}
                    catch {
                        try {foreach(var file in done.AsEnumerable().Reverse()) {if(File.Exists(file.Item3))Replace(file.Item3,file.Item1);else File.Delete(file.Item1);}}
                        catch(Exception rollback) {cleanup=false;throw new IOException("Rollback incomplete; recovery files: "+temp,rollback);}
                        throw;
                    }
                } finally {if(cleanup) {SafeTarget(root,temp);Directory.Delete(temp,true);}}
            }
            return result;
        }
        public static string BundledBackend() {
            string root=AppDomain.CurrentDomain.BaseDirectory,path=Path.Combine(root,"backend/tools/operations_backend.py");
            return File.Exists(Path.Combine(root,"release.json")) && File.Exists(path)?path:null;
        }
        public static string BundledPython() {
            string path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"python/python.exe");
            return BundledBackend()!=null && File.Exists(path)?path:null;
        }
        static Dictionary<string,object> Backend(string operation,string bundle,Dictionary<string,string> options) {
            string backend=Get(options,"backend");if(string.IsNullOrWhiteSpace(backend))backend=BundledBackend();
            if(string.IsNullOrWhiteSpace(backend) || !File.Exists(backend))throw new InvalidOperationException("backend_unavailable: select a complete Studio release or an explicit development backend");
            bool bundled=BundledBackend()!=null && string.Equals(Path.GetFullPath(backend),Path.GetFullPath(BundledBackend()),StringComparison.OrdinalIgnoreCase);
            string python=Get(options,"python",bundled?BundledPython()??"":"python");
            if(python=="")throw new InvalidOperationException("backend_unavailable: bundled Python is missing; repair the Studio release");
            var args=new List<string> {"-B",backend,operation,"--bundle",bundle,"--output",Required(options,"output")};
            foreach(string name in new[]{"draft","arch","logs","inventory","selection","label","baseline","working","scopes","archive","registry-working","snapshot","source-root","trace","pids","project-file"})if(Get(options,name)!="") {args.Add("--"+name);args.Add(Get(options,name));}
            if((operation=="profile-from-com" || operation=="com-closure" || operation=="prepare-profile" || operation=="package" || operation=="profile-from-export" || operation=="audit-profile-draft") && Get(options,"arch")=="") {
                var profile=Profile.Open(Path.Combine(bundle,"ntbox.toml"));ushort machine=Machine(profile.Local(profile.Get("application","executable")));
                if(machine!=0x14c && machine!=0x8664)throw new IOException("Unsupported application architecture");
                args.Add("--arch");args.Add(machine==0x14c?"x86":"x64");
            }
            if(Get(options,"allow-unresolved-paths")=="true")args.Add("--allow-unresolved-paths");
            var start=new ProcessStartInfo(python,string.Join(" ",args.Select(Quote))) {UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            start.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
            start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
            using(var process=Process.Start(start)) {
                var stdout=process.StandardOutput.ReadToEndAsync();var stderr=process.StandardError.ReadToEndAsync();process.WaitForExit();
                if(process.ExitCode!=0)throw new IOException("Operation backend failed: "+stderr.Result.Substring(0,Math.Min(8000,stderr.Result.Length)));
                return Profile.Json().Deserialize<Dictionary<string,object>>(stdout.Result);
            }
        }
    }
}
