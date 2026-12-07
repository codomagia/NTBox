using System;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using NTBox.Inspection;
using NTBox.Projects;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        UIElement PortableFilesPanel(ProjectItem project) {return PortableInspectionPanel(project,false);}
        UIElement PortableSettingsPanel(ProjectItem project) {return PortableInspectionPanel(project,true);}
        UIElement PortableDataPanel(ProjectItem project,bool logs) {return PortableInspectionPanel(project,false,logs?"logs":"state");}
        UIElement PortableInspectionPanel(ProjectItem project,bool settings,string scope=null) {
            var panel=new StackPanel {Margin=new Thickness(10)};
            if(project.portable==null||!project.portable.available) {panel.Children.Add(Text("Подключите портативку с тем же Project ID на вкладке «Сборка».",12,Muted));return panel;}
            string root=project.portable.path;
            panel.Children.Add(Text(settings?"Действующие настройки для сравнения":scope=="state"?"Данные пользователя внутри портативки":scope=="logs"?"Журналы портативки":"Все файлы подключённой портативки",13,Ink));
            var toolbar=new WrapPanel();panel.Children.Add(toolbar);
            var searchBox=new TextBox {Width=230,Height=25,Padding=new Thickness(4),Margin=new Thickness(0,3,8,3),ToolTip="Поиск по пути, категории, ключу или значению"};toolbar.Children.Add(searchBox);
            AutomationProperties.SetAutomationId(searchBox,settings?"portable.settings-search":scope==null?"portable.file-search":"portable."+scope+"-search");
            var reload=new Button {Content="Обновить",Style=ButtonStyle};toolbar.Children.Add(reload);
            var status=Text("",12,Muted);panel.Children.Add(status);AutomationProperties.SetAutomationId(status,settings?"portable.settings-status":scope==null?"portable.files-status":"portable."+scope+"-status");
            var grid=Table(true);grid.MaxHeight=270;panel.Children.Add(grid);AutomationProperties.SetAutomationId(grid,settings?"portable.settings":scope==null?"portable.resources":"portable."+scope);
            if(settings) {grid.Columns.Add(Column("Параметр","Key",2));grid.Columns.Add(Column("Значение","Value",2));grid.Columns.Add(Column("Источник","Origin",1.5));}
            else {grid.Columns.Add(Column("Файл","Path",3));grid.Columns.Add(Column("Назначение","Category",2));grid.Columns.Add(Column("Размер","Size",1));}
            var detail=Text("Выберите строку для просмотра.",12,Muted);panel.Children.Add(detail);
            var preview=Value("");preview.FontFamily=new FontFamily("Consolas");preview.FontSize=11;preview.Height=170;preview.AcceptsReturn=true;preview.AcceptsTab=true;preview.TextWrapping=TextWrapping.NoWrap;preview.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;preview.HorizontalScrollBarVisibility=ScrollBarVisibility.Auto;panel.Children.Add(preview);
            AutomationProperties.SetAutomationId(preview,settings?"portable.setting-detail":scope==null?"portable.file-preview":"portable."+scope+"-preview");
            InspectionInfo info=null;bool reading=false,loaded=false;int request=0;
            Action filter=()=>{
                if(info==null)return;string q=searchBox.Text.Trim();
                if(settings)grid.ItemsSource=info.Settings.Where(r=>q.Length==0||(r.Key+" "+r.Value+" "+r.Meaning).IndexOf(q,StringComparison.OrdinalIgnoreCase)>=0).ToArray();
                else {
                    string prefix=scope==null?null:info.Settings.FirstOrDefault(r=>r.Key=="storage."+scope).Value.Replace('\\','/').TrimEnd('/')+"/";
                    grid.ItemsSource=info.Files.Where(r=>(prefix==null||r.Path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase))&&(q.Length==0||(r.Path+" "+r.Category).IndexOf(q,StringComparison.OrdinalIgnoreCase)>=0)).ToArray();
                }
            };searchBox.TextChanged+=(s,e)=>filter();
            Func<Task> read=async()=>{
                if(reading)return;reading=true;reload.IsEnabled=false;status.Text="Читаю содержимое портативки…";
                try {
                    info=await Task.Run(()=>ConnectedPortable.Read(root,project.project_id));filter();loaded=true;
                    status.Text=settings?info.Settings.Count+" параметров, включая значения по умолчанию. Формы редактирования — в отдельных вкладках; полный TOML открывается выше.":(scope==null?info.Files.Count:grid.Items.Count)+" файлов · "+(scope==null?Inspector.Size(info.Bytes):"каталог "+info.Settings.First(r=>r.Key=="storage."+scope).Value)+(info.InventoryComplete?"":" · список неполный");
                    if(info.Issues.Count>0)status.Text+="\n"+String.Join("\n",info.Issues);
                    if(grid.Items.Count>0)grid.SelectedIndex=0;
                }catch(Exception error){status.Text=error.Message;}finally{reading=false;reload.IsEnabled=true;}
            };
            panel.Loaded+=async(s,e)=>{if(!loaded)await read();};reload.Click+=async(s,e)=>await read();
            grid.SelectionChanged+=async(s,e)=>{
                int serial=++request;
                if(settings) {var row=grid.SelectedItem as SettingInfo;if(row==null)return;detail.Text=row.Key+" · "+row.Type+" · "+row.Origin;preview.Text=row.Value+"\n\n"+row.Meaning+(String.IsNullOrEmpty(row.Resolved)?"":"\n\nПуть на этой машине:\n"+row.Resolved);}
                else {var row=grid.SelectedItem as FileInfoRow;if(row==null)return;detail.Text=row.Path+" · "+row.Kind;preview.Text="Читаю…";
                    try {var value=await Task.Run(()=>ConnectedPortable.Preview(root,project.project_id,row.Path));if(serial!=request)return;detail.Text=row.Path+" · "+value.Format+" · "+value.Status;preview.Text=value.Text;}
                    catch(Exception error){if(serial==request)preview.Text=error.Message;}
                }
            };
            return panel;
        }
    }
}
