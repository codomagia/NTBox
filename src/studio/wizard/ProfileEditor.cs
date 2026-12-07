using System;
using System.Collections;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Media;
using NTBox.Projects;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        public sealed class InventoryRow {
            public string Kind {get;set;} public string Path {get;set;} public string Detail {get;set;} public string Extra {get;set;}
            public string SourceFile {get;set;}
            public bool HasSource {get{return !String.IsNullOrEmpty(SourceFile);}}
        }
        static readonly string[] SettingNames={"Запуск","Папки","Реестр","Процессы","Диагностика"};
        public static ProcessStartInfo SourceEditorStart(string file) {
            file=Path.GetFullPath(file);if(!File.Exists(file))throw new FileNotFoundException("Исходный файл не найден.",file);
            return new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"notepad.exe"),"\""+file+"\"") {UseShellExecute=false};
        }
        static DataGrid Table(bool readOnly) {
            var grid=new DataGrid {AutoGenerateColumns=false,IsReadOnly=readOnly,CanUserAddRows=false,CanUserDeleteRows=false,CanUserResizeRows=false,CanUserSortColumns=false,
                HeadersVisibility=DataGridHeadersVisibility.Column,GridLinesVisibility=DataGridGridLinesVisibility.Horizontal,HorizontalGridLinesBrush=new SolidColorBrush(Color.FromRgb(233,237,242)),
                RowHeight=25,ColumnHeaderHeight=26,FontSize=12,BorderBrush=new SolidColorBrush(Color.FromRgb(220,226,233)),BorderThickness=new Thickness(0),
                Background=Brushes.White,AlternatingRowBackground=new SolidColorBrush(Color.FromRgb(248,250,252)),SelectionMode=DataGridSelectionMode.Single,SelectionUnit=DataGridSelectionUnit.FullRow,
                MinHeight=92,MaxHeight=290,Margin=new Thickness(0,3,0,8),HorizontalScrollBarVisibility=ScrollBarVisibility.Auto};
            var header=new Style(typeof(System.Windows.Controls.Primitives.DataGridColumnHeader));header.Setters.Add(new Setter(Control.BackgroundProperty,new SolidColorBrush(Color.FromRgb(249,250,251))));header.Setters.Add(new Setter(Control.ForegroundProperty,Muted));header.Setters.Add(new Setter(Control.PaddingProperty,new Thickness(6,3,6,3)));header.Setters.Add(new Setter(Control.BorderThicknessProperty,new Thickness(0,0,0,1)));grid.ColumnHeaderStyle=header;
            var cell=new Style(typeof(DataGridCell));cell.Setters.Add(new Setter(Control.PaddingProperty,new Thickness(5,2,5,2)));cell.Setters.Add(new Setter(Control.BorderThicknessProperty,new Thickness(0)));grid.CellStyle=cell;
            // The page has a vertical ScrollViewer; size columns to its finite viewport.
            var weights=new Dictionary<DataGridColumn,double>();Action resize=()=>{
                if(grid.ActualWidth<200||grid.Columns.Count==0)return;
                foreach(var c in grid.Columns)if(!weights.ContainsKey(c))weights[c]=c.Width.IsStar?c.Width.Value:0;
                double total=weights.Values.Sum(),available=Math.Max(180,grid.ActualWidth-20-grid.Columns.Where(c=>weights[c]==0).Sum(c=>c.Width.Value));
                if(total>0)foreach(var c in grid.Columns)if(weights[c]>0)c.Width=new DataGridLength(Math.Max(c.MinWidth,available*weights[c]/total));
            };grid.Loaded+=(s,e)=>resize();grid.SizeChanged+=(s,e)=>resize();return grid;
        }
        static DataGridTextColumn Column(string title,string path,double width) {
            var text=new Style(typeof(TextBlock));text.Setters.Add(new Setter(TextBlock.TextTrimmingProperty,TextTrimming.CharacterEllipsis));text.Setters.Add(new Setter(FrameworkElement.ToolTipProperty,new Binding(path)));
            return new DataGridTextColumn {Header=title,Binding=new Binding(path) {UpdateSourceTrigger=UpdateSourceTrigger.PropertyChanged},ElementStyle=text,Width=new DataGridLength(width,DataGridLengthUnitType.Star),MinWidth=90};
        }
        static DataGrid Inventory(IEnumerable<InventoryRow> rows) {var grid=Table(true);grid.Columns.Add(Column("Состав", "Kind",1));grid.Columns.Add(Column("Расположение", "Path",2.5));grid.Columns.Add(Column("Сведения", "Detail",1));grid.ItemsSource=rows;return grid;}
        DataGrid SourcesTable(IEnumerable<InventoryRow> rows,Action<string> open) {
            var grid=Inventory(rows);AutomationProperties.SetAutomationId(grid,"profile.resources");
            var button=new FrameworkElementFactory(typeof(Button));button.SetValue(ContentControl.ContentProperty,"Блокнот");button.SetValue(FrameworkElement.StyleProperty,ButtonStyle);button.SetValue(Control.PaddingProperty,new Thickness(5,2,5,2));
            button.SetValue(FrameworkElement.ToolTipProperty,"Открыть рабочий исходник из Lab в Блокноте.");button.SetBinding(UIElement.VisibilityProperty,new Binding("HasSource") {Converter=new BooleanToVisibilityConverter()});
            button.AddHandler(System.Windows.Controls.Button.ClickEvent,new RoutedEventHandler((sender,e)=>{var row=((FrameworkElement)sender).DataContext as InventoryRow;if(row!=null&&row.HasSource)try{open(row.SourceFile);}catch(Exception error){Error(error);}}));
            grid.Columns.Add(new DataGridTemplateColumn {Header="Просмотр",CellTemplate=new DataTemplate {VisualTree=button},Width=new DataGridLength(83),MinWidth=83,MaxWidth=83});return grid;
        }
        static string S(Dictionary<string,object> data,string key) {return Convert.ToString(data[key]);}
        static IEnumerable<object> Items(object value) {return ((IEnumerable)value).Cast<object>();}
        static string Size(object value) {
            double n=Convert.ToDouble(value);if(n<1000)return n.ToString("0")+" Б";
            if(n<1000000)return (n/1000).ToString("0.#")+" КБ";return (n/1000000).ToString("0.#")+" МБ";
        }
        static void Explain(Panel panel,string title,string text) {panel.Children.Add(Text(title,19,Ink));panel.Children.Add(Text(text,13,Muted));}
        UIElement ProfilePanel(ProjectItem p) {
            var tabs=new TabControl();var hosts=new List<StackPanel>();
            string[] names={"Материалы","Отбор","Состав","Запуск","Папки","Реестр","Процессы","Диагностика","Все параметры","Сборка","Данные","Журналы"};
            for(int i=0;i<names.Length;i++){var host=new StackPanel {Margin=new Thickness(8)};hosts.Add(host);tabs.Items.Add(new TabItem {Header=names[i],Content=host});}
            hosts[0].Children.Add(MaterialsWorkbench(p));
            var output=(StackPanel)BuildsPanel(p);hosts[9].Children.Add(output);
            if(p.portable==null||!p.portable.available||p.conflict||p.lab_paths.Count!=1) {
                hosts[1].Children.Add(Text("Для отбора пока требуется подключённая портативка и её рабочие ресурсы. Независимые источники из Lab ещё не подключены.",12,Muted));
                if(p.portable!=null&&p.portable.available){hosts[2].Children.Add(PortableFilesPanel(p));hosts[8].Children.Add(PortableSettingsPanel(p));hosts[10].Children.Add(PortableDataPanel(p,false));hosts[11].Children.Add(PortableDataPanel(p,true));}
                else foreach(int i in new[]{2,8,10,11})hosts[i].Children.Add(Text("Подключите портативку с тем же ID на вкладке «Сборка».",12,Muted));
                for(int i=3;i<=7;i++){((TabItem)tabs.Items[i]).IsEnabled=false;((TabItem)tabs.Items[i]).ToolTip="Сначала подключите портативку и импортируйте рабочую копию.";}
                SetProjectTabs(tabs);return tabs;
            }
            string bundle=p.portable.path,rev=null,previewId=null,recoveryId=null;bool imported=false,filling=false,editorOpened=false;
            SettingsFields form=null;
            var note=Text("Читаю рабочие ресурсы портативки…",12,Muted);AutomationProperties.SetAutomationId(note,"profile.status");
            var actions=new WrapPanel();output.Children.Insert(0,actions);output.Children.Insert(1,note);
            var changes=Table(true);changes.Columns.Add(Column("Действие","Kind",1));changes.Columns.Add(Column("Файл","Path",3));changes.Visibility=Visibility.Collapsed;AutomationProperties.SetAutomationId(changes,"profile.changes");output.Children.Insert(2,changes);
            var diff=Value("");diff.FontFamily=new FontFamily("Segoe UI");diff.Visibility=Visibility.Collapsed;diff.MaxHeight=100;diff.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;output.Children.Insert(3,diff);
            diff.TextChanged+=(s,e)=>{diff.Visibility=String.IsNullOrEmpty(diff.Text)?Visibility.Collapsed:Visibility.Visible;if(String.IsNullOrEmpty(diff.Text)){changes.ItemsSource=null;changes.Visibility=Visibility.Collapsed;}};
            var extraActions=new WrapPanel();var extra=new Expander {Header="Рабочая копия и восстановление",Content=extraActions,Margin=new Thickness(0,8,0,8)};AutomationProperties.SetAutomationId(extra,"profile.extra");output.Children.Insert(4,extra);
            output.Children.Insert(5,Text("Применение обновляет настройки текущей портативки. Новая сборка учитывает отбор ресурсов и создаёт комплект со свежими пользовательскими данными.",12,Muted));
            var buildActions=new WrapPanel();output.Children.Insert(6,buildActions);
            var savebar=new WrapPanel();AutomationProperties.SetAutomationId(savebar,"profile.save-actions");
            Action placeSave=()=>{var old=savebar.Parent as Panel;if(old!=null)old.Children.Remove(savebar);if(tabs.SelectedIndex>=3&&tabs.SelectedIndex<=7)hosts[tabs.SelectedIndex].Children.Insert(0,savebar);};
            tabs.SelectionChanged+=(sender,args)=>{if(args.Source==tabs)placeSave();};
            Button save=null,prepare=null,publish=null,recovery=null;
            Action buttons=()=>{if(save==null)return;save.IsEnabled=!busy&&imported&&dirty&&recoveryId==null;prepare.IsEnabled=!busy&&imported&&!dirty&&recoveryId==null;publish.IsEnabled=!busy&&previewId!=null&&!dirty&&recoveryId==null;recovery.IsEnabled=!busy&&recoveryId!=null;recovery.Visibility=recoveryId==null?Visibility.Collapsed:Visibility.Visible;};
            Action invalidate=()=>{previewId=null;diff.Text="";buttons();};
            Action changed=()=>{if(filling||!imported)return;dirty=true;search.IsEnabled=false;note.Text="Есть изменения настроек. Сохраните их, затем подготовьте применение.";invalidate();};
            Action<string> openSource=file=>{if(dirty)throw new InvalidOperationException("Сначала сохраните изменения формы.");if(busy)return;Process.Start(SourceEditorStart(file));editorOpened=true;};
            Action<Dictionary<string,object>> present=info=>{
                filling=true;imported=Convert.ToBoolean(info["imported"]);form=null;recoveryId=null;
                foreach(int i in new[]{1,2,3,4,5,6,7,8,10,11})hosts[i].Children.Clear();for(int i=3;i<=7;i++)((TabItem)tabs.Items[i]).IsEnabled=false;buildActions.Children.Clear();
                hosts[2].Children.Add(Text("Состав портативки",14,Ink));
                hosts[2].Children.Add(Text("Рабочий реестр и правила путей редактируются здесь. Изменения попадут в комплект после сборки или применения.",12,Muted));
                hosts[8].Children.Add(Text("Полные настройки портативки",14,Ink));
                hosts[10].Children.Add(PortableDataPanel(p,false));hosts[11].Children.Add(PortableDataPanel(p,true));
                if(imported) {
                    rev=S(info,"revision");if(info.ContainsKey("recovery"))foreach(object id in Items(info["recovery"])){recoveryId=Convert.ToString(id);break;}
                    var sourceRows=new List<InventoryRow>();string sourceRoot=Path.GetFullPath(Path.Combine(p.lab_paths[0],"profile"))+Path.DirectorySeparatorChar;
                    foreach(object value in Items(info["files"])) {
                        string relative=Convert.ToString(value),file=Path.GetFullPath(Path.Combine(sourceRoot,relative.Replace('/',Path.DirectorySeparatorChar)));
                        if(!file.StartsWith(sourceRoot,StringComparison.OrdinalIgnoreCase))throw new IOException("Исходный путь вне рабочего профиля.");
                        sourceRows.Add(new InventoryRow {Kind=relative=="ntbox.toml"?"Полные настройки":relative.EndsWith(".reg",StringComparison.OrdinalIgnoreCase)?"Виртуальный реестр":"Правила путей в значениях",Path=relative,Detail=File.Exists(file)?Size(new FileInfo(file).Length):"Отсутствует",SourceFile=File.Exists(file)?file:null});
                    }
                    hosts[2].Children.Add(SourcesTable(sourceRows.Where(r=>r.Path!="ntbox.toml"),openSource));
                    hosts[8].Children.Add(Text("Здесь редактируется рабочая копия. «Сохранить» сохраняет правки, «Сборка → Предпросмотр → Применить» обновляет портативку. Пользовательские данные остаются в комплекте.",12,Muted));
                    if(info.ContainsKey("settings")) {
                        form=new SettingsFields((Dictionary<string,object>)info["settings"],changed);
                        for(int i=0;i<form.Sections.Count;i++){hosts[i+3].Children.Add(form.Sections[i]);((TabItem)tabs.Items[i+3]).IsEnabled=true;}
                        hosts[1].Children.Add(CompositionPanel(p,()=>bundle,invalidate,buttons,buildActions));
                        note.Text=Convert.ToBoolean(info["drift"])?"Портативка изменилась. Перед применением перечитайте её рабочую копию с резервным сохранением прежних правок.":"Рабочая копия готова. Предпросмотр покажет изменения перед применением.";
                    }else{hosts[8].Children.Add(Text(S(info,"validation_error"),12,Brushes.Firebrick));hosts[1].Children.Add(Text("Исправьте полный TOML на вкладке «Все параметры», затем перечитайте рабочую копию.",12,Muted));}
                    hosts[8].Children.Add(SourcesTable(sourceRows.Where(r=>r.Path=="ntbox.toml"),openSource));
                }else {
                    rev=null;note.Text="Рабочая копия ещё не создана. Нажмите «Импорт» ниже: настройки и реестр будут прочитаны из подключённой портативки.";
                    hosts[8].Children.Add(Text(note.Text,12,Muted));hosts[1].Children.Add(Text(note.Text,12,Muted));
                }
                hosts[2].Children.Add(new Expander {Header="Все действующие файлы комплекта",Content=PortableFilesPanel(p),IsExpanded=true});
                hosts[8].Children.Add(PortableSettingsPanel(p));
                extra.IsExpanded=!imported||recoveryId!=null;if(recoveryId!=null)note.Text="Незавершённое применение: сначала восстановите файлы из резервной копии.";
                dirty=false;search.IsEnabled=true;filling=false;ApplyRole();placeSave();buttons();
            };
            Func<string,Dictionary<string,string>,Task<Dictionary<string,object>>> invoke=async(operation,options)=>{
                if(busy)return null;busy=true;list.IsEnabled=false;roles.IsEnabled=false;tabs.IsEnabled=false;foreach(var c in controls)c.IsEnabled=false;footer.Text="Портативка: "+operation+"…";
                try{var result=await Task.Run(()=>WorkingProfile.Run(operation,p.lab_paths[0],bundle,options));footer.Text="Операция завершена";return result;}
                catch(Exception error){note.Text=error.Message;footer.Text=error.Message;if(operation!="status")Error(error);return null;}
                finally{busy=false;list.IsEnabled=true;roles.IsEnabled=true;tabs.IsEnabled=true;foreach(var c in controls)c.IsEnabled=true;buttons();}
            };
            Func<Task> reload=async()=>{var result=await invoke("status",new Dictionary<string,string>());if(result!=null)present(result);};
            refreshAfterEditor=async()=>{if(editorOpened&&!dirty&&!busy){invalidate();await reload();}};
            var reread=Button("Перечитать",async()=>{if(dirty)throw new InvalidOperationException("Сначала сохраните изменения формы.");invalidate();await reload();});AutomationProperties.SetAutomationId(reread,"profile.reload");extraActions.Children.Add(reread);
            extraActions.Children.Add(Button("Импорт",async()=>{
                if(dirty)throw new InvalidOperationException("Сначала сохраните изменения формы.");var options=new Dictionary<string,string>();
                if(imported){if(MessageBox.Show(Window,"Заново прочитать рабочую копию из портативки? Прежняя будет сохранена в Lab/backups.","Рабочая копия",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;options["--revision"]=rev;}
                var info=await invoke("import",options);if(info!=null){invalidate();present(info);}
            }));
            save=Button("Сохранить настройки",async()=>{
                if(form==null)return;string temporary=Path.Combine(p.lab_paths[0],".editor-"+Guid.NewGuid().ToString("N")+".json");
                try{File.WriteAllText(temporary,Catalog.Json().Serialize(form.Collect()),new UTF8Encoding(false));var info=await invoke("settings",new Dictionary<string,string>{{"--input",temporary},{"--revision",rev}});if(info!=null){invalidate();present(info);}}
                catch(Exception error){Error(error);}finally{if(File.Exists(temporary))File.Delete(temporary);}
            });AutomationProperties.SetAutomationId(save,"profile.save");savebar.Children.Add(save);
            prepare=Button("Предпросмотр",async()=>{
                var result=await invoke("preview",new Dictionary<string,string>());if(result==null)return;previewId=S(result,"preview_id");
                var rows=new List<InventoryRow>();foreach(Dictionary<string,object> change in Items(result["changes"]))rows.Add(new InventoryRow {Kind=change["before"]==null?"Добавить":change["after"]==null?"Удалить":"Обновить",Path=S(change,"path")});changes.ItemsSource=rows;changes.Visibility=Visibility.Visible;diff.Text="Изменений: "+rows.Count+". Применение сохранит резервную копию и пользовательские данные.";buttons();
            });AutomationProperties.SetAutomationId(prepare,"profile.preview");actions.Children.Add(prepare);
            publish=Button("Применить",async()=>{if(MessageBox.Show(Window,"Применить показанные изменения к портативке? Приложение должно быть закрыто; резервная копия сохранится в Lab.","Портативка",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;var result=await invoke("apply",new Dictionary<string,string>{{"--preview-id",previewId}});if(result!=null){invalidate();present((Dictionary<string,object>)result["profile"]);diff.Text="Применено. Резервная копия: "+S(result,"backup");}});actions.Children.Add(publish);
            recovery=Button("Восстановить",async()=>{var result=await invoke("recover",new Dictionary<string,string>{{"--preview-id",recoveryId}});if(result!=null){invalidate();present((Dictionary<string,object>)result["profile"]);}});actions.Children.Add(recovery);
            SetProjectTabs(tabs);buttons();Window.Dispatcher.BeginInvoke(new Action(async()=>await reload()));return tabs;
        }
    }
}
