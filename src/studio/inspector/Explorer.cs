using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Microsoft.Win32;
using NTBox.Inspection;
using NTBox.Studio;

[assembly: AssemblyTitle("NTBox Studio exp 1.0.0")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace NTBox.Experimental {
    public sealed class Explorer {
        public readonly Window Window;
        StackPanel body;
        readonly TabControl tabs=new TabControl();
        readonly StackPanel[] panels={new StackPanel(),new StackPanel(),new StackPanel()};
        readonly ScrollViewer[] scrolls={new ScrollViewer(),new ScrollViewer(),new ScrollViewer()};
        readonly TextBox location=Box("",false);
        readonly TextBlock status=Label("Выберите комплект для изучения.",13);
        readonly Button open=new Button(),refresh=new Button();
        InspectionInfo model;
        readonly HashSet<string> runtimePaths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool busy;
        static readonly Brush Ink=new SolidColorBrush(Color.FromRgb(31,44,63));
        static readonly Brush Muted=new SolidColorBrush(Color.FromRgb(91,109,130));
        static TextBlock Label(string text,double size) {return new TextBlock {Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap,Foreground=Ink,Margin=new Thickness(0,0,0,6)};}
        static TextBox Box(string text,bool multi) {
            return new TextBox {Text=text??"",IsReadOnly=true,AcceptsReturn=multi,TextWrapping=multi?TextWrapping.Wrap:TextWrapping.NoWrap,
                VerticalScrollBarVisibility=multi?ScrollBarVisibility.Auto:ScrollBarVisibility.Disabled,
                HorizontalScrollBarVisibility=multi?ScrollBarVisibility.Disabled:ScrollBarVisibility.Auto,
                FontFamily=new FontFamily("Consolas"),FontSize=13,Padding=new Thickness(9,7,9,7),
                BorderBrush=new SolidColorBrush(Color.FromRgb(210,219,229)),Background=Brushes.White,
                Foreground=Ink,Margin=new Thickness(0,0,0,8),MinHeight=34};
        }
        static Border Card(UIElement child) {return new Border {Child=child,Padding=new Thickness(20),Margin=new Thickness(0,0,0,16),Background=Brushes.White,BorderBrush=new SolidColorBrush(Color.FromRgb(220,227,235)),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(8)};}
        static void Field(Panel parent,string name,string value,bool multi,int height) {
            parent.Children.Add(Label(name,13));var box=Box(value,multi);if(height>0)box.Height=height;parent.Children.Add(box);
        }
        void Heading(string title,string hint) {body.Children.Add(Label(title,23));var label=Label(hint,13);label.Foreground=Muted;label.Margin=new Thickness(0,0,0,16);body.Children.Add(label);}
        public Explorer() {
            Window=new Window {Title="NTBox Studio exp 1.0.0 — все настройки и данные",Width=1160,Height=880,MinWidth=820,MinHeight=600,
                WindowStartupLocation=WindowStartupLocation.CenterScreen,Background=new SolidColorBrush(Color.FromRgb(242,245,249)),FontFamily=new FontFamily("Segoe UI"),FontSize=14};
            var grid=new Grid {Background=Window.Background};grid.RowDefinitions.Add(new RowDefinition {Height=GridLength.Auto});grid.RowDefinitions.Add(new RowDefinition());grid.RowDefinitions.Add(new RowDefinition {Height=GridLength.Auto});Window.Content=grid;
            var header=new StackPanel {Margin=new Thickness(24,18,24,14)};
            header.Children.Add(Label("NTBox Studio  /  exp 1.0.0",26));
            header.Children.Add(Label("Настройки, подготовленные ресурсы и накопленные данные разделены по вкладкам. Поля можно выделять и копировать. Рабочие файлы здесь не редактируются.",13));
            var row=new DockPanel();open.Content="Открыть комплект…";refresh.Content="Обновить";
            foreach(var button in new[]{open,refresh}){button.Padding=new Thickness(14,7,14,7);button.Margin=new Thickness(0,0,8,0);DockPanel.SetDock(button,Dock.Left);row.Children.Add(button);}
            location.Margin=new Thickness(0);row.Children.Add(location);header.Children.Add(row);grid.Children.Add(header);
            string[] titles={"Настройки бокса","Подготовленные ресурсы","Данные и журналы"};
            for(int i=0;i<titles.Length;i++) {
                panels[i].Margin=new Thickness(20,16,20,20);
                scrolls[i].Content=panels[i];scrolls[i].VerticalScrollBarVisibility=ScrollBarVisibility.Auto;scrolls[i].HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled;
                tabs.Items.Add(new TabItem {Header=titles[i],Content=scrolls[i],Padding=new Thickness(18,9,18,9)});
            }
            tabs.Margin=new Thickness(24,0,24,0);tabs.SelectedIndex=0;Grid.SetRow(tabs,1);grid.Children.Add(tabs);body=panels[0];
            var footer=new Border {Child=status,Padding=new Thickness(24,9,24,8),Background=Brushes.White};Grid.SetRow(footer,2);grid.Children.Add(footer);
            open.Click+=async(s,e)=>{
                var dialog=new OpenFileDialog {Filter="Комплект NTBox|ntbox.toml;Start.exe",Title="Выберите ntbox.toml или Start.exe",CheckFileExists=true};
                if(dialog.ShowDialog(Window)==true)await Load(Path.Combine(Path.GetDirectoryName(dialog.FileName),"ntbox.toml"));
            };
            refresh.Click+=async(s,e)=>{if(model!=null)await Load(model.Config);};
            Heading("Сначала выберите портативку","Можно открыть существующий ntbox.toml. Программа и её runtime при просмотре не запускаются.");
        }
        public async Task Load(string config) {
            if(busy)return;busy=true;open.IsEnabled=false;refresh.IsEnabled=false;status.Text="Читаю настройки и считаю файлы…";
            try {var data=await Task.Run(()=>Inspector.Read(config));Present(data);}
            catch(Exception error){status.Text="Не удалось открыть: "+error.Message;}
            finally{busy=false;open.IsEnabled=true;refresh.IsEnabled=true;}
        }
        public void Present(InspectionInfo data) {
            model=data;runtimePaths.Clear();
            foreach(var file in data.Files.Where(f=>f.Category=="Данные приложения и виртуальный реестр" || f.Category=="Журналы обращений" || f.Category=="Отчёты и история операций"))runtimePaths.Add(file.Path);
            location.Text=data.Root;foreach(var panel in panels)panel.Children.Clear();
            body=panels[0];
            Heading("Настройки бокса",data.Settings.Count+" полей: что запускает NTBox и какие правила применяет. Здесь нет cookie, кэша, журналов или настроек самого приложения.");
            body.Children.Add(Label("Источник: ntbox.toml. Настройки и планы "+(data.PlansMatch?"согласованы.":"не согласованы или план отсутствует.")+" Поля доступны для чтения и копирования.",13));
            foreach(var setting in data.Settings) {
                var panel=new StackPanel();panel.Children.Add(Label(setting.Key,17));
                panel.Children.Add(Label(setting.Meaning,13));panel.Children.Add(Label(setting.Type+" · "+setting.Origin,12));
                var value=Box(setting.Value,true);value.MinHeight=38;value.MaxHeight=150;panel.Children.Add(value);
                if(setting.Resolved.Length>0)Field(panel,"Фактический путь на этой машине",setting.Resolved,false,0);
                body.Children.Add(Card(panel));
            }
            var toml=data.Sources.FirstOrDefault(p=>p.Path.Equals("ntbox.toml",StringComparison.OrdinalIgnoreCase));
            if(toml!=null)SourceCard(toml);
            body=panels[1];
            Heading("Подготовленные ресурсы","То, что было собрано для запуска: исходный реестр, правила путей, бинарные планы и файлы программы. Это не данные, накопленные программой во время работы.");
            foreach(var preview in data.Sources.Where(p=>!p.Path.Equals("ntbox.toml",StringComparison.OrdinalIgnoreCase) && !IsRuntimeData(data,p.Path)))SourceCard(preview);
            FileBrowser(data,data.Files.Where(f=>!IsRuntimeData(data,f.Path)).ToList());
            body=panels[2];
            Heading("Данные и журналы","То, что появилось или менялось во время работы: данные приложения, сохранённые записи реестра, журналы и история операций. Они не являются настройками бокса.");
            var summary=new StackPanel();
            foreach(var group in data.Files.Where(f=>IsRuntimeData(data,f.Path)).GroupBy(f=>f.Category))Field(summary,group.Key,group.Count()+" файлов     "+Inspector.Size(group.Sum(f=>f.Bytes)),false,0);
            summary.Children.Add(Label("Настройки и план запуска: "+(data.PlansMatch?"хеши согласованы":"не согласованы или план отсутствует")+". Это не проверка работоспособности самой программы.",13));
            summary.Children.Add(Label(data.InventoryComplete?"Обход файлов завершён. Запущенное приложение может менять файлы во время подсчёта; это не атомарный снимок.":"Подсчёт неполный: некоторые пути пропущены. Причины перечислены ниже.",13));
            body.Children.Add(Card(summary));

            foreach(var preview in data.Sources.Where(p=>IsRuntimeData(data,p.Path)))SourceCard(preview);
            FileBrowser(data,data.Files.Where(f=>IsRuntimeData(data,f.Path)).ToList());
            var notes=new StackPanel();
            Field(notes,"Пропущенные пути и ошибки просмотра",string.Join(Environment.NewLine,data.Issues.Concat(data.Sources.Where(p=>p.Status!="Прочитано").Select(p=>p.Path+": "+p.Status+" — "+p.Text)).ToArray()),true,120);body.Children.Add(Card(notes));
            status.Text="Весь комплект: "+data.Files.Count+" файлов, "+Inspector.Size(data.Bytes)+". Настроек бокса: "+data.Settings.Count+". Только просмотр.";
            tabs.SelectedIndex=0;foreach(var viewer in scrolls)viewer.ScrollToTop();body=panels[0];
        }
        bool IsRuntimeData(InspectionInfo data,string path) {return runtimePaths.Contains(path);}
        void SourceCard(PreviewInfo preview) {
            var panel=new StackPanel();panel.Children.Add(Label(preview.Path,17));
            panel.Children.Add(Label(preview.Status+" · "+preview.Format+(preview.Truncated?" · предпросмотр ограничен":""),12));
            var value=Box(preview.Text,true);value.Height=preview.Path.EndsWith("ntbox.toml",StringComparison.OrdinalIgnoreCase)?250:180;panel.Children.Add(value);body.Children.Add(Card(panel));
        }
        void FileBrowser(InspectionInfo data,List<FileInfoRow> files) {
            Heading("Файлы этой вкладки","Список относится только к текущей вкладке. Поиск фильтрует список по пути или назначению. Выберите строку для просмотра файла; большие файлы показываются частично.");
            var filesPanel=new StackPanel();var search=new TextBox {Padding=new Thickness(9),Margin=new Thickness(0,0,0,8)};filesPanel.Children.Add(Label("Фильтр по пути / назначению",13));filesPanel.Children.Add(search);
            var count=Label("Показано: "+files.Count+" из "+files.Count,12);filesPanel.Children.Add(count);
            var table=new DataGrid {AutoGenerateColumns=false,IsReadOnly=true,CanUserAddRows=false,CanUserDeleteRows=false,Height=280,RowHeight=28,FontSize=12,SelectionMode=DataGridSelectionMode.Single,SelectionUnit=DataGridSelectionUnit.FullRow,HeadersVisibility=DataGridHeadersVisibility.Column};
            table.Columns.Add(new DataGridTextColumn {Header="Путь внутри комплекта",Binding=new System.Windows.Data.Binding("Path"),Width=new DataGridLength(2,DataGridLengthUnitType.Star)});
            table.Columns.Add(new DataGridTextColumn {Header="Назначение",Binding=new System.Windows.Data.Binding("Category"),Width=new DataGridLength(1.4,DataGridLengthUnitType.Star)});
            table.Columns.Add(new DataGridTextColumn {Header="Формат",Binding=new System.Windows.Data.Binding("Kind"),Width=new DataGridLength(1,DataGridLengthUnitType.Star)});
            table.Columns.Add(new DataGridTextColumn {Header="Размер",Binding=new System.Windows.Data.Binding("Size"),Width=90});
            table.ItemsSource=files;filesPanel.Children.Add(table);
            var selectedPath=Box("Выберите файл в списке",false);selectedPath.Margin=new Thickness(0,12,0,8);filesPanel.Children.Add(selectedPath);
            var selectedInfo=Label("",12);filesPanel.Children.Add(selectedInfo);var selectedText=Box("",true);selectedText.Height=280;filesPanel.Children.Add(selectedText);
            search.TextChanged+=(s,e)=>{var items=files.Where(f=>f.Path.IndexOf(search.Text,StringComparison.OrdinalIgnoreCase)>=0 || f.Category.IndexOf(search.Text,StringComparison.OrdinalIgnoreCase)>=0).ToList();table.ItemsSource=items;count.Text="Показано: "+items.Count+" из "+files.Count;};
            int selection=0;
            table.SelectionChanged+=async(s,e)=>{
                var row=table.SelectedItem as FileInfoRow;if(row==null)return;int ticket=++selection;selectedPath.Text=row.Path;selectedText.Text="Читаю…";
                var preview=await Task.Run(()=>Inspector.Preview(data.Root,row.Path));
                if(Window.Dispatcher.HasShutdownStarted)return;
                try {
                    await Window.Dispatcher.InvokeAsync(new Action(()=>{
                        if(ticket!=selection)return;
                        selectedInfo.Text=row.Size+" · "+preview.Status+" · "+preview.Format+(preview.Truncated?" · показана часть":"");selectedText.Text=preview.Text;
                    }));
                }catch(TaskCanceledException){/* The window closed before its preview was displayed. */}
            };
            table.SelectedItem=files.FirstOrDefault(f=>f.Path.Equals("ntbox.toml",StringComparison.OrdinalIgnoreCase));
            body.Children.Add(Card(filesPanel));
        }
        public void Render(string directory) {
            if(Directory.Exists(directory))throw new IOException("Каталог снимков уже существует.");Directory.CreateDirectory(directory);
            Action<string,double> shot=(name,offset)=>{
                scrolls[tabs.SelectedIndex].ScrollToVerticalOffset(offset);Window.UpdateLayout();Window.Dispatcher.Invoke(DispatcherPriority.Render,new Action(()=>{}));
                var content=(FrameworkElement)Window.Content;
                var image=new RenderTargetBitmap((int)content.ActualWidth,(int)content.ActualHeight,96,96,PixelFormats.Pbgra32);image.Render(content);
                var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(image));using(var stream=new FileStream(Path.Combine(directory,name+".png"),FileMode.CreateNew))encoder.Save(stream);
            };
            Window.UpdateLayout();tabs.SelectedIndex=0;Window.UpdateLayout();shot("top",0);shot("settings",700);
            tabs.SelectedIndex=1;Window.UpdateLayout();shot("resources",0);
            tabs.SelectedIndex=2;Window.UpdateLayout();shot("data",0);shot("files",Math.Max(0,scrolls[2].ScrollableHeight-1000));shot("bottom",scrolls[2].ScrollableHeight);
            using(var file=new FileStream(Path.Combine(directory,"tabs.json"),FileMode.CreateNew)) {
                byte[] bytes=Encoding.UTF8.GetBytes(Profile.Json().Serialize(new {titles=tabs.Items.Cast<TabItem>().Select(t=>t.Header.ToString()).ToArray(),default_index=0,
                    prepared_files=model.Files.Count(f=>!IsRuntimeData(model,f.Path)),runtime_files=model.Files.Count(f=>IsRuntimeData(model,f.Path))}));file.Write(bytes,0,bytes.Length);
            }
            tabs.SelectedIndex=0;
            using(var file=new FileStream(Path.Combine(directory,"inspection.json"),FileMode.CreateNew)) {
                byte[] bytes=Encoding.UTF8.GetBytes(Profile.Json().Serialize(model));file.Write(bytes,0,bytes.Length);
            }
        }
    }
    public static class Entry {
        [STAThread] public static int Main(string[] args) {
            try {
                if(args.Length==3 && args[0]=="--inspect") {
                    var result=Inspector.Read(args[1]);byte[] bytes=new UTF8Encoding(false).GetBytes(Profile.Json().Serialize(result));
                    using(var output=new FileStream(args[2],FileMode.CreateNew))output.Write(bytes,0,bytes.Length);return 0;
                }
                var app=new Application();var explorer=new Explorer();app.MainWindow=explorer.Window;
                if(args.Length==3 && args[0]=="--render") {
                    explorer.Present(Inspector.Read(args[1]));explorer.Window.ContentRendered+=(s,e)=>{explorer.Render(args[2]);explorer.Window.Close();};
                } else {
                    string config=args.Length>0?args[0]:Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"ntbox.toml");
                    if(File.Exists(config)||Directory.Exists(config))explorer.Window.Loaded+=async(s,e)=>await explorer.Load(config);
                }
                app.Run(explorer.Window);return 0;
            }catch(Exception error) {
                if(args.Length>0 && args[0].StartsWith("--",StringComparison.Ordinal)){Console.Error.WriteLine(error);return 1;}
                MessageBox.Show(error.Message,"NTBox Studio exp 1.0.0",MessageBoxButton.OK,MessageBoxImage.Error);return 1;
            }
        }
    }
}
