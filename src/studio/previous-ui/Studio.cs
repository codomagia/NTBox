using System;
using System.Collections;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.Versioning;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

[assembly: AssemblyTitle("NTBox Studio")]
[assembly: AssemblyVersion("1.0.5.0")]
[assembly: TargetFramework(".NETFramework,Version=v4.7.2", FrameworkDisplayName=".NET Framework 4.7.2")]

namespace NTBox.Studio {
    public sealed class RedirectRow { public string Source {get;set;} public string Target {get;set;} }
    public sealed class TaskRow {
        public OperationResult Record;
        public string Display {get {string name=Record.operation=="check"?"Проверка":Record.operation=="diagnostics"?"Отчёт":Record.operation=="update"?"Обновление":Record.operation=="prepare-profile"?"Профиль":Record.operation=="prepare"?"Подготовка":Record.operation=="package"?"Упаковка":Record.operation;return (Record.status=="running"?"Выполняется":Record.status=="completed"?"Готово":"Ошибка")+" · "+name+" · "+Record.summary;}}
    }
    public sealed class Studio {
        public Window Window;
        Profile profile;
        bool loading,busy,dirty,developer,supportDirty;
        string backend,preparationProgram,updateSource;
        readonly System.Windows.Threading.DispatcherTimer taskTimer=new System.Windows.Threading.DispatcherTimer();
        readonly ObservableCollection<RedirectRow> redirects=new ObservableCollection<RedirectRow>();
        readonly string[] pages={"OverviewPage","ApplicationPage","FoldersPage","RegistryPage","DiagnosticsPage","BuildPage","HomePage","PreparePage","HelpPage","SimpleSettingsPage","TasksPage"};
        readonly string[] textFields={"AppId","Executable","WorkingDirectory","Arguments","Payload","State","Logs","Snapshot","PathRules","OwnedKeys","TraceLimit"};
        public T Find<T>(string name) where T:class {return Window.FindName(name) as T;}
        TextBox Box(string name) {return Find<TextBox>(name);}
        void Text(string name,string value) {Find<TextBlock>(name).Text=value;}
        string Choice(string name) {var item=Find<ComboBox>(name).SelectedItem as ComboBoxItem;return item==null?"":Convert.ToString(item.Content);}
        void Choice(string name,string value) {var control=Find<ComboBox>(name);control.SelectedItem=control.Items.Cast<ComboBoxItem>().FirstOrDefault(i=>Convert.ToString(i.Content)==value);}
        bool Flag(string name) {return Find<CheckBox>(name).IsChecked==true;}
        void Act(string name,Action action) {Find<Button>(name).Click+=(s,e)=>Guard(action);}
        void Guard(Action action) {try {action();}catch(Exception error) {Text("Status","Не выполнено: "+error.Message);MessageBox.Show(Window,error.Message,"NTBox Studio",MessageBoxButton.OK,MessageBoxImage.Warning);}}
        void Mark() {if(loading || profile==null)return;dirty=true;Text("Status","Есть изменения. Действующая версия ещё не изменена.");}
        public Studio() {
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Main.xaml"))Window=(Window)XamlReader.Load(stream);
            Find<ListBox>("Navigation").SelectionChanged+=(s,e)=>{if(!developer)SelectPage(6+Find<ListBox>("Navigation").SelectedIndex);};
            Find<ListBox>("DeveloperNavigation").SelectionChanged+=(s,e)=>{if(developer)SelectPage(Find<ListBox>("DeveloperNavigation").SelectedIndex);};
            Act("DeveloperToggle",()=>SetDeveloperMode(!developer));
            Act("HomeHelp",()=>SimplePage(2));Act("HomePrepare",()=>SimplePage(1));
            Act("HomeTasks",()=>{SimplePage(4);RefreshTasks();});Act("RefreshTasks",RefreshTasks);
            Find<ListBox>("TaskList").SelectionChanged+=(s,e)=>ShowTask();
            Act("OpenTaskArtifact",()=>{var row=Find<ListBox>("TaskList").SelectedItem as TaskRow;if(row!=null && row.Record.artifacts.Count>0)OpenExisting(row.Record.artifacts[0]);});
            Find<Button>("PreviewRuntimeUpdate").Click+=async(s,e)=>await UpdateRuntime(false);
            Find<Button>("ApplyRuntimeUpdate").Click+=async(s,e)=>await UpdateRuntime(true);
            taskTimer.Interval=TimeSpan.FromSeconds(2);taskTimer.Tick+=(s,e)=>{if(profile!=null)try {RefreshTasks();}catch(IOException error) {Text("TaskDetail",error.Message);}};taskTimer.Start();
            Window.Closed+=(s,e)=>taskTimer.Stop();
            Act("SimpleLaunch",LaunchCurrent);Act("HelpLaunch",LaunchCurrent);
            Act("SimpleShowFolder",()=>{Require();Shell(profile.Root);});
            Act("OpenState",()=>{Require();OpenExisting(profile.Local(profile.Get("storage","state")));});
            Act("OpenProjects",()=>{Require();OpenExisting(Path.Combine(profile.Root,"Projects"));});
            Act("CheckHealth",CheckHealth);
            Box("ProblemDescription").TextChanged+=(s,e)=>{if(!loading)supportDirty=Box("ProblemDescription").Text.Length>0;};
            Find<Button>("ExportSupport").Click+=async(s,e)=>await ExportSupport();
            Act("OpenPortable",()=>{
                if(!CanLeave())return;
                var dialog=new OpenFileDialog {Title="Выберите настройки готовой портативки",Filter="Настройки NTBox|ntbox.toml|Прежний файл запуска|Start.exe",CheckFileExists=true};
                if(dialog.ShowDialog(Window)!=true)return;
                string config=Path.Combine(Path.GetDirectoryName(dialog.FileName),"ntbox.toml");
                if(!File.Exists(config))throw new IOException("В этой папке нет настроек NTBox. Для новой программы откройте «Подготовить».");
                Open(config);SimplePage(0);
            });
            Act("ChooseProgram",()=>{
                var dialog=new OpenFileDialog {Title="Выберите программу для подготовки",Filter="Программа|*.exe",CheckFileExists=true};
                if(dialog.ShowDialog(Window)!=true)return;
                preparationProgram=Path.GetFullPath(dialog.FileName);Box("PreparationProgram").Text=preparationProgram;
                Text("PreparationSelection","Выбрано: "+Path.GetFileName(preparationProgram)+". Файлы программы не изменены.");Find<Button>("SavePreparation").IsEnabled=true;
            });
            Act("SavePreparation",()=>{
                if(preparationProgram==null)throw new IOException("Сначала выберите программу.");
                var dialog=new SaveFileDialog {Title="Сохранить задание подготовки",Filter="Задание NTBox|*.json",FileName="NTBox-подготовка-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".json",OverwritePrompt=false};
                if(dialog.ShowDialog(Window)!=true)return;
                Support.SavePreparation(preparationProgram,dialog.FileName);
                Text("PreparationResult","Задание сохранено: "+dialog.FileName+". Ресурсы ещё не собраны, портативка не создана.");Text("Status","Задание подготовки сохранено.");
            });
            Find<DataGrid>("Redirects").ItemsSource=redirects;
            Find<DataGrid>("Redirects").CellEditEnding+=(s,e)=>Mark();redirects.CollectionChanged+=(s,e)=>Mark();
            foreach(string name in textFields.Concat(new[]{"BootstrapDll","BootstrapModule","BootstrapExport"}))Box(name).TextChanged+=(s,e)=>Mark();
            foreach(string name in new[]{"Arguments","OwnedKeys","Changes","ReportText","BuildOutput","SourceText","ProblemDescription"})Box(name).VerticalContentAlignment=VerticalAlignment.Top;
            foreach(string name in new[]{"Mode","Children","FileTrace","RegistryTrace","Bootstrap"})Find<ComboBox>(name).SelectionChanged+=(s,e)=>Mark();
            foreach(string name in new[]{"NativeCom","ManagedCom","Metadata","RestrictedHost","PreferSystem32"}) {Find<CheckBox>(name).Checked+=(s,e)=>Mark();Find<CheckBox>(name).Unchecked+=(s,e)=>Mark();}
            Act("ChooseBackend",()=>{
                var dialog=new OpenFileDialog {Title="Выберите operations_backend.py из разработки NTBox",Filter="Backend NTBox|operations_backend.py",CheckFileExists=true};
                if(dialog.ShowDialog(Window)!=true)return;
                backend=Path.GetFullPath(dialog.FileName);Text("BackendState","Выбран сборщик разработки: "+backend+". Для подготовки нужен Python.");
                foreach(string name in new[]{"BuildCopy","PrepareProfileTask","PackageTask"})Find<Button>(name).IsEnabled=true;
            });
            Act("OpenProfile",()=>{if(!CanLeave())return;var dialog=new OpenFileDialog {Filter="Профиль NTBox|ntbox.toml|TOML|*.toml",CheckFileExists=true};if(dialog.ShowDialog(Window)==true)Open(dialog.FileName);});
            Act("BrowseExecutable",()=>{
                Require();var dialog=new OpenFileDialog {Filter="Программа|*.exe",InitialDirectory=profile.Root};
                if(dialog.ShowDialog(Window)==true) {string path=Path.GetFullPath(dialog.FileName);if(!path.StartsWith(profile.Root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new IOException("Выберите EXE внутри папки portable.");Box("Executable").Text=path.Substring(profile.Root.Length+1).Replace('\\','/');Box("WorkingDirectory").Text=(String.IsNullOrEmpty(Path.GetDirectoryName(Box("Executable").Text))?".":Path.GetDirectoryName(Box("Executable").Text)).Replace('\\','/');}
            });
            Act("AddRedirect",()=>{Require();redirects.Add(new RedirectRow {Source=@"%LOCALAPPDATA%\Application",Target="state/appdata/Application"});});
            Act("RemoveRedirect",()=>{var row=Find<DataGrid>("Redirects").SelectedItem as RedirectRow;if(row!=null)redirects.Remove(row);});
            Act("ShowFolder",()=>{Require();Shell(profile.Root);});
            Act("ShowLogs",()=>{Require();OpenExisting(profile.Local(profile.Get("storage","logs")));});
            Act("OpenPathPolicy",()=>{Require();OpenExisting(profile.Local(profile.Get("registry","path_rules")));});
            Act("RefreshReports",LoadReports);
            Find<ComboBox>("ReportList").SelectionChanged+=(s,e)=>Guard(ShowReport);
            Act("PreviewChanges",Preview);
            Act("SaveDraft",()=>{Pull();string path=profile.SaveDraft();Text("Status","Черновик сохранён: "+path);Box("BuildOutput").Text="Черновик: "+path+"\nРабочий профиль и бинарные планы не изменены.";dirty=false;});
            Find<Button>("BuildCopy").Click+=async(s,e)=>await Build();
            Find<Button>("PrepareProfileTask").Click+=async(s,e)=>await BackendTask("prepare-profile");
            Find<Button>("PackageTask").Click+=async(s,e)=>await BackendTask("package");
            Find<Button>("AnalyzeCapture").Click+=async(s,e)=>await CaptureTask("capture-inventory");
            Find<Button>("PlanCapture").Click+=async(s,e)=>await CaptureTask("capture-plan");
            Find<Button>("ExportCapture").Click+=async(s,e)=>await CaptureTask("capture-export");
            Find<Button>("SampleEnvironment").Click+=async(s,e)=>await EnvironmentTask("environment-sample");
            Find<Button>("CompareEnvironment").Click+=async(s,e)=>await EnvironmentTask("environment-compare");
            Find<Button>("SnapshotRegistry").Click+=async(s,e)=>await EnvironmentTask("registry-snapshot");
            Find<Button>("CompareRegistry").Click+=async(s,e)=>await EnvironmentTask("registry-compare");
            Find<Button>("SelectFromDiff").Click+=async(s,e)=>await PipelineTask("selection-from-diff");
            Find<Button>("ProfileFromExport").Click+=async(s,e)=>await PipelineTask("profile-from-export");
            Find<Button>("PrepareResourceDraft").Click+=async(s,e)=>await PipelineTask("prepare");
            Find<Button>("AuditResourceDraft").Click+=async(s,e)=>await PipelineTask("audit-profile-draft");
            Find<Button>("ProfileFromCom").Click+=async(s,e)=>await EnvironmentTask("profile-from-com");
            Find<Button>("ExpandCom").Click+=async(s,e)=>await EnvironmentTask("com-closure");
            Find<Button>("ProjectEnvironment").Click+=async(s,e)=>await EnvironmentTask("environment-project");
            Find<Button>("RebaseCapture").Click+=async(s,e)=>await CaptureTask("capture-rebase");
            Act("Launch",LaunchCurrent);
            Window.Closing+=(s,e)=>{if(busy || !CanLeave())e.Cancel=true;};
            backend=FindBackend(AppDomain.CurrentDomain.BaseDirectory);
            Text("BackendState",backend==null?"Средства подготовки не найдены. Откройте полный комплект Studio или выберите backend разработки.":Operations.BundledBackend()!=null?"Средства подготовки и Python включены в комплект Studio. Папка разработки для работы не требуется.":"Найден backend разработки NTBox. Подготовка использует Python и собранные компоненты.");
            Find<Button>("BuildCopy").IsEnabled=backend!=null;
            Find<Button>("PrepareProfileTask").IsEnabled=backend!=null;Find<Button>("PackageTask").IsEnabled=backend!=null;
            Find<Button>("CheckHealth").IsEnabled=false;SetDeveloperMode(false);
        }
        public void SelectPage(int index) {for(int i=0;i<pages.Length;i++)Find<StackPanel>(pages[i]).Visibility=i==index?Visibility.Visible:Visibility.Collapsed;}
        void SetDeveloperMode(bool enabled) {
            developer=enabled;Find<ListBox>("Navigation").Visibility=enabled?Visibility.Collapsed:Visibility.Visible;
            Find<ListBox>("DeveloperNavigation").Visibility=enabled?Visibility.Visible:Visibility.Collapsed;
            Find<Button>("DeveloperToggle").Content=enabled?"К простому виду":"Для разработчика";
            Text("ModeLabel",enabled?"Настройки разработчика":"Обычный режим");
            Text("RootLabel",enabled && profile!=null?profile.Root:"Запуск, ваши данные и помощь");
            if(enabled) {Find<ListBox>("DeveloperNavigation").SelectedIndex=0;SelectPage(0);}
            else {Find<ListBox>("Navigation").SelectedIndex=0;SelectPage(6);}
        }
        void SimplePage(int index) {if(developer)SetDeveloperMode(false);Find<ListBox>("Navigation").SelectedIndex=index;SelectPage(6+index);}
        void LaunchCurrent() {
            Require();var live=Profile.Open(profile.PathName);
            if(!live.PlansMatch())throw new IOException("Настройки запуска изменились или не подготовлены. Этот комплект нужно подготовить заново.");
            if(live.Get("application","bootstrap")=="named-export") {
                if(live.Validate().Count!=0)throw new IOException("Проверьте настройки подключения программы.");
                Process.Start(new ProcessStartInfo(live.Local(live.Get("application","executable"))) {WorkingDirectory=live.Local(live.Get("application","working_directory")),UseShellExecute=true});
                Text("Status","Программа запущена.");return;
            }
            string start=Path.Combine(live.Root,"Start.exe");if(!File.Exists(start))throw new FileNotFoundException("В папке портативки отсутствует файл запуска Start.exe.");
            Process.Start(new ProcessStartInfo(start,live.Get("application","mode")=="capture"?"--capture":"") {WorkingDirectory=live.Root,UseShellExecute=true});
            Text("Status",dirty?"Программа запущена с сохранёнными настройками. Изменения в окне не применялись.":"Программа запущена.");
        }
        void CheckHealth() {
            Require();var record=Operations.Run("check",profile.Root,new Dictionary<string,string>());var errors=record.errors;RefreshTasks();
            Text("HealthSummary",errors.Count==0?"Нужные файлы и настройки запуска найдены. Если ошибка возникает внутри программы, повторите её и сохраните отчёт ниже.":"Найдено при проверке:\n• "+string.Join("\n• ",errors.Take(8)));
            Text("Status",errors.Count==0?"Проверка файлов завершена. Работу самой программы проверьте отдельно.":"Найдены проблемы с комплектом. Подробности выше.");
        }
        void RefreshTasks() {
            if(profile==null)return;var control=Find<ListBox>("TaskList");var previous=control.SelectedItem as TaskRow;
            string id=previous==null?null:previous.Record.task_id;
            var rows=Operations.Tasks(profile.Root).Select(t=>new TaskRow {Record=t}).ToList();control.ItemsSource=rows;
            control.SelectedItem=(busy?rows.FirstOrDefault(r=>r.Record.status=="running" && r.Record.owner_pid==Process.GetCurrentProcess().Id):null)??rows.FirstOrDefault(r=>r.Record.task_id==id)??rows.FirstOrDefault();ShowTask();
        }
        void ShowTask() {
            var row=Find<ListBox>("TaskList").SelectedItem as TaskRow;Find<Button>("OpenTaskArtifact").IsEnabled=row!=null && row.Record.artifacts.Count>0;
            if(row==null) {Text("TaskDetail","Задач пока нет. Они появятся после проверки или другой операции NTBox.");Find<ProgressBar>("TaskProgress").Value=0;return;}
            var task=row.Record;Find<ProgressBar>("TaskProgress").Value=task.progress;
            var changes=new List<string>();object files;
            if(task.operation=="update" && task.result.TryGetValue("files",out files) && files is IEnumerable)foreach(object entry in (IEnumerable)files) {
                var file=entry as Dictionary<string,object>;if(file==null || !file.ContainsKey("path") || !file.ContainsKey("before") || !file.ContainsKey("after"))continue;
                if(Convert.ToString(file["before"])!=Convert.ToString(file["after"]))changes.Add(Convert.ToString(file["path"]));
            }
            string changed=task.operation=="update" && task.status=="completed"?changes.Count==0?"\nЗамен не требуется.":"\nФайлы с изменениями:\n"+string.Join("\n",changes.Take(10)):"";
            Text("TaskDetail",task.summary+changed+(task.errors.Count>0?"\n"+string.Join("\n",task.errors.Take(5)):"")+(task.artifacts.Count>0?"\nРезультат: "+task.artifacts[0]:""));
        }
        async Task UpdateRuntime(bool apply) {
            if(busy)return;
            try {
                Require();
                if(!apply) {
                    var dialog=new OpenFileDialog {Title="Выберите NTBox Studio CLI.exe из комплекта обновления",Filter="Инструменты NTBox|NTBox Studio CLI.exe",CheckFileExists=true};
                    if(dialog.ShowDialog(Window)!=true)return;updateSource=Path.GetDirectoryName(dialog.FileName);
                }
                if(updateSource==null)throw new IOException("Сначала выберите обновление.");
                busy=true;Window.IsEnabled=false;
                var options=new Dictionary<string,string>{{"source",updateSource}};if(apply)options["apply"]="true";
                string root=profile.Root;var result=await Task.Run(()=>Operations.Run("update",root,options));
                string detail=string.Join("\n",result.errors);
                if(result.status=="completed") {
                    var files=(List<object>)result.result["files"];
                    detail=result.summary+"\n"+string.Join("\n",files.Cast<Dictionary<string,object>>().Select(f=>Convert.ToString(f["path"])+(Convert.ToString(f["before"])==Convert.ToString(f["after"])?" — без изменений":" — замена")));
                }
                Text("RuntimeUpdatePreview",detail);
                Find<Button>("ApplyRuntimeUpdate").IsEnabled=!apply && result.status=="completed";Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Обновление NTBox",MessageBoxButton.OK,MessageBoxImage.Warning);}
            finally {busy=false;Window.IsEnabled=true;}
        }
        async Task ExportSupport() {
            if(busy)return;
            try {
                Require();var dialog=new SaveFileDialog {Title="Сохранить отчёт о проблеме",Filter="Отчёт ZIP|*.zip",FileName="NTBox-отчёт-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".zip",OverwritePrompt=false};
                if(dialog.ShowDialog(Window)!=true)return;
                string config=profile.PathName,description=Box("ProblemDescription").Text,destination=dialog.FileName;
                busy=true;Window.IsEnabled=false;Text("Status","Сохраняем отчёт…");
                var result=await Task.Run(()=>Operations.Run("diagnostics",Path.GetDirectoryName(config),new Dictionary<string,string>{{"description",description},{"output",destination}}));
                if(result.status!="completed")throw new IOException(string.Join("\n",result.errors));supportDirty=false;Text("Status","Отчёт сохранён: "+destination);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Отчёт о проблеме",MessageBoxButton.OK,MessageBoxImage.Warning);Text("Status","Не удалось сохранить отчёт: "+error.Message);}
            finally {busy=false;Window.IsEnabled=true;}
        }
        bool CanLeave() {return !(dirty || supportDirty) || MessageBox.Show(Window,"Есть несохранённые изменения или описание проблемы. Продолжить без их сохранения?","NTBox Studio",MessageBoxButton.YesNo,MessageBoxImage.Question)==MessageBoxResult.Yes;}
        void Require() {if(profile==null)throw new InvalidOperationException("Сначала откройте профиль.");}
        static string FindBackend(string folder) {
            string bundled=Operations.BundledBackend();if(bundled!=null)return bundled;
            var directory=new DirectoryInfo(folder);
            for(int i=0;i<5 && directory!=null;i++,directory=directory.Parent) {
                string path=Path.Combine(directory.FullName,"src","management","tools","operations_backend.py");if(File.Exists(path))return path;
            }
            return null;
        }
        static void Shell(string path) {Process.Start(new ProcessStartInfo(path) {UseShellExecute=true});}
        static void OpenExisting(string path) {if(!File.Exists(path) && !Directory.Exists(path))throw new FileNotFoundException("Путь ещё не создан: "+path);Shell(path);}
        static string FriendlyName(Profile value) {
            try {
                var info=FileVersionInfo.GetVersionInfo(value.Local(value.Get("application","executable")));
                string name=string.IsNullOrWhiteSpace(info.ProductName)?info.FileDescription:info.ProductName;
                if(!string.IsNullOrWhiteSpace(name))return name.Trim();
            } catch(IOException) {} catch(ArgumentException) {}
            return value.Get("application","id");
        }
        public void Open(string path) {
            var next=Profile.Open(path);
            if(!next.Data.ContainsKey("application") || !next.Data.ContainsKey("registry") || !next.Data.ContainsKey("storage"))throw new FormatException("Это не профиль NTBox.");
            loading=true;
            try {
                profile=next;
                Box("AppId").Text=profile.Get("application","id");Box("Executable").Text=profile.Get("application","executable");Box("WorkingDirectory").Text=profile.Get("application","working_directory");
                object args;Box("Arguments").Text=profile.Section("application").TryGetValue("arguments",out args)?Profile.Json().Serialize(args):"[]";
                Find<CheckBox>("RestrictedHost").IsChecked=profile.Data.ContainsKey("processes") && profile.Get("processes","restricted_token","box")=="host";
                Find<CheckBox>("PreferSystem32").IsChecked=profile.Data.ContainsKey("processes") && profile.Flag("processes","prefer_system32");
                Choice("Bootstrap",profile.Get("application","bootstrap","launcher"));
                Box("BootstrapDll").Text=profile.Get("application","bootstrap_dll");Box("BootstrapModule").Text=profile.Get("application","bootstrap_module");Box("BootstrapExport").Text=profile.Get("application","bootstrap_export");
                Choice("Mode",profile.Get("application","mode"));Choice("Children",profile.Get("application","children"));
                foreach(string field in new[]{"payload","state","logs"})Box(char.ToUpperInvariant(field[0])+field.Substring(1)).Text=profile.Get("storage",field);
                Box("Snapshot").Text=profile.Get("registry","snapshot");Box("PathRules").Text=profile.Get("registry","path_rules");
                object owned;Box("OwnedKeys").Text=profile.Section("registry").TryGetValue("owned_keys",out owned)?string.Join("\r\n",((IList)owned).Cast<object>().Select(Convert.ToString)):"";
                Find<CheckBox>("Metadata").IsChecked=profile.Flag("registry","com_metadata");Find<CheckBox>("NativeCom").IsChecked=profile.Flag("com","registry_discovery");Find<CheckBox>("ManagedCom").IsChecked=profile.Flag("com","managed_registry_discovery");
                Choice("FileTrace",profile.Get("diagnostics","file_trace","off"));Choice("RegistryTrace",profile.Get("diagnostics","registry_trace","off"));
                Box("TraceLimit").Text=(long.Parse(profile.Get("diagnostics","file_trace_max_bytes","16777216"),CultureInfo.InvariantCulture)/1048576.0).ToString("0.######",CultureInfo.InvariantCulture);
                redirects.Clear();object items;if(profile.Data.TryGetValue("redirects",out items))foreach(Dictionary<string,object> rule in (IList)items)redirects.Add(new RedirectRow {Source=Convert.ToString(rule["source"]),Target=Convert.ToString(rule["target"])});
                string name=FriendlyName(profile);Text("ProfileTitle",name);Text("RootLabel",developer?profile.Root:"Запуск, ваши данные и помощь");Window.Title="NTBox Studio — "+name;
                Text("RedirectCount",redirects.Count.ToString());Text("OwnedCount",((IList)profile.Section("registry")["owned_keys"]).Count.ToString("N0",CultureInfo.GetCultureInfo("ru-RU")));
                string com=Path.Combine(profile.Root,".ntbox","com.bin");Text("ComCount",File.Exists(com)&&new FileInfo(com).Length>=8?BitConverter.ToUInt32(File.ReadAllBytes(com),4).ToString():"—");
                bool ready=profile.PlansMatch();Text("ReadyTitle",ready?"Профиль связан с планами запуска":"Профиль требует подготовки");
                Text("ReadyDetail",ready?"Настройки на диске совпадают с планом запуска. Проверка работоспособности приложения выполняется отдельно.":"Нет плана запуска или его настройки отличаются от ntbox.toml. Сначала подготовьте новый комплект.");
                Find<Button>("Launch").IsEnabled=ready;
                bool launchReady=ready && Support.HealthErrors(profile).Count==0;
                Text("HomeTitle",name);Text("HomeDescription",launchReady?"Портативка открыта. Запустите программу и работайте как обычно.":"У этого комплекта пока нет готового запуска. В разделе помощи можно проверить, чего не хватает.");
                Find<Button>("SimpleLaunch").IsEnabled=launchReady;Find<Button>("HelpLaunch").IsEnabled=launchReady;
                Find<Button>("ExportSupport").IsEnabled=true;Find<Button>("CheckHealth").IsEnabled=true;
                Text("SimpleRoot",profile.Root);
                string state=profile.Local(profile.Get("storage","state")),projects=Path.Combine(profile.Root,"Projects");
                Text("SimpleState",Directory.Exists(state)?state:"Эта папка появится при первом сохранении данных:\n"+state);
                Find<Button>("OpenState").IsEnabled=Directory.Exists(state);
                Text("SimpleProjects",Directory.Exists(projects)?projects:"В этом комплекте отдельная папка Projects не создана.");
                Find<Button>("OpenProjects").IsEnabled=Directory.Exists(projects);
                Text("SimpleLogging",profile.Get("diagnostics","file_trace","off")=="off" && profile.Get("diagnostics","registry_trace","off")=="off"?"Запись обращений выключена. Режим журналов задаётся при подготовке комплекта.":"Запись обращений включена. Доступные журналы можно сохранить через раздел помощи.");
                Text("HealthSummary","Проверим наличие нужных файлов и настроек запуска. Это не проверка всех функций самой программы.");
                Box("ProblemDescription").Text="";supportDirty=false;
                Box("Destination").Text=profile.Root+"-studio-"+DateTime.Now.ToString("MMdd-HHmmss");
                Box("CaptureLogs").Text=profile.Local(profile.Get("storage","logs"));
                Box("CaptureInventory").Text="";Box("CaptureSelection").Text="";Box("CaptureOutput").Text="";Box("CaptureSnapshot").Text="";Box("CaptureSourceRoot").Text="";
                foreach(string control in new[]{"EnvironmentInventory","EnvironmentBaseline","EnvironmentWorking","EnvironmentOutput","EnvironmentScopes","ResourceArchive","ResourceRegistryWorking","ResourceDraft"})Box(control).Text="";
                Box("EnvironmentLabel").Text="current-host-not-verified-clean";
                Box("SourceText").Text=File.ReadAllText(profile.PathName,Encoding.UTF8);Box("Changes").Text="Изменений пока нет.";
                LoadReports();RefreshTasks();updateSource=null;Find<Button>("ApplyRuntimeUpdate").IsEnabled=false;dirty=false;Text("Status",developer?"Открыт "+profile.PathName:"Открыта портативка: "+name);
            } finally {loading=false;}
        }
        static List<object> Lines(string text) {return text.Replace("\r","").Split('\n').Where(s=>s.Length>0).Cast<object>().ToList();}
        void Pull() {
            Require();Find<DataGrid>("Redirects").CommitEdit(DataGridEditingUnit.Cell,true);Find<DataGrid>("Redirects").CommitEdit(DataGridEditingUnit.Row,true);
            var app=profile.Section("application");app["id"]=Box("AppId").Text;app["executable"]=Box("Executable").Text;app["working_directory"]=Box("WorkingDirectory").Text;
            var arguments=Profile.Json().DeserializeObject(Box("Arguments").Text) as object[];
            if(arguments==null || arguments.Any(a=>!(a is string) || ((string)a).Contains('\0')))throw new FormatException("Аргументы: нужен JSON-массив строк.");
            app["arguments"]=arguments.ToList();app["mode"]=Choice("Mode");app["children"]=Choice("Children");
            string bootstrap=Choice("Bootstrap");
            if(bootstrap!="launcher" || app.ContainsKey("bootstrap"))app["bootstrap"]=bootstrap;
            if(bootstrap!="launcher")app["bootstrap_dll"]=Box("BootstrapDll").Text;else app.Remove("bootstrap_dll");
            if(bootstrap=="named-export") {app["bootstrap_module"]=Box("BootstrapModule").Text;app["bootstrap_export"]=Box("BootstrapExport").Text;}
            else {app.Remove("bootstrap_module");app.Remove("bootstrap_export");}
            if(profile.Data.ContainsKey("processes") || Flag("RestrictedHost") || Flag("PreferSystem32")) {
                profile.Section("processes")["restricted_token"]=Flag("RestrictedHost")?"host":"box";
                profile.Section("processes")["prefer_system32"]=Flag("PreferSystem32");
            }
            foreach(string field in new[]{"payload","state","logs"})profile.Section("storage")[field]=Box(char.ToUpperInvariant(field[0])+field.Substring(1)).Text;
            var reg=profile.Section("registry");reg["snapshot"]=Box("Snapshot").Text;reg["path_rules"]=Box("PathRules").Text;reg["owned_keys"]=Lines(Box("OwnedKeys").Text);reg["com_metadata"]=Flag("Metadata");
            profile.Section("com")["registry_discovery"]=Flag("NativeCom");profile.Section("com")["managed_registry_discovery"]=Flag("ManagedCom");
            profile.Data["redirects"]=redirects.Select(row=>(object)new Dictionary<string,object>{{"source",row.Source??""},{"target",row.Target??""}}).ToList();
            var diagnostic=profile.Section("diagnostics");diagnostic["file_trace"]=Choice("FileTrace");diagnostic["registry_trace"]=Choice("RegistryTrace");
            double limit;if(!double.TryParse(Box("TraceLimit").Text,NumberStyles.Float,CultureInfo.InvariantCulture,out limit) || double.IsNaN(limit) || double.IsInfinity(limit) || limit<1 || limit>256)throw new FormatException("Лимит журнала: число от 1 до 256 МиБ.");
            // Preserve different original limits unless the user changes this field.
            long bytes=(long)Math.Round(limit*1048576);
            if(profile.Get("diagnostics","file_trace_max_bytes","16777216")!=bytes.ToString(CultureInfo.InvariantCulture))diagnostic["registry_trace_max_bytes"]=bytes;
            diagnostic["file_trace_max_bytes"]=bytes;
        }
        void Preview() {
            Pull();var previous=Toml.Parse(File.ReadAllText(profile.PathName,Encoding.UTF8));var changes=new List<string>();Diff(previous,profile.Data,"",changes);
            Box("Changes").Text=changes.Count==0?"Параметры не изменены.":string.Join("\r\n",changes);
            Box("SourceText").Text=Toml.Write(profile.Data);
            var errors=profile.Validate();Text("Status",errors.Count==0?"Базовая проверка пройдена. Полная проверка выполняется при подготовке.":string.Join("; ",errors));
        }
        static void Diff(Dictionary<string,object> old,Dictionary<string,object> current,string prefix,List<string> output) {
            foreach(string key in old.Keys.Union(current.Keys)) {
                object a,b;old.TryGetValue(key,out a);current.TryGetValue(key,out b);string name=prefix+key;
                if(a is Dictionary<string,object> && b is Dictionary<string,object>)Diff((Dictionary<string,object>)a,(Dictionary<string,object>)b,name+".",output);
                else if(Profile.Json().Serialize(a)!=Profile.Json().Serialize(b)) {
                    var left=a as IList;var right=b as IList;
                    if(left!=null && right!=null && (left.Count>30 || right.Count>30))output.Add(name+": "+left.Count+" → "+right.Count+" элементов (содержимое изменено)");
                    else output.Add(name+": "+Profile.Json().Serialize(a)+" → "+Profile.Json().Serialize(b));
                }
            }
        }
        void LoadReports() {
            Require();var list=Find<ComboBox>("ReportList");list.Items.Clear();
            string folder=Path.Combine(profile.Root,".ntbox","reports");if(Directory.Exists(folder))foreach(string path in Directory.GetFiles(folder,"*.json").OrderBy(Path.GetFileName))list.Items.Add(Path.GetFileName(path));
            if(list.Items.Count>0)list.SelectedIndex=0;else Box("ReportText").Text="Отчётов подготовки пока нет.";
        }
        void ShowReport() {
            if(profile==null || Find<ComboBox>("ReportList").SelectedItem==null)return;
            string name=Find<ComboBox>("ReportList").SelectedItem.ToString();string path=Path.Combine(profile.Root,".ntbox","reports",name);
            const int limit=48000;using(var reader=new StreamReader(path,Encoding.UTF8)) {char[] chars=new char[limit];int count=reader.ReadBlock(chars,0,limit);Box("ReportText").Text=new string(chars,0,count)+(reader.Peek()>=0?"\r\n… Показано начало отчёта. Полный файл: "+path:"");}
        }
        async Task PipelineTask(string operation) {
            if(busy)return;
            try {
                Require();if(backend==null)throw new IOException("Укажите src/management/tools/operations_backend.py на странице сборки. Нужен Python.");
                string output=Box("EnvironmentOutput").Text.Trim();if(output=="")throw new IOException("Укажите новый путь результата.");
                var options=new Dictionary<string,string>{{"backend",backend},{"output",Path.GetFullPath(output)}};
                if(operation=="selection-from-diff") {options["inventory"]=Box("EnvironmentInventory").Text.Trim();options["baseline"]=Box("EnvironmentBaseline").Text.Trim();options["working"]=Box("EnvironmentWorking").Text.Trim();}
                else if(operation=="audit-profile-draft") {options["draft"]=Box("ResourceDraft").Text.Trim();options["inventory"]=Box("EnvironmentInventory").Text.Trim();options["baseline"]=Box("EnvironmentBaseline").Text.Trim();options["working"]=Box("EnvironmentWorking").Text.Trim();if(Flag("AllowUnresolved"))options["allow-unresolved-paths"]="true";}
                else if(operation=="prepare") {options["draft"]=Box("ResourceDraft").Text.Trim();if(Flag("AllowUnresolved"))options["allow-unresolved-paths"]="true";}
                else {options["archive"]=Box("ResourceArchive").Text.Trim();string registry=Box("ResourceRegistryWorking").Text.Trim();if(registry!="")options["registry-working"]=registry;}
                string root=profile.Root;SimplePage(4);busy=true;
                var result=await Task.Run(()=>Operations.Run(operation,root,options));
                if(operation=="profile-from-export" && result.status=="completed" && profile.Root==root)Box("ResourceDraft").Text=Path.Combine(Path.GetFullPath(output),"ntbox.toml");
                Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Ресурсы NTBox",MessageBoxButton.OK,MessageBoxImage.Warning);}
            finally {busy=false;}
        }
        async Task EnvironmentTask(string operation) {
            if(busy)return;
            try {
                Require();if(backend==null)throw new IOException("Укажите src/management/tools/operations_backend.py на странице «Изменения и сборка». Нужен Python.");
                string output=Box("EnvironmentOutput").Text.Trim();if(output=="")throw new IOException("Укажите новый путь результата (для COM — папку).");
                var options=new Dictionary<string,string>{{"backend",backend},{"output",Path.GetFullPath(output)}};
                if(operation=="profile-from-com") {
                    options["inventory"]=Box("EnvironmentInventory").Text.Trim();options["baseline"]=Box("ComBaseline").Text.Trim();options["working"]=Box("ResourceRegistryWorking").Text.Trim();
                    if(Box("ResourceDraft").Text.Trim()!="")options["draft"]=Box("ResourceDraft").Text.Trim();
                  }
                  else if(operation=="environment-sample") {options["inventory"]=Box("EnvironmentInventory").Text.Trim();options["label"]=Box("EnvironmentLabel").Text.Trim();}
                else if(operation=="environment-project" || operation=="com-closure") {options["inventory"]=Box("EnvironmentInventory").Text.Trim();options["snapshot"]=Box("ResourceRegistryWorking").Text.Trim();}
                else if(operation=="registry-snapshot") {options["scopes"]=Box("EnvironmentScopes").Text.Trim();options["label"]=Box("EnvironmentLabel").Text.Trim();}
                else {options["baseline"]=Box("EnvironmentBaseline").Text.Trim();options["working"]=Box("EnvironmentWorking").Text.Trim();}
                string root=profile.Root;SimplePage(4);busy=true;
                var result=await Task.Run(()=>Operations.Run(operation,root,options));
                if(operation=="profile-from-com" && result.status=="completed")Box("ResourceDraft").Text=Path.Combine(Path.GetFullPath(output),"ntbox.toml");
                Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Окружение NTBox",MessageBoxButton.OK,MessageBoxImage.Warning);}
            finally {busy=false;}
        }
        async Task CaptureTask(string operation) {
            if(busy)return;
            try {
                Require();if(backend==null)throw new IOException("Укажите src/management/tools/operations_backend.py на странице «Изменения и сборка». Для Capture-операций нужен Python.");
                string output=Box("CaptureOutput").Text.Trim();if(output=="")throw new IOException("Укажите новый путь результата.");
                var options=new Dictionary<string,string>{{"backend",backend},{"output",Path.GetFullPath(output)}};
                if(operation=="capture-inventory")options["logs"]=Box("CaptureLogs").Text.Trim();
                else if(operation=="capture-rebase") {options["inventory"]=Box("CaptureInventory").Text.Trim();options["source-root"]=Box("CaptureSourceRoot").Text.Trim();}
                else {options["inventory"]=Box("CaptureInventory").Text.Trim();options["selection"]=Box("CaptureSelection").Text.Trim();}
                if(operation=="capture-export" && Box("CaptureSnapshot").Text.Trim()!="")options["snapshot"]=Box("CaptureSnapshot").Text.Trim();
                string root=profile.Root;SimplePage(4);busy=true;
                var result=await Task.Run(()=>Operations.Run(operation,root,options));
                if((operation=="capture-inventory" || operation=="capture-rebase") && result.status=="completed")Box("CaptureInventory").Text=Path.GetFullPath(output);
                Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Capture NTBox",MessageBoxButton.OK,MessageBoxImage.Warning);}
            finally {busy=false;}
        }
        async Task BackendTask(string operation) {
            if(busy)return;
            try {
                Require();if(backend==null)throw new IOException("Сборщик разработки не найден.");
                string output=Path.GetFullPath(Box("Destination").Text);if(File.Exists(output) || Directory.Exists(output))throw new IOException("Выберите новую папку результата.");
                string root=profile.Root;var options=new Dictionary<string,string>{{"backend",backend},{"output",output}};
                if(Flag("AllowUnresolved") && operation=="package")options["allow-unresolved-paths"]="true";
                SimplePage(4);busy=true;Window.IsEnabled=false;var result=await Task.Run(()=>Operations.Run(operation,root,options));
                Box("BuildOutput").Text=Profile.Json().Serialize(result);Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Подготовка NTBox",MessageBoxButton.OK,MessageBoxImage.Warning);}
            finally {busy=false;Window.IsEnabled=true;}
        }
        async Task Build() {
            if(busy)return;
            try {
                Pull();if(backend==null)throw new IOException("Сборщик разработки не найден. Черновик можно сохранить автономно.");
                string destination=Path.GetFullPath(Box("Destination").Text);if(Directory.Exists(destination) || File.Exists(destination))throw new IOException("Папка результата уже существует. Выберите новую.");
                string draft=profile.SaveDraft();dirty=false;bool allow=Flag("AllowUnresolved");
                SimplePage(4);busy=true;Window.IsEnabled=false;Box("BuildOutput").Text="Подготовка новой копии…\n"+destination;Text("Status","Подготовка выполняется. Исходная версия сохраняется.");
                string root=profile.Root;var options=new Dictionary<string,string>{{"backend",backend},{"draft",draft},{"output",destination}};
                if(allow)options["allow-unresolved-paths"]="true";
                var result=await Task.Run(()=>Operations.Run("prepare",root,options));
                Box("BuildOutput").Text=Profile.Json().Serialize(result);Text("Status",result.summary);RefreshTasks();
            } catch(Exception error) {MessageBox.Show(Window,error.Message,"Подготовка копии",MessageBoxButton.OK,MessageBoxImage.Warning);Text("Status",error.Message);}
            finally {busy=false;Window.IsEnabled=true;}
        }
        public static string Arg(string value) {
            var result=new StringBuilder("\"");int slashes=0;
            foreach(char c in value) {if(c=='\\') {slashes++;continue;}if(c=='"') {result.Append('\\',slashes*2+1).Append('"');slashes=0;continue;}result.Append('\\',slashes).Append(c);slashes=0;}
            return result.Append('\\',slashes*2).Append('"').ToString();
        }
        public void Render(string directory) {
            Directory.CreateDirectory(directory);Window.Show();Window.UpdateLayout();
            int[] order={6,7,8,9,10,0,1,2,3,4,5};
            for(int i=0;i<order.Length;i++) {
                int page=order[i];SetDeveloperMode(page<6);
                if(page<6)Find<ListBox>("DeveloperNavigation").SelectedIndex=page;else Find<ListBox>("Navigation").SelectedIndex=page-6;
                SelectPage(page);Window.UpdateLayout();
                Window.Dispatcher.Invoke(System.Windows.Threading.DispatcherPriority.ApplicationIdle,new Action(()=>{}));
                Window.UpdateLayout();
                var content=(FrameworkElement)Window.Content;
                var bitmap=new RenderTargetBitmap((int)content.ActualWidth,(int)content.ActualHeight,96,96,PixelFormats.Pbgra32);bitmap.Render(content);
                var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bitmap));using(var file=File.Create(Path.Combine(directory,"studio-"+i+".png")))encoder.Save(file);
            }
            dirty=false;Window.Close();
        }
        public void Exercise(string output) {
            Window.Show();Window.UpdateLayout();
            Box("AppId").Text="Studio UI edited";
            Box("Arguments").Text=Profile.Json().Serialize(new[]{"--проверка","value with spaces",""});
            redirects.Add(new RedirectRow {Source=@"%LOCALAPPDATA%\StudioFixture",Target=".ntbox/state/ui"});
            Choice("FileTrace","all");Box("TraceLimit").Text="24";
            SetDeveloperMode(true);Find<ListBox>("DeveloperNavigation").SelectedIndex=5;SelectPage(5);Preview();string draft=profile.SaveDraft();
            File.WriteAllText(output,Profile.Json().Serialize(new {draft=draft,changes=Box("Changes").Text}),new UTF8Encoding(false));
            dirty=false;Window.Close();
        }
        public void ExerciseSimple(string output) {
            Window.Show();Window.UpdateLayout();
            bool home=Find<StackPanel>("HomePage").IsVisible,hidden=!Find<TextBox>("OwnedKeys").IsVisible && !Find<ListBox>("DeveloperNavigation").IsVisible;
            Find<Button>("HomeHelp").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Window.UpdateLayout();
            bool help=Find<StackPanel>("HelpPage").IsVisible;CheckHealth();
            SetDeveloperMode(true);Find<ListBox>("DeveloperNavigation").SelectedIndex=3;SelectPage(3);Window.UpdateLayout();
            bool advanced=Find<TextBox>("OwnedKeys").IsVisible;
            SetDeveloperMode(false);Window.UpdateLayout();
            File.WriteAllText(output,Profile.Json().Serialize(new {home=home,advanced_hidden=hidden,help=help,advanced_available=advanced,returned_home=Find<StackPanel>("HomePage").IsVisible,
                health=Find<TextBlock>("HealthSummary").Text,backend_available=backend!=null,
                bundled_python=Operations.BundledPython()!=null}),new UTF8Encoding(false));
            dirty=false;supportDirty=false;Window.Close();
        }
        public void ExerciseTasks(string output) {
            Window.Show();RefreshTasks();SimplePage(4);Window.UpdateLayout();
            var row=Find<ListBox>("TaskList").SelectedItem as TaskRow;
            File.WriteAllText(output,Profile.Json().Serialize(new {count=Find<ListBox>("TaskList").Items.Count,
                task_id=row==null?null:row.Record.task_id,status=row==null?null:row.Record.status,progress=Find<ProgressBar>("TaskProgress").Value,detail=Find<TextBlock>("TaskDetail").Text,visible=Find<StackPanel>("TasksPage").IsVisible}),new UTF8Encoding(false));
            dirty=false;Window.Close();
        }
    }

    static class Program {
        [STAThread] static int Main(string[] args) {
            try {
                if(args.Length>=3 && args[0]=="--roundtrip") {File.WriteAllText(args[2],Toml.Write(Profile.Open(args[1]).Data),new UTF8Encoding(false));return 0;}
                if(args.Length>=3 && args[0]=="--inspect") {var p=Profile.Open(args[1]);File.WriteAllText(args[2],Profile.Json().Serialize(new {root=p.Root,config=p.Data,plans_match=p.PlansMatch(),errors=p.Validate()}),new UTF8Encoding(false));return 0;}
                if(args.Length>=3 && args[0]=="--draft-test") {
                    var p=Profile.Open(args[1]);p.Section("application")["id"]="Studio fixture edited";
                    File.WriteAllText(args[2],p.SaveDraft(),new UTF8Encoding(false));return 0;
                }
                if(args.Length>=3 && args[0]=="--support-test") {Support.Export(args[1],args.Length>3?args[3]:"",args[2]);return 0;}
                if(args.Length>=3 && args[0]=="--preparation-test") {Support.SavePreparation(args[1],args[2]);return 0;}
                var app=new Application {ShutdownMode=ShutdownMode.OnMainWindowClose};var studio=new Studio();app.MainWindow=studio.Window;
                if(args.Length>=3 && args[0]=="--render") {studio.Open(args[1]);studio.Render(args[2]);return 0;}
                if(args.Length>=3 && args[0]=="--ui-test") {studio.Open(args[1]);studio.Exercise(args[2]);return 0;}
                if(args.Length>=3 && args[0]=="--simple-ui-test") {studio.Open(args[1]);studio.ExerciseSimple(args[2]);return 0;}
                if(args.Length>=3 && args[0]=="--tasks-ui-test") {studio.Open(args[1]);studio.ExerciseTasks(args[2]);return 0;}
                string config=args.Length>0?args[0]:Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"ntbox.toml");
                if(File.Exists(config))studio.Open(config);
                app.Run(studio.Window);return 0;
            } catch(Exception error) {
                string message=error.ToString();if(args.Length>0 && args[0].StartsWith("--",StringComparison.Ordinal)) {
                    string path=Path.Combine(Path.GetTempPath(),"ntbox-studio-error-"+Process.GetCurrentProcess().Id+".txt");File.WriteAllText(path,message);return 1;
                }
                MessageBox.Show(message,"NTBox Studio",MessageBoxButton.OK,MessageBoxImage.Error);return 1;
            }
        }
    }
}
