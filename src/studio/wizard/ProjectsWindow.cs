using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Automation;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using System.Windows.Markup;
using NTBox.Projects;
using Forms=System.Windows.Forms;

[assembly: AssemblyTitle("NTBox Studio exp 2.0.0")]
[assembly: AssemblyVersion("2.0.0.0")]

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        public readonly Window Window;
        Catalog catalog;
        CatalogResult snapshot;
        ProjectItem selected;
        readonly ListBox list=new ListBox {BorderThickness=new Thickness(0),Background=Brushes.Transparent,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        readonly TextBox search=new TextBox {Margin=new Thickness(18,10,18,14),Padding=new Thickness(8,5,8,5),ToolTip="Поиск по названию или ID проекта"};
        readonly StackPanel page=new StackPanel {Margin=new Thickness(14,12,14,12)};
        readonly TextBlock footer=new TextBlock {TextWrapping=TextWrapping.Wrap,Margin=new Thickness(12,5,12,5)};
        readonly List<Button> controls=new List<Button>();
        bool busy,dirty,restoringSelection;
        int sidebarControls;
        Func<Task> refreshAfterEditor;
        readonly string initialProject;
        readonly string settingsFile;
        readonly DispatcherTimer timer=new DispatcherTimer {Interval=TimeSpan.FromSeconds(4)};
        static readonly Brush Ink=new SolidColorBrush(Color.FromRgb(28,38,55)),Muted=new SolidColorBrush(Color.FromRgb(102,116,135)),Accent=new SolidColorBrush(Color.FromRgb(45,109,221));
        static readonly ControlTemplate ProjectListTemplate=(ControlTemplate)XamlReader.Parse(@"<ControlTemplate xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='ListBox'>
          <Border Background='{TemplateBinding Background}' BorderThickness='0'><ScrollViewer Focusable='False' Background='Transparent' Padding='0' CanContentScroll='True' HorizontalScrollBarVisibility='Disabled' VerticalScrollBarVisibility='Auto'><ItemsPresenter/></ScrollViewer></Border>
        </ControlTemplate>");
        static readonly Style ProjectItemStyle=(Style)XamlReader.Parse(@"<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='ListBoxItem'>
          <Setter Property='FocusVisualStyle' Value='{x:Null}' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'/>
          <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='ListBoxItem'><Border x:Name='Frame' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Background='{TemplateBinding Background}' CornerRadius='3' Padding='{TemplateBinding Padding}'><ContentPresenter HorizontalAlignment='{TemplateBinding HorizontalContentAlignment}'/></Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='Frame' Property='Background' Value='#ECEFF3'/></Trigger>
            <Trigger Property='IsSelected' Value='True'><Setter TargetName='Frame' Property='Background' Value='#E4ECF8'/></Trigger>
          </ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter>
        </Style>");
        static readonly Style ButtonStyle=(Style)XamlReader.Parse(@"<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='Button'>
          <Setter Property='Background' Value='White'/><Setter Property='Foreground' Value='#1C2637'/><Setter Property='BorderBrush' Value='#DCE1E6'/><Setter Property='BorderThickness' Value='1'/>
          <Setter Property='HorizontalAlignment' Value='Left'/>
          <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'><Border x:Name='Frame' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Background='{TemplateBinding Background}' BorderBrush='{TemplateBinding BorderBrush}' BorderThickness='{TemplateBinding BorderThickness}' CornerRadius='3' Padding='{TemplateBinding Padding}'><ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/></Border>
          <ControlTemplate.Triggers><Trigger Property='IsMouseOver' Value='True'><Setter TargetName='Frame' Property='BorderBrush' Value='#94A6BC'/></Trigger><Trigger Property='IsEnabled' Value='False'><Setter Property='Opacity' Value='0.5'/></Trigger></ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter>
        </Style>");
        static TextBlock Text(string value,double size,Brush color) {return new TextBlock {Text=value,FontSize=size>=19?size-3:Math.Max(10.5,size-1),Foreground=color,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,0,0,3)};}
        static Border Card(UIElement child) {return new Border {Child=child,Background=Brushes.White,Padding=new Thickness(12),CornerRadius=new CornerRadius(5),Margin=new Thickness(0,0,0,10),BorderBrush=new SolidColorBrush(Color.FromRgb(223,230,239)),BorderThickness=new Thickness(1)};}
        static TextBox Value(string value) {return new TextBox {Text=value??"",IsReadOnly=true,TextWrapping=TextWrapping.Wrap,AcceptsReturn=true,BorderThickness=new Thickness(0),Background=Brushes.Transparent,Foreground=Ink,FontFamily=new FontFamily("Consolas"),FontSize=11,Margin=new Thickness(0,0,0,6),Padding=new Thickness(0)};}
        Button Button(string label,Action action) {
            var b=new Button {Content=label,Style=ButtonStyle,Padding=new Thickness(8,3,8,3),Margin=new Thickness(0,0,5,4),Cursor=System.Windows.Input.Cursors.Hand,MinHeight=24};
            b.Click+=(s,e)=>{try{action();}catch(Exception error){Error(error);}};controls.Add(b);return b;
        }
        public ProjectsWindow(Catalog service,string projectId=null,string preferencesFile=null) {
            catalog=service;initialProject=projectId;settingsFile=preferencesFile??WorkspaceSettings.FilePath(null);
            list.Background=new SolidColorBrush(Color.FromRgb(247,248,250));list.Template=ProjectListTemplate;list.ItemContainerStyle=ProjectItemStyle;
            Window=new Window {Title="NTBox Studio exp 2.0.0 — проекты",Width=1000,Height=660,MinWidth=840,MinHeight=540,WindowStartupLocation=WindowStartupLocation.CenterScreen,FontFamily=new FontFamily("Segoe UI"),FontSize=12,Background=new SolidColorBrush(Color.FromRgb(255,255,255))};
            var shell=new Grid {Background=Window.Background};shell.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(180)});shell.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(132)});shell.ColumnDefinitions.Add(new ColumnDefinition());shell.RowDefinitions.Add(new RowDefinition());shell.RowDefinitions.Add(new RowDefinition {Height=GridLength.Auto});Window.Content=shell;ApplyLightStyles(Window);
            var sidebar=new Grid {Background=new SolidColorBrush(Color.FromRgb(247,248,250))};
            foreach(var h in new[]{GridLength.Auto,GridLength.Auto,GridLength.Auto,new GridLength(1,GridUnitType.Star),GridLength.Auto})sidebar.RowDefinitions.Add(new RowDefinition {Height=h});
            var brand=new StackPanel {Margin=new Thickness(12,12,10,5)};brand.Children.Add(Text("NTBox Studio",18,Ink));sidebar.Children.Add(brand);
            var create=Button("＋  Новый проект",Create);create.Margin=new Thickness(12,5,12,0);create.HorizontalAlignment=HorizontalAlignment.Stretch;create.Background=Brushes.Transparent;create.Foreground=Ink;create.BorderThickness=new Thickness(0);var newProjects=new StackPanel();newProjects.Children.Add(create);var fromPortable=Button("Из портативки…",FromPortable);fromPortable.Margin=new Thickness(12,0,12,0);fromPortable.HorizontalAlignment=HorizontalAlignment.Stretch;fromPortable.ToolTip="Создать или открыть проект с существующим ID выбранной портативки. Файлы портативки не меняются.";System.Windows.Automation.AutomationProperties.SetAutomationId(fromPortable,"project.from-portable");newProjects.Children.Add(fromPortable);Grid.SetRow(newProjects,1);sidebar.Children.Add(newProjects);
            var find=new StackPanel {Margin=new Thickness(12,8,12,8)};search.Margin=new Thickness(0);find.Children.Add(search);Grid.SetRow(find,2);sidebar.Children.Add(find);search.TextChanged+=(s,e)=>Filter();Grid.SetRow(list,3);sidebar.Children.Add(list);list.SelectionChanged+=(s,e)=>Select();
            var bottom=new StackPanel {Margin=new Thickness(12,8,6,12)};var refresh=Button("Обновить",()=>{var task=Refresh(null);Observe(task);});refresh.ToolTip="Заново найти проекты и связанные портативки.";bottom.Children.Add(refresh);var settings=Button("Настройки",ShowSettings);settings.ToolTip="Пути к лаборатории и готовым портативкам.";System.Windows.Automation.AutomationProperties.SetAutomationId(settings,"studio.settings");bottom.Children.Add(settings);Grid.SetRow(bottom,4);sidebar.Children.Add(bottom);shell.Children.Add(sidebar);
            var rolePanel=RolePanel();Grid.SetColumn(rolePanel,1);shell.Children.Add(rolePanel);
            sidebarControls=controls.Count;
            var scroll=new ScrollViewer {Content=page,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};Grid.SetColumn(scroll,2);shell.Children.Add(scroll);
            var status=new Border {Background=Brushes.White,Child=footer,BorderBrush=new SolidColorBrush(Color.FromRgb(220,226,235)),BorderThickness=new Thickness(0,1,0,0)};Grid.SetRow(status,1);Grid.SetColumnSpan(status,3);shell.Children.Add(status);
            Window.Loaded+=async(s,e)=>await Refresh(null);
            Window.Activated+=async(s,e)=>{var reload=refreshAfterEditor;await Task.Delay(100);if(!busy&&!dirty&&reload!=null&&reload==refreshAfterEditor)await reload();};
            timer.Tick+=async(s,e)=>{
                if(busy||dirty||!Window.IsActive)return;
                try {var data=await Task.Run(()=>catalog.Scan());if(snapshot==null||Catalog.Json().Serialize(data)!=Catalog.Json().Serialize(snapshot))await Refresh(null);}catch(Exception error){footer.Text=error.Message;}
            };
            Window.Closing+=(s,e)=>{if(busy){e.Cancel=true;return;}if(dirty&&MessageBox.Show(Window,"Закрыть без сохранения текста?","Профиль",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)e.Cancel=true;};
            Window.Loaded+=(s,e)=>timer.Start();Window.Closed+=(s,e)=>timer.Stop();
        }
        static async void Observe(Task task) {await task;}
        void Error(Exception error) {footer.Text=error.Message;MessageBox.Show(Window,error.Message,"NTBox Studio",MessageBoxButton.OK,MessageBoxImage.Information);}
        public async Task Refresh(string id) {
            if(busy||dirty)return;busy=true;roles.IsEnabled=false;foreach(var b in controls)b.IsEnabled=false;footer.Text="Обновляю список проектов…";
            try {snapshot=await Task.Run(()=>catalog.Scan());selected=snapshot.projects.FirstOrDefault(p=>p.project_id==(id??(selected==null?initialProject:selected.project_id)));Filter();footer.Text=snapshot.projects.Count+" проектов · "+snapshot.issues.Count+" замечаний";}
            catch(Exception error){Error(error);}
            finally {busy=false;roles.IsEnabled=true;foreach(var b in controls)b.IsEnabled=true;}
        }
        void Filter() {
            if(snapshot==null)return;string id=selected==null?null:selected.project_id,query=search.Text.Trim();list.Items.Clear();
            foreach(var p in snapshot.projects.Where(p=>query.Length==0||p.name.IndexOf(query,StringComparison.CurrentCultureIgnoreCase)>=0||p.project_id.IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0)) {
                var block=new StackPanel {Margin=new Thickness(7,4,5,4)};block.Children.Add(Text(p.name,13,Ink));block.Children.Add(Text(p.status,11,p.conflict?Brushes.Firebrick:Muted));
                if(p.connection_required)block.Children.Add(Text("Выберите одну портативку",11,Muted));
                var row=new ListBoxItem {Content=block,Tag=p,Margin=new Thickness(6,1,6,1),Padding=new Thickness(0),Background=Brushes.Transparent,BorderThickness=new Thickness(0)};list.Items.Add(row);if(p.project_id==id)list.SelectedItem=row;
            }
            if(list.SelectedItem==null&&list.Items.Count>0)list.SelectedIndex=0;
            if(list.Items.Count==0) {selected=null;projectTabs=null;page.Children.Clear();Welcome();}
        }

        void Select() {
            var row=list.SelectedItem as ListBoxItem;if(row==null||restoringSelection)return;
            if(dirty) {
                if(MessageBox.Show(Window,"Отбросить несохранённый текст и переключить проект?", "Профиль",MessageBoxButton.YesNo)!=MessageBoxResult.Yes) {
                    restoringSelection=true;list.SelectedItem=list.Items.Cast<ListBoxItem>().FirstOrDefault(x=>x.Tag==selected);restoringSelection=false;return;
                }
                dirty=false;search.IsEnabled=true;
            }
            selected=row.Tag as ProjectItem;refreshAfterEditor=null;projectTabs=null;page.Children.Clear();
            if(controls.Count>sidebarControls)controls.RemoveRange(sidebarControls,controls.Count-sidebarControls);
            if(selected==null) {Welcome();return;}
            var p=selected;
            page.Children.Add(ProfilePanel(p));Issues();
        }
        static void Preview(Panel body,string path) {
            body.Children.Add(Value(path));try {var info=new FileInfo(path);if(info.Length>128*1024){body.Children.Add(Text("Файл больше 128 КБ. Откройте его из папки проекта.",13,Muted));return;}
                var text=Value(File.ReadAllText(path,Encoding.UTF8));text.MaxHeight=260;text.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;text.FontSize=12;body.Children.Add(text);
            }catch(Exception e){body.Children.Add(Text(e.Message,13,Brushes.Firebrick));}
        }
        UIElement BuildsPanel(ProjectItem p) {
            var body=new StackPanel {Margin=new Thickness(10)};var toolbar=new WrapPanel();
            if(p.lab_paths.Count==1){toolbar.Children.Add(Button("Подключить портативку…",()=>Connect(p,null)));toolbar.Children.Add(Button("Открыть Lab",()=>Open(p.lab_paths[0])));}
            if(p.lab_paths.Count==0)toolbar.Children.Add(Button("Восстановить связь с Lab",()=>Run(()=>catalog.Restore(p.project_id),p.project_id)));
            body.Children.Add(toolbar);
            var location=p.portable;
            if(location==null)body.Children.Add(Text(p.connection_required?"Найдено несколько копий с этим ID. Подключите нужную папку явно.":"Портативка пока не подключена.",12,Muted));
            else {
                var path=Value(location.path);AutomationProperties.SetAutomationId(path,"portable.path");body.Children.Add(path);
                body.Children.Add(Text(location.available?"Подключена · ID совпадает":"Подключённая папка недоступна. Укажите новое расположение.",12,Muted));
                if(location.available)body.Children.Add(Button("Открыть папку портативки",()=>Open(location.path)));
            }
            body.Children.Add(Text("Подключение другой папки с тем же ID заменяет связь. Содержимое прежней папки сохраняется.",12,Muted));
            var ids=new StackPanel();ids.Children.Add(Value("Project ID: "+p.project_id));if(location!=null)ids.Children.Add(Value("Build ID: "+location.build_id));
            body.Children.Add(new Expander {Header="Идентификаторы",Content=ids,Margin=new Thickness(0,8,0,0)});return body;
        }
        void Welcome() {
            page.Children.Add(Text("Ваши проекты",30,Ink));
            page.Children.Add(Text("Создайте проект кнопкой слева. Готовые сборки с ID автоматически появятся из папки Portables.",15,Muted));
            Issues();
        }
        void Issues() {if(snapshot.issues.Count>0){var text=Value(String.Join("\n\n",snapshot.issues));page.Children.Add(new Expander {Header="Замечания обнаружения: "+snapshot.issues.Count,Content=text,IsExpanded=true});}}
        void Create() {string name=Ask("Новый проект","Название программы");if(name!=null)Run(()=>catalog.Create(name),null);}
        async void Run(Func<object> action,string id) {
            if(busy)return;busy=true;foreach(var b in controls)b.IsEnabled=false;footer.Text="Сохраняю связь проекта…";
            try {
                object result=await Task.Run(action);string folder=result as string;
                if(id==null&&folder!=null&&File.Exists(Path.Combine(folder,"project.json")))id=Catalog.ReadRecord(Path.Combine(folder,"project.json"),false).project_id;
            }catch(Exception error){Error(error);}finally {busy=false;roles.IsEnabled=true;foreach(var b in controls)b.IsEnabled=true;}
            await Refresh(id);
        }
        void FromPortable() {
            if(busy)return;if(dirty){MessageBox.Show(Window,"Сначала сохраните изменения текущего проекта.","Проект из портативки");return;}
            string path=ChooseFolder("Выберите готовую портативку NTBox. Её Project ID будет использован для проекта Lab.");if(path==null)return;
            Run(()=>catalog.FromPortable(path),null);
        }
        void Connect(ProjectItem p,string known) {
            if(busy)return;if(dirty){MessageBox.Show(Window,"Сначала сохраните изменения рабочего профиля.","Подключение портативки");return;}
            string path=known??ChooseFolder("Выберите папку готовой портативки");if(path==null)return;
            Run(()=>catalog.Connect(p.project_id,path),p.project_id);
        }
        static void Open(string path) {if(!Directory.Exists(path))throw new DirectoryNotFoundException(path);Process.Start(new ProcessStartInfo("explorer.exe","\""+path.TrimEnd(Path.DirectorySeparatorChar)+"\"") {UseShellExecute=true});}
        string ChooseFolder(string title) {using(var d=new Forms.FolderBrowserDialog {Description=title,ShowNewFolderButton=false})return d.ShowDialog()==Forms.DialogResult.OK?d.SelectedPath:null;}
        void ShowSettings() {
            if(busy)return;
            if(dirty){MessageBox.Show(Window,"Сначала сохраните изменения текущего проекта.","Настройки");return;}
            var dialog=new Window {Title="Настройки NTBox Studio",Width=620,MinWidth=500,SizeToContent=SizeToContent.Height,ResizeMode=ResizeMode.CanResize,ShowInTaskbar=false,Owner=Window,WindowStartupLocation=WindowStartupLocation.CenterOwner,FontFamily=Window.FontFamily,FontSize=12,Background=Brushes.White};
            System.Windows.Automation.AutomationProperties.SetAutomationId(dialog,"studio.settings.window");ApplyLightStyles(dialog);
            var panel=new StackPanel {Margin=new Thickness(18)};dialog.Content=panel;
            panel.Children.Add(Text("Папки Studio",18,Ink));
            var fields=new List<TextBox>();
            string[] labels={"Лаборатория · Lab","Готовые портативки · Portables"},values={catalog.Lab,catalog.Portables},ids={"settings.lab","settings.portables"};
            for(int i=0;i<labels.Length;i++) {
                panel.Children.Add(Text(labels[i],12,Muted));
                var row=new DockPanel {Margin=new Thickness(0,0,0,12)};
                var box=new TextBox {Text=values[i],Padding=new Thickness(5,3,5,3),MinHeight=25};System.Windows.Automation.AutomationProperties.SetAutomationId(box,ids[i]);fields.Add(box);
                var browse=new Button {Content="Обзор…",Style=ButtonStyle,Padding=new Thickness(8,3,8,3),Margin=new Thickness(6,0,0,0)};DockPanel.SetDock(browse,Dock.Right);row.Children.Add(browse);row.Children.Add(box);
                string title=labels[i];browse.Click+=(s,e)=>{using(var picker=new Forms.FolderBrowserDialog {Description=title,SelectedPath=Directory.Exists(box.Text)?box.Text:"",ShowNewFolderButton=true})if(picker.ShowDialog()==Forms.DialogResult.OK)box.Text=picker.SelectedPath;};panel.Children.Add(row);
            }
            panel.Children.Add(Text("Меняется место поиска проектов и портативок. Существующие файлы не перемещаются.",12,Muted));
            var error=Text("",12,Brushes.Firebrick);System.Windows.Automation.AutomationProperties.SetAutomationId(error,"settings.error");panel.Children.Add(error);
            var actions=new WrapPanel {HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,8,0,0)};panel.Children.Add(actions);
            var cancel=new Button {Content="Отмена",IsCancel=true,Style=ButtonStyle,Padding=new Thickness(10,4,10,4),Margin=new Thickness(0,0,6,0)};System.Windows.Automation.AutomationProperties.SetAutomationId(cancel,"settings.cancel");cancel.Click+=(s,e)=>dialog.DialogResult=false;actions.Children.Add(cancel);
            var apply=new Button {Content="Сохранить",IsDefault=true,Style=ButtonStyle,Padding=new Thickness(10,4,10,4)};System.Windows.Automation.AutomationProperties.SetAutomationId(apply,"settings.save");actions.Children.Add(apply);
            Catalog replacement=null;
            apply.Click+=(s,e)=>{try{replacement=WorkspaceSettings.Save(settingsFile,fields[0].Text.Trim(),fields[1].Text.Trim());dialog.DialogResult=true;}catch(Exception failure){error.Text=failure.Message;}};
            if(dialog.ShowDialog()!=true)return;
            catalog=replacement;selected=null;snapshot=null;refreshAfterEditor=null;search.Text="";page.Children.Clear();Observe(Refresh(null));
        }
        string Ask(string title,string initial) {
            var dialog=new Window {Title=title,Width=460,SizeToContent=SizeToContent.Height,ResizeMode=ResizeMode.NoResize,Owner=Window,WindowStartupLocation=WindowStartupLocation.CenterOwner};
            var panel=new StackPanel {Margin=new Thickness(24)};panel.Children.Add(Text(title,20,Ink));var input=new TextBox {Text=initial,Padding=new Thickness(9),Margin=new Thickness(0,8,0,18)};panel.Children.Add(input);
            var ok=new Button {Content="Создать",IsDefault=true,Padding=new Thickness(14,8,14,8),HorizontalAlignment=HorizontalAlignment.Right};ok.Click+=(s,e)=>{if(!String.IsNullOrWhiteSpace(input.Text))dialog.DialogResult=true;};panel.Children.Add(ok);dialog.Content=panel;dialog.Loaded+=(s,e)=>{input.Focus();input.SelectAll();};return dialog.ShowDialog()==true?input.Text:null;
        }
        public void Render(string path) {
            Window.UpdateLayout();var surface=(FrameworkElement)Window.Content;var bitmap=new RenderTargetBitmap((int)surface.ActualWidth,(int)surface.ActualHeight,96,96,PixelFormats.Pbgra32);bitmap.Render(surface);
            var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bitmap));using(var stream=new FileStream(path,FileMode.CreateNew))encoder.Save(stream);
        }
        public async Task RenderReady(string path) {
            try {while(busy)await Task.Delay(30);if(snapshot==null)await Refresh(null);await Task.Delay(150);while(busy)await Task.Delay(30);Render(path);Window.Close();}
            catch(Exception error) {Console.Error.WriteLine(error);Application.Current.Shutdown(1);}
        }
    }
    public static class Entry {
        [STAThread] public static int Main(string[] args) {
            try {
                if(args.Length>0&&args[0]=="--catalog") {object result=CatalogCommand.Run(args.Skip(1).ToArray());Console.WriteLine(Catalog.Json().Serialize(result));return 0;}
                string workspace=null,lab=null,ports=null,render=null,projectId=null;
                for(int i=0;i<args.Length;i++) {
                    if(i+1>=args.Length)throw new ArgumentException("Не хватает значения параметра.");string key=args[i],value=args[++i];
                    if(key=="--workspace")workspace=value;else if(key=="--lab")lab=value;else if(key=="--portables")ports=value;else if(key=="--render")render=value;else if(key=="--project-id")projectId=Guid.Parse(value).ToString("D");else throw new ArgumentException("Неизвестный параметр: "+key);
                }
                var defaults=Catalog.Default(workspace);var app=new Application();var view=new WizardWindow(new Catalog(lab??defaults.Lab,ports??defaults.Portables),projectId,WorkspaceSettings.FilePath(workspace));
                if(render!=null)view.Window.ContentRendered+=async(s,e)=>await view.RenderReady(render);
                app.Run(view.Window);return 0;
            }catch(Exception error) {
                if(args.Length>0&&args[0]=="--catalog")Console.WriteLine(Catalog.Json().Serialize(new {success=false,error=error.Message}));else MessageBox.Show(error.Message,"NTBox Studio exp 2.0.0");return 1;
            }
        }
    }
}
