using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Data;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using NTBox.Projects;
using Forms=System.Windows.Forms;

namespace NTBox.ProjectStudio {
    public sealed class PreparationResource : INotifyPropertyChanged {
        public string id {get;set;}
        public string kind {get;set;}
        public string path {get;set;}
        public int view {get;set;}
        public string snapshots_text {get;set;}
        public string trace_text {get;set;}
        public string summary {get;set;}
        public bool supported {get;set;}
        public bool virtual_supported {get;set;}
        bool take,route;
        public bool collect {get{return take;}set{take=value;Changed("collect");}}
        public bool virtualize {get{return route;}set{route=value;Changed("virtualize");}}
        public object before {get;set;}
        public object after {get;set;}
        public object runtime_after {get;set;}
        public object members {get;set;}
        public object runtime_members {get;set;}
        public object directories {get;set;}
        public object runtime_directories {get;set;}
        public event PropertyChangedEventHandler PropertyChanged;
        void Changed(string name){if(PropertyChanged!=null)PropertyChanged(this,new PropertyChangedEventArgs(name));}
    }
    public sealed class PreparationState {
        public int revision {get;set;}
        public int step {get;set;}
        public int maximum_step {get;set;}
        public string name {get;set;}
        public string installer {get;set;}
        public Dictionary<string,object> scope {get;set;}
        public bool expanded_scan {get;set;}
        public Dictionary<string,Dictionary<string,object>> scope_presets {get;set;}
        public Dictionary<string,Dictionary<string,object>> snapshots {get;set;}
        public Dictionary<string,object> suggestions {get;set;}
        public List<PreparationResource> resources {get;set;}
        public object[] traces {get;set;}
        public Dictionary<string,object> output {get;set;}
    }
    // The former ProjectsWindow is retained as source/history and in earlier kits.
    // The normal Studio entry opens this one preparation workflow, using shared operations.
    public sealed class WizardWindow {
        public readonly Window Window;
        Catalog catalog;
        readonly string settingsFile;
        readonly ListBox projects=new ListBox {BorderThickness=new Thickness(0),HorizontalContentAlignment=HorizontalAlignment.Stretch};
        readonly StackPanel sidebar=new StackPanel();
        readonly StackPanel header=new StackPanel();
        readonly ContentControl body=new ContentControl();
        readonly TextBlock status=new TextBlock {Margin=new Thickness(10,4,10,4),TextWrapping=TextWrapping.Wrap};
        readonly ProgressBar progress=new ProgressBar {Height=2,IsIndeterminate=true,Visibility=Visibility.Collapsed};
        readonly StackPanel navigation=new StackPanel {Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right};
        readonly string[] steps={"1  Снимок до","2  Установка","3  Снимок после","4  Фильтрация","5  Создание"};
        ProjectItem selected;
        PreparationState state;
        bool busy,loading;
        int step,category;
        bool dirty;
        TextBox nameBox,installerBox,rootsBox,registryBox,exeBox,destinationBox;
        ComboBox archBox;
        DataGrid grid;
        CheckBox headerCollect,headerVirtual;
        CheckBox expandedScan;
        bool changingHeaders;
        public WizardWindow(Catalog source,string selectedId,string settings) {
            catalog=source;settingsFile=settings;
            Window=new Window {Title="NTBox Studio — мастер портативки",Width=1100,Height=720,MinWidth=900,MinHeight=560,FontFamily=new FontFamily("Segoe UI"),FontSize=12,Background=Brushes.White,WindowStartupLocation=WindowStartupLocation.CenterScreen};
            Window.Resources=(ResourceDictionary)System.Windows.Markup.XamlReader.Parse(@"<ResourceDictionary xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>
              <Style TargetType='Button'><Setter Property='Background' Value='White'/><Setter Property='Foreground' Value='#263B50'/><Setter Property='BorderBrush' Value='#D8DFE7'/><Setter Property='BorderThickness' Value='1'/><Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'><Border x:Name='frame' Background='{TemplateBinding Background}' BorderBrush='{TemplateBinding BorderBrush}' BorderThickness='{TemplateBinding BorderThickness}' CornerRadius='3' Padding='{TemplateBinding Padding}'><ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/></Border><ControlTemplate.Triggers><Trigger Property='IsMouseOver' Value='True'><Setter TargetName='frame' Property='Background' Value='#EDF3FA'/></Trigger><Trigger Property='IsEnabled' Value='False'><Setter Property='Opacity' Value='.45'/></Trigger><Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='frame' Property='BorderBrush' Value='#769FC5'/></Trigger></ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter></Style>
              <Style TargetType='TabControl'><Setter Property='BorderThickness' Value='0'/><Setter Property='Background' Value='White'/></Style>
              <Style TargetType='TabItem'><Setter Property='Padding' Value='8,4'/></Style>
              <Style TargetType='DataGridColumnHeader'><Setter Property='Background' Value='#F3F5F8'/><Setter Property='Padding' Value='5,5'/><Setter Property='BorderThickness' Value='0'/></Style>
              <Style TargetType='DataGridCell'><Setter Property='BorderThickness' Value='0'/><Setter Property='Padding' Value='3,3'/><Setter Property='ToolTip' Value='{Binding path}'/></Style>
            </ResourceDictionary>");
            Id(Window,"wizard.window");
            var root=new DockPanel {Background=Brushes.White};Window.Content=root;
            var bottom=new StackPanel();DockPanel.SetDock(bottom,Dock.Bottom);bottom.Children.Add(progress);bottom.Children.Add(status);root.Children.Add(bottom);
            var left=new DockPanel {Width=180,Background=new SolidColorBrush(Color.FromRgb(246,247,249))};DockPanel.SetDock(left,Dock.Left);root.Children.Add(left);
            var lower=new StackPanel {Margin=new Thickness(6)};DockPanel.SetDock(lower,Dock.Bottom);
            lower.Children.Add(Action("Настройки",Settings,"wizard.settings"));lower.Children.Add(Action("Обновить",async()=>await Refresh(selected==null?null:selected.project_id),"wizard.refresh"));left.Children.Add(lower);
            sidebar.Margin=new Thickness(6,10,6,6);DockPanel.SetDock(sidebar,Dock.Top);left.Children.Add(sidebar);
            sidebar.Children.Add(Label("NTBox Studio",16));sidebar.Children.Add(Action("+ Новый проект",NewProject,"wizard.new"));
            projects.Background=Brushes.Transparent;Id(projects,"wizard.projects");left.Children.Add(projects);
            projects.SelectionChanged+=async(s,e)=>{if(loading||busy)return;var next=(projects.SelectedItem as ListBoxItem);if(next==null)return;var item=(ProjectItem)next.Tag;if(selected!=null&&selected.project_id==item.project_id)return;if(!await SaveChoices())return;await Select(item);};
            var main=new DockPanel {Margin=new Thickness(12,10,12,8)};root.Children.Add(main);
            DockPanel.SetDock(header,Dock.Top);main.Children.Add(header);
            DockPanel.SetDock(navigation,Dock.Bottom);navigation.Margin=new Thickness(0,8,0,0);main.Children.Add(navigation);main.Children.Add(body);
            Window.Closing+=(s,e)=>{if(busy){e.Cancel=true;status.Text="Дождитесь завершения операции: её материалы сохраняются в Lab.";}else if(dirty){e.Cancel=true;SaveAndClose();}};
            Window.Loaded+=async(s,e)=>await Refresh(selectedId);
        }
        async void SaveAndClose(){if(await SaveChoices())Window.Close();}
        static void Id(DependencyObject obj,string id){AutomationProperties.SetAutomationId(obj,id);}
        static TextBlock Label(string text,double size=12){return new TextBlock {Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,0,0,8),Foreground=new SolidColorBrush(Color.FromRgb(39,53,69))};}
        Button Action(string label,Action action,string id=null){var button=new Button {Content=label,Padding=new Thickness(8,3,8,3),Margin=new Thickness(0,0,6,5),MinHeight=25,HorizontalAlignment=HorizontalAlignment.Left};if(id!=null)Id(button,id);button.Click+=(s,e)=>{if(!busy)action();};return button;}
        TextBox Field(StackPanel panel,string caption,string value,string id,bool multiline=false){panel.Children.Add(Label(caption));var field=new TextBox {Text=value??"",Padding=new Thickness(5,3,5,3),Margin=new Thickness(0,0,0,10),AcceptsReturn=multiline,TextWrapping=multiline?TextWrapping.Wrap:TextWrapping.NoWrap,VerticalScrollBarVisibility=multiline?ScrollBarVisibility.Auto:ScrollBarVisibility.Hidden,MinHeight=multiline?65:25};Id(field,id);panel.Children.Add(field);return field;}
        string PickFile(string filter){var dialog=new Microsoft.Win32.OpenFileDialog {Filter=filter,CheckFileExists=true};return dialog.ShowDialog(Window)==true?dialog.FileName:null;}
        string PickFolder(string title){using(var dialog=new Forms.FolderBrowserDialog {Description=title,ShowNewFolderButton=true})return dialog.ShowDialog()==Forms.DialogResult.OK?dialog.SelectedPath:null;}
        async Task Refresh(string id) {
            if(busy)return;
            if(!await SaveChoices())return;
            loading=true;projects.Items.Clear();
            try {
                var items=catalog.Scan();
                foreach(var item in items.projects.Where(p=>p.lab_paths.Count>0)) {
                    var row=new DockPanel();var menu=Action("⋯",()=>Menu(item));DockPanel.SetDock(menu,Dock.Right);row.Children.Add(menu);
                    row.Children.Add(new TextBlock {Text=item.name,TextTrimming=TextTrimming.CharacterEllipsis,Margin=new Thickness(4,5,2,5)});
                    var entry=new ListBoxItem {Content=row,Tag=item,Padding=new Thickness(0)};projects.Items.Add(entry);
                    if(item.project_id==id)projects.SelectedItem=entry;
                }
                if(projects.SelectedItem==null&&projects.Items.Count>0)projects.SelectedIndex=0;
                status.Text=items.issues.Count==0?"Готово":String.Join("; ",items.issues);
            }catch(Exception error){status.Text=error.Message;}
            finally{loading=false;}
            if(projects.SelectedItem!=null)await Select((ProjectItem)((ListBoxItem)projects.SelectedItem).Tag);
            else {selected=null;state=null;header.Children.Clear();navigation.Children.Clear();body.Content=Label("Создайте проект, чтобы начать подготовку портативки.",16);}
        }
        async void NewProject(){if(!await SaveChoices())return;try{string path=catalog.Create("Новый проект");await Refresh(Catalog.ReadRecord(Path.Combine(path,"project.json"),false).project_id);}catch(Exception e){status.Text=e.Message;}}
        void Menu(ProjectItem item){var menu=new ContextMenu();var delete=new MenuItem {Header="Удалить проект…"};delete.Click+=async(s,e)=>{if(busy||!await SaveChoices())return;if(MessageBox.Show(Window,"Убрать проект «"+item.name+"» из списка?\nМатериалы будут сохранены в Lab/.archive. Готовая портативка останется.","Удаление проекта",MessageBoxButton.OKCancel,MessageBoxImage.Question,MessageBoxResult.Cancel)!=MessageBoxResult.OK)return;try{catalog.Archive(item.project_id);await Refresh(selected!=null&&selected.project_id!=item.project_id?selected.project_id:null);}catch(Exception error){status.Text=error.Message;}};menu.Items.Add(delete);menu.IsOpen=true;}
        async Task Select(ProjectItem item){selected=item;state=null;dirty=false;header.Children.Clear();navigation.Children.Clear();body.Content=Label("Загрузка проекта…");if(item.lab_paths.Count!=1){body.Content=Label("Конфликт Project ID: нужен один проект в Lab.");return;}await Operation("status",null,false);if(state!=null){step=state.step;Draw();}else body.Content=Label(status.Text);}
        Dictionary<string,object> Request(){return new Dictionary<string,object>{{"revision",state.revision}};}
        async Task<bool> Operation(string operation,Dictionary<string,object> request,bool redraw=true) {
            if(busy||selected==null)return false;
            busy=true;progress.Visibility=Visibility.Visible;projects.IsEnabled=false;sidebar.IsEnabled=false;body.IsEnabled=false;header.IsEnabled=false;navigation.IsEnabled=false;
            status.Text=operation=="before"||operation=="after"||operation=="runtime"?"Создаётся снимок: метаданные файлов и значения реестра. Содержимое файлов не читается…":"Выполняется операция…";
            var meter=new System.Windows.Threading.DispatcherTimer {Interval=TimeSpan.FromSeconds(1)};
            string progressFile=Path.Combine(selected.lab_paths[0],"preparation","progress.json");DateTime since=DateTime.UtcNow;
            meter.Tick+=(s,e)=>{try{var info=new FileInfo(progressFile);if(!info.Exists||info.Length>65536||info.LastWriteTimeUtc<since)return;var value=Catalog.Json().Deserialize<Dictionary<string,object>>(File.ReadAllText(progressFile,Encoding.UTF8));string phase=Convert.ToString(value["phase"]);double elapsed=Convert.ToDouble(value["seconds"]);status.Text=phase=="files"?String.Format("Обход файлов: {0:N0} · {1:F0} с",value["files"],elapsed):phase=="registry"?String.Format("Чтение реестра: {0}, {1} бит · ключей {2} · {3:F0} с",value.ContainsKey("hive")?value["hive"]:"",value.ContainsKey("view")?value["view"]:"",value.ContainsKey("keys")?value["keys"]:0,elapsed):String.Format("Сохранение снимка · {0:F0} с",elapsed);}catch(IOException){}catch(ArgumentException){}catch(KeyNotFoundException){}};
            if(operation=="before"||operation=="after"||operation=="runtime")meter.Start();
            try {
                string project=selected.lab_paths[0];var options=new Dictionary<string,string>();
                if(request!=null){string directory=Path.Combine(project,"preparation","requests");Directory.CreateDirectory(directory);string input=Path.Combine(directory,Guid.NewGuid().ToString("N")+".json");File.WriteAllText(input,Catalog.Json().Serialize(request),new UTF8Encoding(false));options.Add("--input",input);}
                var result=await Task.Run(()=>WorkingProfile.Prepare(operation,project,options));
                state=Catalog.Json().Deserialize<PreparationState>(Catalog.Json().Serialize(result));
                dirty=false;status.Text="Операция завершена. Материалы сохранены в Lab.";
                if(!String.IsNullOrWhiteSpace(state.name)){selected.name=state.name;foreach(ListBoxItem row in projects.Items)if(((ProjectItem)row.Tag).project_id==selected.project_id){var text=((DockPanel)row.Content).Children.OfType<TextBlock>().First();text.Text=state.name;}}
                if(redraw)Draw();return true;
            }catch(Exception error){status.Text=error.Message;return false;}
            finally{meter.Stop();busy=false;progress.Visibility=Visibility.Collapsed;projects.IsEnabled=true;sidebar.IsEnabled=true;body.IsEnabled=true;header.IsEnabled=true;navigation.IsEnabled=true;}
        }
        async Task<bool> SaveChoices(){if(!dirty||state==null||selected==null)return true;try{return state.maximum_step==0?await Operation("configure",ConfigurationRequest(),true):await Operation("selection",SelectionRequest(),true);}catch(Exception error){status.Text=error.Message;return false;}}
        Dictionary<string,object> ConfigurationRequest(){var request=Request();request["name"]=nameBox.Text;request["installer"]=installerBox.Text;request["expanded_scan"]=expandedScan.IsChecked==true;request["scope"]=new {file_roots=rootsBox.Text.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries).Select(x=>x.Trim()).ToArray(),registry_scopes=Catalog.Json().DeserializeObject(registryBox.Text)};return request;}
        Dictionary<string,object> SelectionRequest(){var request=Request();request["choices"]=state.resources.Select(r=>new {r.id,r.collect,r.virtualize}).ToArray();request["name"]=nameBox==null?state.name:nameBox.Text;return request;}
        async Task Move(int target){if(!await SaveChoices())return;var request=Request();request["step"]=target;if(await Operation("navigate",request,false)){step=target;Draw();}}
        void Draw(){
            if(state==null)return;
            nameBox=null;header.Children.Clear();navigation.Children.Clear();
            var tabs=new WrapPanel();header.Children.Add(tabs);
            for(int i=0;i<steps.Length;i++){int target=i;var button=Action(steps[i],async()=>await Move(target),"wizard.step."+i);button.FontWeight=i==step?FontWeights.SemiBold:FontWeights.Normal;button.IsEnabled=i<=state.maximum_step;tabs.Children.Add(button);}
            header.Children.Add(Label(String.IsNullOrWhiteSpace(state.name)?"Новый проект":state.name,17));
            var back=Action("Назад",async()=>await Move(step-1),"wizard.back");back.IsEnabled=step>0;navigation.Children.Add(back);
            var next=Action("Далее",async()=>await Move(step+1),"wizard.next");next.IsEnabled=step<4&&step<state.maximum_step;navigation.Children.Add(next);
            if(step==3){DrawResources();return;}
            var panel=new StackPanel {Margin=new Thickness(0,8,8,0)};
            body.Content=new ScrollViewer {Content=panel,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
            if(step==0)DrawBefore(panel);else if(step==1)DrawInstall(panel);else if(step==2)DrawAfter(panel);else DrawBuild(panel);
        }
        void DrawBefore(StackPanel panel){
            panel.Children.Add(Label("Снимок системы до установки",16));
            panel.Children.Add(Label("Сохраните исходное состояние. Это сравнение выбранных областей, а не точка восстановления Windows."));
            nameBox=Field(panel,"Название программы · необязательно",state.name,"wizard.name");
            installerBox=Field(panel,"Установщик EXE/MSI · необязательно",state.installer,"wizard.installer");
            panel.Children.Add(Action("Выбрать установщик…",()=>{string path=PickFile("Установщики|*.exe;*.msi|Все файлы|*.*");if(path!=null)installerBox.Text=path;},"wizard.installer.browse"));
            expandedScan=new CheckBox {Content="Расширенное сканирование",IsChecked=state.expanded_scan,Margin=new Thickness(0,6,0,8),IsEnabled=state.maximum_step==0};Id(expandedScan,"wizard.snapshot.expanded");panel.Children.Add(expandedScan);
            var coverage=Label("");panel.Children.Add(coverage);
            Action describe=()=>coverage.Text=expandedScan.IsChecked==true?"Все локальные фиксированные диски; полные HKCU/HKLM/HKU в обоих видах. Сетевые диски и недоступные/незагруженные данные не включаются. Ошибки сохраняются.":"Основные папки программ, ProgramData и Local/Roaming AppData; Software и службы. Для необычных мест установки включите расширенное сканирование.";
            describe();
            var advanced=new StackPanel();
            rootsBox=Field(advanced,"Папки для чтения · по одной в строке",String.Join(Environment.NewLine,((System.Collections.IEnumerable)state.scope["file_roots"]).Cast<object>().Select(Convert.ToString)),"wizard.snapshot.roots",true);
            registryBox=Field(advanced,"Области реестра · JSON с hive, subkey, view",Catalog.Json().Serialize(state.scope["registry_scopes"]),"wizard.snapshot.registry",true);
            RoutedEventHandler scopeChanged=(s,e)=>{if(state.maximum_step!=0)return;var preset=state.scope_presets[expandedScan.IsChecked==true?"expanded":"standard"];rootsBox.Text=String.Join(Environment.NewLine,((System.Collections.IEnumerable)preset["file_roots"]).Cast<object>().Select(Convert.ToString));registryBox.Text=Catalog.Json().Serialize(preset["registry_scopes"]);dirty=true;describe();};expandedScan.Checked+=scopeChanged;expandedScan.Unchecked+=scopeChanged;
            advanced.Children.Add(Label("В обоих режимах — размер, даты и атрибуты без чтения содержимого. Изменение с сохранёнными метаданными требует отдельного трейса."));
            advanced.Children.Add(Label("Reparse points не обходятся. Lab и Portables исключены. Ошибки доступа сохраняются и показываются отдельно."));
            nameBox.TextChanged+=(s,e)=>dirty=state.maximum_step==0;installerBox.TextChanged+=(s,e)=>dirty=state.maximum_step==0;rootsBox.TextChanged+=(s,e)=>dirty=state.maximum_step==0;registryBox.TextChanged+=(s,e)=>dirty=state.maximum_step==0;
            panel.Children.Add(new Expander {Header="Параметры снимка",Content=advanced,Margin=new Thickness(0,0,0,12)});
            var take=Action("Создать снимок",async()=>{
                try{var request=ConfigurationRequest();
                    if(!await Operation("configure",request,false))return;
                    var capture=Request();capture["exclusions"]=new[]{catalog.Lab,catalog.Portables};if(await Operation("before",capture,false)){step=1;Draw();}
                }catch(Exception error){status.Text=error.Message;}
            },"wizard.snapshot.before");take.IsEnabled=state.maximum_step==0;panel.Children.Add(take);
            if(state.maximum_step>0){nameBox.IsReadOnly=true;installerBox.IsReadOnly=true;advanced.IsEnabled=false;SnapshotInfo(panel,"before");}
        }
        void SnapshotInfo(StackPanel panel,string key){
            Dictionary<string,object> record;if(!state.snapshots.TryGetValue(key,out record))return;
            bool complete=Convert.ToBoolean(record["complete"]);
            panel.Children.Add(Label(complete?"Снимок сохранён. Ошибок в выбранных областях не обнаружено.":"Снимок сохранён частично. Ошибок доступа/чтения: "+record["issues"]+". Полнота захвата не подтверждена."));
            if(record.ContainsKey("timings")){var timings=(Dictionary<string,object>)record["timings"];panel.Children.Add(Label(String.Format("Файлов: {0}. Обход: {1:F2} с · Реестр: {2:F2} с · Сохранение: {3:F2} с",record["files"],Convert.ToDouble(timings["files_seconds"]),Convert.ToDouble(timings["registry_seconds"]),Convert.ToDouble(timings["save_seconds"]))));}
            panel.Children.Add(Action("Показать данные снимка",()=>OpenText(Path.Combine(selected.lab_paths[0],"preparation",Convert.ToString(record["file"])) )));
        }
        void DrawInstall(StackPanel panel){
            panel.Children.Add(Label("Установка программы",16));
            panel.Children.Add(Label(String.IsNullOrWhiteSpace(state.installer)?"Установите программу обычным способом. После завершения вернитесь в мастер.":state.installer));
            if(!String.IsNullOrWhiteSpace(state.installer))panel.Children.Add(Action("Установить",async()=>{if(await Operation("install",Request()))status.Text="Установщик запущен. Завершите установку и подтвердите это кнопкой ниже.";},"wizard.install"));
            panel.Children.Add(Label("Запуск установщика не означает завершения установки. Мастер не изменяет его параметры и не распаковывает его вместо установки."));
            panel.Children.Add(Action("Установка завершена",async()=>{if(await Operation("installed",Request(),false)){step=2;Draw();}},"wizard.installed"));
        }
        void DrawAfter(StackPanel panel){
            panel.Children.Add(Label("Снимок системы после установки",16));
            var take=Action("Создать снимок",async()=>await Operation("after",Request()),"wizard.snapshot.after");take.IsEnabled=!state.snapshots.ContainsKey("after");panel.Children.Add(take);
            SnapshotInfo(panel,"after");
            if(!state.snapshots.ContainsKey("after"))return;
            nameBox=Field(panel,"Название проекта",state.name,"wizard.name");
            panel.Children.Add(Action("Сохранить название",async()=>await Operation("selection",SelectionRequest()),"wizard.name.save"));
            nameBox.TextChanged+=(s,e)=>dirty=true;
            if(state.suggestions!=null)panel.Children.Add(new Expander {Header="Основания предложенного названия и EXE",Content=new TextBox {Text=Catalog.Json().Serialize(state.suggestions),IsReadOnly=true,TextWrapping=TextWrapping.Wrap,AcceptsReturn=true,MaxHeight=100},Margin=new Thickness(0,0,0,12)});
            var trace=new StackPanel();
            trace.Children.Add(Label("Необязательно: поработайте в установленной программе без NTBox. Для проверки изменений сделайте снимок после работы. Procmon CSV можно добавить отдельно; запись Procmon пока запускается вне Studio."));
            var installedExe=Field(trace,"Установленный EXE для обычного запуска","","wizard.trace.exe");
            trace.Children.Add(Action("Выбрать и запустить…",()=>{string path=PickFile("Программа|*.exe");if(path==null)return;installedExe.Text=path;try{Process.Start(new ProcessStartInfo(path) {UseShellExecute=true,WorkingDirectory=Path.GetDirectoryName(path)});}catch(Exception error){status.Text=error.Message;}},"wizard.trace.launch"));
            trace.Children.Add(Action("Создать снимок после работы",async()=>{if(await SaveChoices())await Operation("runtime",Request());},"wizard.snapshot.runtime"));
            var pids=Field(trace,"PID нужных процессов из записи Procmon · через запятую","","wizard.trace.pids");
            trace.Children.Add(Action("Добавить Procmon CSV…",async()=>{try{string file=PickFile("Procmon CSV|*.csv");if(file==null)return;if(!await SaveChoices())return;var request=Request();request["path"]=file;request["pids"]=pids.Text.Split(',').Select(x=>Int32.Parse(x.Trim())).ToArray();await Operation("trace-import",request);}catch(Exception error){status.Text=error.Message;}},"wizard.trace.import"));
            trace.Children.Add(Label("Чтение/запись — только по успешным событиям. Создание/изменение — по снимку после работы. CSV не содержит надёжный WOW64 вид: события реестра сохраняются в материалах без угадывания вида."));
            if(state.traces!=null&&state.traces.Length>0)trace.Children.Add(Label("Трасс добавлено: "+state.traces.Length));
            panel.Children.Add(new Expander {Header="Дополнительный сбор во время работы",Content=trace});
        }
        void DrawResources(){
            var layout=new DockPanel();body.Content=layout;
            var tabs=new TabControl {Margin=new Thickness(0,4,0,8)};DockPanel.SetDock(tabs,Dock.Top);layout.Children.Add(tabs);
            var categories=new[]{"files","registry","com","tasks","services"};var labels=new[]{"Файлы и папки","Реестр","COM","Задачи","Службы"};
            for(int i=0;i<labels.Length;i++)tabs.Items.Add(new TabItem {Header=labels[i]});
            tabs.SelectedIndex=category;tabs.SelectionChanged+=(s,e)=>{if(e.Source==tabs&&tabs.SelectedIndex!=category){category=tabs.SelectedIndex;DrawResources();}};
            var lower=new StackPanel();DockPanel.SetDock(lower,Dock.Bottom);layout.Children.Add(lower);
            lower.Children.Add(Label("Забираем — копируем начальное содержимое. Виртуализируем — направляем обращения в комплект. Для реестра правило действует на ключ и его подветки; сбор сохраняет все значения выбранного ключа. Галочки не выбираются автоматически."));
            var actions=new WrapPanel();lower.Children.Add(actions);actions.Children.Add(Action("Сохранить отбор",async()=>await SaveChoices(),"wizard.selection.save"));
            actions.Children.Add(Action("Подробнее о ресурсе",()=>{if(grid.SelectedItem!=null)ShowDetails((PreparationResource)grid.SelectedItem);},"wizard.resource.details"));
            grid=new DataGrid {AutoGenerateColumns=false,CanUserAddRows=false,CanUserDeleteRows=false,CanUserReorderColumns=false,HeadersVisibility=DataGridHeadersVisibility.Column,RowHeaderWidth=0,GridLinesVisibility=DataGridGridLinesVisibility.Horizontal,Background=Brushes.White,BorderBrush=Brushes.LightGray,BorderThickness=new Thickness(1),SelectionMode=DataGridSelectionMode.Single,IsReadOnly=state.output!=null};Id(grid,"wizard.resources");
            grid.Columns.Add(new DataGridTextColumn {Header="Путь",Binding=new Binding("path"),IsReadOnly=true,Width=new DataGridLength(1,DataGridLengthUnitType.Star),MinWidth=220});
            grid.Columns.Add(new DataGridTextColumn {Header="Снимки",Binding=new Binding("snapshots_text"),IsReadOnly=true,Width=78});
            grid.Columns.Add(new DataGridTextColumn {Header="Трейс",Binding=new Binding("trace_text"),IsReadOnly=true,Width=140});
            grid.Columns.Add(new DataGridTextColumn {Header="Содержимое после",Binding=new Binding("summary"),IsReadOnly=true,Width=140});
            var rows=state.resources.Where(r=>r.kind==categories[category]).ToArray();
            grid.Columns.Add(FlagColumn("Забираем","collect","supported",rows,out headerCollect));
            grid.Columns.Add(FlagColumn("Виртуализируем","virtualize","virtual_supported",rows,out headerVirtual));
            foreach(var row in rows){row.PropertyChanged-=RowChanged;row.PropertyChanged+=RowChanged;}
            grid.IsEnabled=state.output==null;grid.ItemsSource=rows;grid.MouseDoubleClick+=(s,e)=>{if(grid.SelectedItem!=null)ShowDetails((PreparationResource)grid.SelectedItem);};
            layout.Children.Add(grid);UpdateHeaders();
        }
        void RowChanged(object sender,PropertyChangedEventArgs e){dirty=true;UpdateHeaders();}
        DataGridColumn FlagColumn(string label,string property,string support,PreparationResource[] rows,out CheckBox headerBox){
            var check=new CheckBox {Content=label,IsThreeState=true,IsEnabled=state.output==null};headerBox=check;
            check.Click+=(s,e)=>{if(changingHeaders)return;bool value=check.IsChecked==true;changingHeaders=true;foreach(var row in rows){if(property=="collect"&&row.supported)row.collect=value;else if(property=="virtualize"&&row.virtual_supported)row.virtualize=value;}changingHeaders=false;UpdateHeaders();};
            var cell=new FrameworkElementFactory(typeof(Grid));
            var factory=new FrameworkElementFactory(typeof(CheckBox));factory.SetBinding(ToggleButton.IsCheckedProperty,new Binding(property) {Mode=BindingMode.TwoWay,UpdateSourceTrigger=UpdateSourceTrigger.PropertyChanged});factory.SetValue(FrameworkElement.HorizontalAlignmentProperty,HorizontalAlignment.Center);
            var flagStyle=new Style(typeof(CheckBox));var hide=new DataTrigger {Binding=new Binding(support),Value=false};hide.Setters.Add(new Setter(UIElement.VisibilityProperty,Visibility.Collapsed));flagStyle.Triggers.Add(hide);factory.SetValue(FrameworkElement.StyleProperty,flagStyle);cell.AppendChild(factory);
            var dash=new FrameworkElementFactory(typeof(TextBlock));dash.SetValue(TextBlock.TextProperty,"—");dash.SetValue(FrameworkElement.HorizontalAlignmentProperty,HorizontalAlignment.Center);
            var dashStyle=new Style(typeof(TextBlock));var hideDash=new DataTrigger {Binding=new Binding(support),Value=true};hideDash.Setters.Add(new Setter(UIElement.VisibilityProperty,Visibility.Collapsed));dashStyle.Triggers.Add(hideDash);dash.SetValue(FrameworkElement.StyleProperty,dashStyle);cell.AppendChild(dash);
            return new DataGridTemplateColumn {Header=check,CellTemplate=new DataTemplate {VisualTree=cell},Width=property=="collect"?90:130};
        }
        void UpdateHeaders(){if(grid==null||headerCollect==null||changingHeaders)return;changingHeaders=true;var rows=grid.ItemsSource.Cast<PreparationResource>().ToArray();var a=rows.Where(r=>r.supported).ToArray();var b=rows.Where(r=>r.virtual_supported).ToArray();headerCollect.IsChecked=a.Length==0||a.All(r=>!r.collect)?false:a.All(r=>r.collect)?(bool?)true:null;headerVirtual.IsChecked=b.Length==0||b.All(r=>!r.virtualize)?false:b.All(r=>r.virtualize)?(bool?)true:null;changingHeaders=false;}
        static IEnumerable<Dictionary<string,object>> Records(object value){var source=value as System.Collections.IEnumerable;if(source==null)return Enumerable.Empty<Dictionary<string,object>>();return source.Cast<object>().Cast<Dictionary<string,object>>();}
        static string RegistryValue(Dictionary<string,object> value){try{int type=Convert.ToInt32(value["type"]);string hex=Convert.ToString(value["data_hex"]);byte[] raw=Enumerable.Range(0,hex.Length/2).Select(i=>Convert.ToByte(hex.Substring(i*2,2),16)).ToArray();return type==1||type==2||type==7?Encoding.Unicode.GetString(raw).TrimEnd('\0').Replace("\0"," · "):hex;}catch{return "Ошибка декодирования; исходные байты сохранены";}}
        void ShowDetails(PreparationResource row){
            var window=new Window {Owner=Window,Title="Ресурс",Width=850,Height=560,MinWidth=650,MinHeight=400,FontFamily=Window.FontFamily,FontSize=12,Background=Brushes.White,WindowStartupLocation=WindowStartupLocation.CenterOwner};
            var panel=new DockPanel {Margin=new Thickness(12)};window.Content=panel;
            var intro=new StackPanel();DockPanel.SetDock(intro,Dock.Top);panel.Children.Add(intro);
            intro.Children.Add(Label(row.path,15));intro.Children.Add(Label("Снимки: "+row.snapshots_text+"    Трейс: "+row.trace_text));
            intro.Children.Add(Label(row.kind=="registry"||row.kind=="com"?"Вид реестра: "+row.view+" бит. Сбор забирает все значения ключа; виртуализация охватывает и подветки. HKU — наблюдение, без переноса в runtime.":"Снимок хранит метаданные. SHA-256 вычисляется при сборе выбранных файлов и проверяет их копии."));
            var raw=new Expander {Header="Исходные сведения",Content=new TextBox {Text=Catalog.Json().Serialize(row),IsReadOnly=true,AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,MaxHeight=120},Margin=new Thickness(0,8,0,0)};DockPanel.SetDock(raw,Dock.Bottom);panel.Children.Add(raw);
            var tabs=new TabControl();panel.Children.Add(tabs);
            foreach(string phase in new[]{"До","После установки","После работы"}) {
                var table=new DataGrid {AutoGenerateColumns=false,IsReadOnly=true,CanUserAddRows=false,HeadersVisibility=DataGridHeadersVisibility.Column,Background=Brushes.White};
                if(row.kind=="registry"||row.kind=="com"||row.kind=="services") {
                    var record=(phase=="До"?row.before:phase=="После установки"?row.after:row.runtime_after) as Dictionary<string,object>;
                    foreach(string column in new[]{"Имя","Тип","Значение"})table.Columns.Add(new DataGridTextColumn {Header=column,Binding=new Binding(column),Width=column=="Значение"?new DataGridLength(1,DataGridLengthUnitType.Star):new DataGridLength(140)});
                    if(record!=null)table.ItemsSource=Records(record["values"]).Select(v=>new Dictionary<string,object>{{"Имя",Convert.ToString(v["name"])==""?"(По умолчанию)":v["name"]},{"Тип",v["type"]},{"Значение",RegistryValue(v)}}).Select(v=>new ValueDetail {Имя=Convert.ToString(v["Имя"]),Тип=Convert.ToString(v["Тип"]),Значение=Convert.ToString(v["Значение"])}).ToArray();
                }else {
                    foreach(string column in new[]{"path","bytes","modified","attributes"})table.Columns.Add(new DataGridTextColumn {Header=column=="path"?"Путь":column=="bytes"?"Байт":column=="modified"?"Изменён":"Атрибуты",Binding=new Binding("["+column+"]"),Width=column=="path"?new DataGridLength(1,DataGridLengthUnitType.Star):new DataGridLength(column=="modified"?150:75)});
                    if(phase!="До")table.ItemsSource=Records(phase=="После установки"?row.members:row.runtime_members).Select(v=>{var copy=new Dictionary<string,object>(v);copy["modified"]=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddTicks(Convert.ToInt64(v["mtime_ns"])/100).ToLocalTime().ToString("dd.MM.yyyy HH:mm:ss");return copy;}).ToArray();
                }
                tabs.Items.Add(new TabItem {Header=phase,Content=table});
            }
            window.ShowDialog();
        }
        public sealed class ValueDetail {public string Имя {get;set;}public string Тип {get;set;}public string Значение {get;set;}}
        void DrawBuild(StackPanel panel){
            panel.Children.Add(Label("Создание портативки",16));
            if(state.output!=null){panel.Children.Add(Label("Комплект создан: "+state.output["path"]));panel.Children.Add(Label("Запуск — через Start.exe. Проверка приложения и очистка установленной программы выполняются отдельно. Создание комплекта не доказывает его переносимость."));panel.Children.Add(Action("Открыть папку",()=>Process.Start(new ProcessStartInfo("explorer.exe","\""+state.output["path"]+"\"") {UseShellExecute=true})));return;}
            var candidates=state.suggestions==null||!state.suggestions.ContainsKey("executables")?new object[0]:((System.Collections.IEnumerable)state.suggestions["executables"]).Cast<object>().ToArray();
            string suggested=candidates.Length==1?Convert.ToString(((Dictionary<string,object>)candidates[0])["path"]):"";
            exeBox=Field(panel,"EXE запуска · должен входить в выбранные файлы",suggested,"wizard.build.exe");
            panel.Children.Add(Action("Выбрать EXE…",()=>{string value=PickFile("Программа|*.exe");if(value!=null)exeBox.Text=value;},"wizard.build.exe.browse"));
            panel.Children.Add(Label("Предложения берутся из App Paths / DisplayIcon. При нескольких вариантах выберите вручную. В комплекте путь станет App/…; исходный EXE не патчится."));
            panel.Children.Add(Label("Архитектура EXE и вид реестра"));archBox=new ComboBox {ItemsSource=new[]{"x64","x86"},SelectedIndex=0,Width=110,HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,0,0,10)};Id(archBox,"wizard.build.arch");panel.Children.Add(archBox);
            destinationBox=Field(panel,"Новая папка готовой портативки",Path.Combine(catalog.Portables,SafeName(String.IsNullOrWhiteSpace(state.name)?"Portable":state.name)),"wizard.build.destination");
            panel.Children.Add(Action("Выбрать родительскую папку…",()=>{string folder=PickFolder("Куда поместить новую портативку");if(folder!=null)destinationBox.Text=Path.Combine(folder,SafeName(state.name));}));
            panel.Children.Add(Label("Забираем: "+state.resources.Count(r=>r.collect)+" ресурсов. Виртуализируем: "+state.resources.Count(r=>r.virtualize)+". Новый комплект содержит приложение и runtime; материалы Lab и Studio в него не входят."));
            panel.Children.Add(Label("Сейчас одна сборка использует один вид реестра. Выберите записи вида архитектуры EXE. Необработанные пути в реестре и ошибки чтения выбранных ресурсов блокируют сборку с конкретной ошибкой."));
            panel.Children.Add(Action("Создать портативку",async()=>{string executable=exeBox.Text,destination=destinationBox.Text,arch=Convert.ToString(archBox.SelectedItem);if(!await SaveChoices())return;var request=Request();request["executable"]=executable;request["destination"]=destination;request["architecture"]=arch;await Operation("build",request);},"wizard.build"));
        }
        static string SafeName(string value){return String.Join("_",value.Split(Path.GetInvalidFileNameChars(),StringSplitOptions.RemoveEmptyEntries)).Trim().TrimEnd('.');}
        void OpenText(string file){try{Process.Start(new ProcessStartInfo("notepad.exe","\""+file+"\"") {UseShellExecute=true});}catch(Exception error){status.Text=error.Message;}}
        void Settings(){
            var window=new Window {Title="Настройки Studio",Owner=Window,Width=600,SizeToContent=SizeToContent.Height,WindowStartupLocation=WindowStartupLocation.CenterOwner,FontFamily=Window.FontFamily,FontSize=12};
            var panel=new StackPanel {Margin=new Thickness(14)};window.Content=panel;
            var lab=Field(panel,"Lab",catalog.Lab,"wizard.settings.lab");panel.Children.Add(Action("Выбрать Lab…",()=>{string folder=PickFolder("Lab");if(folder!=null)lab.Text=folder;}));
            var ports=Field(panel,"Portables",catalog.Portables,"wizard.settings.portables");panel.Children.Add(Action("Выбрать Portables…",()=>{string folder=PickFolder("Portables");if(folder!=null)ports.Text=folder;}));
            panel.Children.Add(Label("Меняется место поиска. Существующие файлы не перемещаются."));
            var error=Label("");panel.Children.Add(error);
            panel.Children.Add(Action("Сохранить",async()=>{try{if(!await SaveChoices())return;catalog=WorkspaceSettings.Save(settingsFile,lab.Text,ports.Text);window.Close();await Refresh(null);}catch(Exception e){error.Text=e.Message;}},"wizard.settings.save"));window.ShowDialog();
        }
        public async Task RenderReady(string path){try{while(busy)await Task.Delay(50);await Task.Delay(300);Window.UpdateLayout();var surface=(FrameworkElement)Window.Content;var bitmap=new RenderTargetBitmap((int)surface.ActualWidth,(int)surface.ActualHeight,96,96,PixelFormats.Pbgra32);bitmap.Render(surface);var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bitmap));using(var file=new FileStream(path,FileMode.CreateNew))encoder.Save(file);Window.Close();}catch(Exception e){File.WriteAllText(path+".error",e.ToString());Application.Current.Shutdown(1);}}
    }
}
