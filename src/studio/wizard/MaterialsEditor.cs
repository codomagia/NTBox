using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using NTBox.Projects;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        UIElement MaterialsWorkbench(ProjectItem project) {
            var body=new StackPanel {Margin=new Thickness(10)};
            body.Children.Add(Text("Материалы для сбора и анализа",14,Ink));
            body.Children.Add(Text("Снимки → установка и трассировка → сравнение → отбор. Эти материалы не входят в портативку автоматически.",12,Muted));
            if(project.lab_paths.Count!=1){body.Children.Add(Text("Сначала восстановите проект Lab на вкладке «Сборка».",12,Muted));return body;}
            string root=project.lab_paths[0];var actions=new WrapPanel();body.Children.Add(actions);
            var searchBox=new TextBox {Width=215,Height=25,Margin=new Thickness(0,2,8,4),Padding=new Thickness(4),ToolTip="Поиск по пути или категории"};actions.Children.Add(searchBox);
            var status=Text("",12,Muted);var table=Table(true);table.MaxHeight=250;
            table.Columns.Add(Column("Материал","path",3));table.Columns.Add(Column("Этап","category",2));table.Columns.Add(Column("Размер","size",1));
            AutomationProperties.SetAutomationId(table,"materials.files");body.Children.Add(status);body.Children.Add(table);
            var detail=Text("Выберите материал, чтобы увидеть содержимое.",12,Muted);body.Children.Add(detail);
            var preview=Value("");preview.Height=190;preview.AcceptsReturn=true;preview.FontFamily=new FontFamily("Consolas");preview.FontSize=11;preview.TextWrapping=TextWrapping.NoWrap;preview.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;preview.HorizontalScrollBarVisibility=ScrollBarVisibility.Auto;body.Children.Add(preview);
            AutomationProperties.SetAutomationId(preview,"materials.preview");AutomationProperties.SetAutomationId(status,"materials.status");
            MaterialList data=null;bool reading=false,loaded=false;int serial=0;
            Action filter=()=>{if(data==null)return;string q=searchBox.Text.Trim();table.ItemsSource=data.files.Where(f=>q.Length==0||(f.path+" "+f.category).IndexOf(q,StringComparison.OrdinalIgnoreCase)>=0).ToArray();};searchBox.TextChanged+=(s,e)=>filter();
            Func<Task> read=async()=>{
                if(reading)return;reading=true;status.Text="Читаю материалы Lab…";
                try{data=await Task.Run(()=>ProjectMaterials.List(root,project.project_id));filter();loaded=true;status.Text=data.files.Count+" файлов · хранятся в Lab · в состав портативки не включены";if(data.issues.Count>0)status.Text+="\n"+String.Join("\n",data.issues);}
                catch(Exception error){status.Text=error.Message;}finally{reading=false;}
            };
            actions.Children.Add(Button("Обновить",async()=>await read()));
            var add=Button("Добавить материал…",async()=>{
                if(busy)return;var dialog=new Microsoft.Win32.OpenFileDialog {Title="Добавить снимок, трассу или отчёт в Lab",CheckFileExists=true};if(dialog.ShowDialog(Window)!=true)return;
                var enabled=controls.ToDictionary(b=>b,b=>b.IsEnabled);busy=true;list.IsEnabled=false;roles.IsEnabled=false;foreach(var b in controls)b.IsEnabled=false;
                try{string source=dialog.FileName;status.Text="Копирую материал и сохраняю происхождение…";await Task.Run(()=>ProjectMaterials.Add(root,project.project_id,source));await read();}
                catch(Exception error){status.Text=error.Message;}finally{busy=false;list.IsEnabled=true;roles.IsEnabled=true;foreach(var b in controls)b.IsEnabled=enabled.ContainsKey(b)&&enabled[b];}
            });AutomationProperties.SetAutomationId(add,"materials.add");actions.Children.Add(add);
            table.SelectionChanged+=async(s,e)=>{int current=++serial;var row=table.SelectedItem as MaterialRow;if(row==null)return;detail.Text=row.path;try{var text=await Task.Run(()=>ProjectMaterials.Read(root,project.project_id,row.path));if(current!=serial)return;detail.Text=row.path+" · "+text.Format+" · "+text.Status;preview.Text=text.Text;}catch(Exception error){if(current==serial)preview.Text=error.Message;}};
            body.Children.Add(Text("Здесь можно добавить и изучить уже снятые данные. Запись новых снимков/трасс и автоматическое сравнение в этом окне пока не подключены. На вкладке «Отбор» выбираются ресурсы для будущего комплекта.",12,Muted));
            body.Loaded+=async(s,e)=>{if(!loaded)await read();};return body;
        }
    }
}
