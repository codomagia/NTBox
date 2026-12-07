using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using NTBox.Projects;
using Forms=System.Windows.Forms;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        sealed class ResourceItem {
            public string Id,Kind,Label;public ResourceItem Parent;public bool Loaded;public int? Offset;
        }
        UIElement CompositionPanel(ProjectItem p,Func<string> target,Action invalidate,Action syncProfileButtons,Panel outputActions) {
            var body=new StackPanel {Margin=new Thickness(8)};
            var actions=new WrapPanel();body.Children.Add(actions);
            var note=Text("Источник отбора пока — подключённая портативка; реестр и правила берутся из рабочей копии. Здесь выбирается, что войдёт в новый комплект; настройки и сборка находятся в разделе «Портативка».",12,Muted);AutomationProperties.SetAutomationId(note,"composition.status");body.Children.Add(note);
            var grid=new Grid {Height=420,Margin=new Thickness(0,4,0,0)};
            grid.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(185),MinWidth=125});grid.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(5)});grid.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(1,GridUnitType.Star),MinWidth=140});body.Children.Add(grid);
            var tree=new TreeView {BorderThickness=new Thickness(0),FontSize=12};AutomationProperties.SetAutomationId(tree,"composition.tree");grid.Children.Add(tree);
            var splitter=new GridSplitter {Width=4,HorizontalAlignment=HorizontalAlignment.Stretch,Background=new SolidColorBrush(Color.FromRgb(237,240,244))};Grid.SetColumn(splitter,1);grid.Children.Add(splitter);
            var right=new Grid {Margin=new Thickness(8,0,0,0)};right.RowDefinitions.Add(new RowDefinition {Height=GridLength.Auto});right.RowDefinitions.Add(new RowDefinition {Height=GridLength.Auto});right.RowDefinitions.Add(new RowDefinition());Grid.SetColumn(right,2);grid.Children.Add(right);
            var title=Text("Ресурс не выбран",15,Ink);title.MaxHeight=42;right.Children.Add(title);
            var metadata=Text("",12,Muted);metadata.MaxHeight=120;metadata.TextTrimming=TextTrimming.CharacterEllipsis;AutomationProperties.SetAutomationId(metadata,"composition.origin");Grid.SetRow(metadata,1);right.Children.Add(metadata);
            var content=new TextBox {IsReadOnly=true,AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,FontFamily=new FontFamily("Consolas"),FontSize=11,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,BorderBrush=new SolidColorBrush(Color.FromRgb(226,231,237)),Padding=new Thickness(5)};AutomationProperties.SetAutomationId(content,"composition.preview");Grid.SetRow(content,2);right.Children.Add(content);
            var cached=new Dictionary<TreeViewItem,ResourceItem>();var choices=new Dictionary<string,object>();string rev=null;ResourceItem current=null;bool resourceBusy=false;
            Func<string,Action,Button> makeButton=(label,action)=>{var button=new Button {Content=label,Style=ButtonStyle,Padding=new Thickness(8,3,8,3),Margin=new Thickness(0,0,5,4),MinHeight=24};button.Click+=(s,e)=>{try{action();}catch(Exception error){Error(error);}};return button;};
            Button toggle=null,refresh=null,build=null,reset=null;
            Action buttons=()=>{if(toggle==null)return;toggle.IsEnabled=!busy&&!dirty&&current!=null&&new[]{"file","directory","key","value"}.Contains(current.Kind);refresh.IsEnabled=!busy;build.IsEnabled=!busy&&!dirty;reset.IsEnabled=!busy&&!dirty&&rev!=null;};
            Func<ResourceItem,bool> included=item=>{for(var at=item;at!=null;at=at.Parent){object value;if(choices.TryGetValue(at.Id,out value))return Convert.ToBoolean(value);}return true;};
            Action labels=()=>{foreach(var pair in cached){var item=pair.Value;if(item.Offset==null)pair.Key.Header=(item.Kind=="root"||item.Kind=="policy"?"":!included(item)?"− ":item.Kind=="file"||item.Kind=="value"?"✓ ":"")+item.Label;}if(current!=null)toggle.Content=included(current)?"Исключить":"Включить";};
            Func<Dictionary<string,object>,Task<Dictionary<string,object>>> request=async input=>{
                while(resourceBusy)await Task.Delay(20);
                if(busy||selected!=p)return null;
                if(dirty){note.Text="Сначала сохраните изменения формы. Дерево показывает сохранённые источники Lab.";return null;}
                busy=true;resourceBusy=true;list.IsEnabled=false;roles.IsEnabled=false;tree.IsEnabled=false;foreach(var button in controls)button.IsEnabled=false;buttons();
                note.Text=Convert.ToString(input["action"])=="build"?"Собираю новый комплект. Исходная портативка и её пользовательские данные остаются на месте…":"Читаю ресурсы проекта…";
                string temporary=Path.Combine(p.lab_paths[0],".composition-request-"+Guid.NewGuid().ToString("N")+".json");
                try {
                    File.WriteAllText(temporary,Catalog.Json().Serialize(input),new UTF8Encoding(false));
                    string targetBundle=target();var result=await Task.Run(()=>WorkingProfile.Run("composition",p.lab_paths[0],targetBundle,new Dictionary<string,string>{{"--input",temporary}}));
                    if(result.ContainsKey("revision"))rev=S(result,"revision");
                    if(result.ContainsKey("choices"))choices=(Dictionary<string,object>)result["choices"];
                    labels();note.Text="Готово.";return result;
                }catch(Exception error){note.Text=error.Message;return null;}
                finally {if(File.Exists(temporary))File.Delete(temporary);busy=false;resourceBusy=false;list.IsEnabled=true;roles.IsEnabled=true;tree.IsEnabled=true;foreach(var button in controls)button.IsEnabled=true;syncProfileButtons();buttons();}
            };
            Action<Dictionary<string,object>> show=info=>{
                var node=(Dictionary<string,object>)info["node"];title.Text=S(node,"label");
                metadata.Text=S(node,"origin")+"\n"+S(info,"provenance")+"\n"+S(info,"format")+(info.ContainsKey("bytes")?" · "+Size(info["bytes"]):"")+(Convert.ToBoolean(info["truncated"])?" · показан фрагмент":"")+(info.ContainsKey("sha256")?"\nSHA-256: "+S(info,"sha256"):"");
                if(info.ContainsKey("target_view"))metadata.Text+=" · целевой процесс "+S(info,"target_view")+" бит";
                content.Text=S(info,"text");labels();buttons();
                metadata.ToolTip=metadata.Text;
            };
            Func<TreeViewItem,Task> expand=null;Func<Dictionary<string,object>,ResourceItem,TreeViewItem> add=null;
            add=(node,parent)=>{
                var item=new ResourceItem {Id=S(node,"id"),Kind=S(node,"kind"),Label=S(node,"label"),Parent=parent};
                var row=new TreeViewItem {Header=item.Label,Tag=item,Padding=new Thickness(0,2,0,2)};cached[row]=item;
                if(Convert.ToBoolean(node["has_children"]))row.Items.Add(new TreeViewItem {Header="…"});
                row.Expanded+=async(s,e)=>{if(e.Source==row)await expand(row);};return row;
            };
            expand=async row=>{
                var item=(ResourceItem)row.Tag;if(item.Loaded)return;
                var result=await request(new Dictionary<string,object>{{"action","browse"},{"node",item.Id},{"offset",item.Offset??0}});if(result==null)return;
                var container=item.Offset.HasValue?(ItemsControl)ItemsControl.ItemsControlFromItemContainer(row):row;
                var parent=item.Offset.HasValue?item.Parent:item;
                if(item.Offset.HasValue)container.Items.Remove(row);else row.Items.Clear();
                foreach(Dictionary<string,object> child in Items(result["children"]))container.Items.Add(add(child,parent));
                if(result["next_offset"]!=null){var more=new TreeViewItem {Header="Ещё…",Tag=new ResourceItem {Id=item.Id,Parent=parent,Kind="more",Offset=Convert.ToInt32(result["next_offset"])}};more.Selected+=async(s,e)=>{e.Handled=true;await expand(more);};container.Items.Add(more);}
                item.Loaded=true;labels();
                note.Text=Items(result["missing_choices"]).Any()?"В выборе есть исчезнувшие ресурсы. Пересмотрите источники или сбросьте выбор.":"Выбор относится к новому комплекту. Правила виртуализации задаются в «Портативка → Настройки».";
            };
            tree.SelectedItemChanged+=async(s,e)=>{var row=tree.SelectedItem as TreeViewItem;if(row==null||row.Tag==null)return;var item=(ResourceItem)row.Tag;if(item.Kind=="more")return;current=item;buttons();var result=await request(new Dictionary<string,object>{{"action","read"},{"node",item.Id}});if(result!=null)show(result);};
            Action roots=()=>{
                tree.Items.Clear();cached.Clear();current=null;content.Clear();title.Text="Ресурс не выбран";metadata.Text="";
                foreach(var entry in new[]{new[]{"files","Файлы программы"},new[]{"registry","Реестр"},new[]{"paths","Правила путей"}}){var item=new ResourceItem {Id=entry[0],Kind="root",Label=entry[1]};var row=new TreeViewItem {Header=item.Label,Tag=item};row.Items.Add(new TreeViewItem {Header="…"});cached[row]=item;row.Expanded+=async(s,e)=>{if(e.Source==row)await expand(row);};tree.Items.Add(row);}buttons();
            };
            toggle=makeButton("Исключить",async()=>{if(current==null)return;var result=await request(new Dictionary<string,object>{{"action","select"},{"node",current.Id},{"included",!included(current)},{"revision",rev}});if(result!=null){invalidate();show(result);note.Text="Выбор сохранён в Lab. Исходная портативка не изменена.";}});AutomationProperties.SetAutomationId(toggle,"composition.toggle");actions.Children.Add(toggle);
            refresh=makeButton("Перечитать",()=>{rev=null;choices.Clear();roots();});AutomationProperties.SetAutomationId(refresh,"composition.reload");actions.Children.Add(refresh);
            reset=makeButton("Сбросить выбор",async()=>{if(MessageBox.Show(Window,"Включить все исходные ресурсы? Файлы и записи не удаляются.","Состав",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;var result=await request(new Dictionary<string,object>{{"action","reset"},{"revision",rev}});if(result!=null){invalidate();roots();note.Text="Все исходные ресурсы включены.";}});actions.Children.Add(reset);
            build=makeButton("Собрать новый комплект…",async()=>{
                if(rev==null){var initial=await request(new Dictionary<string,object>{{"action","browse"}});if(initial==null)return;}
                string parent;using(var picker=new Forms.FolderBrowserDialog {Description="Папка для нового комплекта",SelectedPath=Directory.Exists(catalog.Portables)?catalog.Portables:"",ShowNewFolderButton=true}){if(picker.ShowDialog()!=Forms.DialogResult.OK)return;parent=picker.SelectedPath;}
                string suggested=new string(p.name.Select(c=>Path.GetInvalidFileNameChars().Contains(c)?'_':c).ToArray())+"-"+DateTime.Now.ToString("yyyyMMdd-HHmmss");
                string name=Ask("Имя новой портативки",suggested);if(name==null)return;if(name!=Path.GetFileName(name)||name=="."||name=="..")throw new ArgumentException("Укажите имя папки без пути.");
                catalog.Connect(p.project_id,target());
                var result=await request(new Dictionary<string,object>{{"action","build"},{"output",Path.Combine(parent,name)},{"revision",rev}});if(result==null)return;
                note.Text="Создано: "+S(result,"output")+"\nОтчёт: "+S(result,"report");
                note.Text+="\nСвязь проекта сохранена с исходной портативкой. Чтобы использовать новый комплект, подключите его на вкладке «Сборка» и импортируйте профиль.";
            });AutomationProperties.SetAutomationId(build,"composition.build");outputActions.Children.Add(build);
            roots();return body;
        }
    }
}
