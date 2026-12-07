using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using NTBox.Projects;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        public sealed class EditRow:INotifyPropertyChanged {
            string left,right;readonly Action changed;
            public EditRow(string first,string second,Action edit) {left=first;right=second;changed=edit;}
            public string Left {get{return left;}set{if(left==value)return;left=value;Notify("Left");}}
            public string Right {get{return right;}set{if(right==value)return;right=value;Notify("Right");}}
            public event PropertyChangedEventHandler PropertyChanged;
            void Notify(string name) {var handler=PropertyChanged;if(handler!=null)handler(this,new PropertyChangedEventArgs(name));changed();}
        }
        sealed class SettingsFields {
            public readonly List<StackPanel> Sections=new List<StackPanel>();
            readonly Dictionary<string,Func<object>> readers=new Dictionary<string,Func<object>>();
            readonly Dictionary<string,string> initial=new Dictionary<string,string>();
            readonly List<DataGrid> tables=new List<DataGrid>();
            readonly Action changed;
            public Dictionary<string,object> Collect() {
                foreach(var grid in tables){if(!grid.CommitEdit(DataGridEditingUnit.Cell,true)||!grid.CommitEdit(DataGridEditingUnit.Row,true))throw new InvalidOperationException("Завершите редактирование таблицы.");}
                return readers.Where(x=>Catalog.Json().Serialize(x.Value())!=initial[x.Key]).ToDictionary(x=>x.Key,x=>x.Value());
            }
            StackPanel Section(string name,string description) {
                var body=new StackPanel {Margin=new Thickness(6)};
                var help=Text(description,12,Muted);help.Margin=new Thickness(0,0,0,8);body.Children.Add(help);
                Sections.Add(body);return body;
            }
            static void Row(Panel body,string label,FrameworkElement control,string help) {
                var row=new Grid {Margin=new Thickness(0,0,0,7)};row.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(145)});row.ColumnDefinitions.Add(new ColumnDefinition());
                var name=Text(label,13,Ink);name.VerticalAlignment=VerticalAlignment.Center;name.Margin=new Thickness(0);name.ToolTip=help;control.ToolTip=help;control.MinHeight=25;
                Grid.SetColumn(control,1);row.Children.Add(name);row.Children.Add(control);body.Children.Add(row);
            }
            void String(Panel body,Dictionary<string,object> model,string key,string label,string help) {
                var box=new TextBox {Text=S(model,key),Padding=new Thickness(5,3,5,3)};AutomationProperties.SetAutomationId(box,key);Row(body,label,box,help);readers[key]=()=>box.Text;box.TextChanged+=(s,e)=>changed();
            }
            void Choice(Panel body,Dictionary<string,object> model,string key,string label,string[] values,string[] labels,string help) {
                var box=new ComboBox {Padding=new Thickness(5)};foreach(string text in labels)box.Items.Add(text);box.SelectedIndex=Array.IndexOf(values,S(model,key));AutomationProperties.SetAutomationId(box,key);
                Row(body,label,box,help);readers[key]=()=>values[box.SelectedIndex];box.SelectionChanged+=(s,e)=>changed();
            }
            ObservableCollection<EditRow> Editable(Panel body,string id,string first,string second,IEnumerable<EditRow> content) {
                var rows=new ObservableCollection<EditRow>(content);var grid=Table(false);grid.MinHeight=72;grid.MaxHeight=240;AutomationProperties.SetAutomationId(grid,id);
                grid.Columns.Add(Column(first,"Left",1));if(second!=null)grid.Columns.Add(Column(second,"Right",1));grid.ItemsSource=rows;body.Children.Add(grid);tables.Add(grid);
                var toolbar=new WrapPanel();
                var add=new Button {Content="＋ Добавить",Style=ButtonStyle,Padding=new Thickness(8,3,8,3),Margin=new Thickness(0,0,6,4)};
                var remove=new Button {Content="Удалить",Style=ButtonStyle,Padding=new Thickness(8,3,8,3),Margin=new Thickness(0,0,0,4)};
                AutomationProperties.SetAutomationId(add,id+".add");AutomationProperties.SetAutomationId(remove,id+".remove");
                add.Click+=(s,e)=>{grid.CommitEdit(DataGridEditingUnit.Cell,true);grid.CommitEdit(DataGridEditingUnit.Row,true);var row=new EditRow("","",changed);rows.Add(row);grid.SelectedItem=row;grid.ScrollIntoView(row);grid.CurrentCell=new DataGridCellInfo(row,grid.Columns[0]);grid.Focus();grid.BeginEdit();};
                remove.Click+=(s,e)=>{var row=grid.SelectedItem as EditRow;if(row!=null){grid.CancelEdit(DataGridEditingUnit.Cell);grid.CancelEdit(DataGridEditingUnit.Row);rows.Remove(row);}};
                rows.CollectionChanged+=(s,e)=>changed();grid.SelectionChanged+=(s,e)=>remove.IsEnabled=grid.SelectedItem!=null;remove.IsEnabled=false;
                toolbar.Children.Add(add);toolbar.Children.Add(remove);body.Children.Add(toolbar);return rows;
            }
            public SettingsFields(Dictionary<string,object> model,Action onChanged) {
                changed=onChanged;
                var launch=Section("Запуск","Пути относительно портативки. Дополнительные аргументы ярлыка добавляются при запуске.");
                String(launch,model,"application.id","Название","Подпись приложения в профиле, не Project ID.");
                String(launch,model,"application.executable","Исполняемый файл","Например App/program.exe. Файл должен присутствовать в портативке.");
                String(launch,model,"application.working_directory","Рабочая папка","Например App. Смена EXE не копирует программу автоматически.");
                launch.Children.Add(Text("Постоянные аргументы",12,Muted));
                var args=Editable(launch,"application.arguments","Аргумент (одна строка = один аргумент)",null,Items(model["application.arguments"]).Select(x=>new EditRow(Convert.ToString(x),"",changed)));
                readers["application.arguments"]=()=>args.Select(x=>x.Left).ToArray();
                var folders=Section("Папки","Выбранные пути перенаправляются внутрь портативки; остальные обслуживает Windows.");
                var rules=Editable(folders,"redirects","Путь в Windows","Путь внутри портативки",Items(model["redirects"]).Cast<Dictionary<string,object>>().Select(x=>new EditRow(S(x,"source"),S(x,"target"),changed)));
                readers["redirects"]=()=>rules.Select(x=>new Dictionary<string,object>{{"source",x.Left},{"target",x.Right}}).ToArray();
                folders.Children.Add(new Expander {Header="Пример и перенос данных",Margin=new Thickness(0,5,0,0),Content=Text("%APPDATA%/Vendor → .ntbox/state/roaming/Vendor. Изменение правила с существующими данными может требовать отдельного переноса и будет отклонено при предпросмотре.",12,Muted)});
                var registry=Section("Реестр","Выбранные ветки обслуживает NTBox; значения базы доступны в исходном REG.");
                var roots=Editable(registry,"registry.owned_keys","Ветка реестра",null,Items(model["registry.owned_keys"]).Select(x=>new EditRow(Convert.ToString(x),"",changed)));
                readers["registry.owned_keys"]=()=>roots.Select(x=>x.Left).ToArray();
                registry.Children.Add(new Expander {Header="Как работает владение веткой?",Margin=new Thickness(0,5,0,0),Content=Text("Указывайте полные имена HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE или HKEY_CLASSES_ROOT и подветку. Внутри выбранной ветки нет скрытого fallback на хост. Остальные ветки обслуживает Windows.",12,Muted)});
                var children=Section("Процессы","Подключение дочерних процессов к окружению NTBox.");
                Choice(children,model,"application.children","Дочерние процессы",new[]{"inherit","none"},new[]{"Подключать к NTBox","Без добавленной инъекции"},"Это управление подключением, не запрет запуска процессов.");
                Choice(children,model,"processes.restricted_token","Ограниченный токен",new[]{"box","host"},new[]{"Подключать к NTBox","Оставлять в Windows"},"Оставленные в Windows процессы могут обращаться к хосту; ограничения токена не ослабляются.");
                var prefer=new CheckBox {Content="Предпочитать системные DLL",IsChecked=Convert.ToBoolean(model["processes.prefer_system32"]),VerticalAlignment=VerticalAlignment.Center};Row(children,"Загрузка DLL",prefer,"PreferSystem32 добавляется только там, где программа оставила соответствующее поле политики по умолчанию.");
                prefer.Checked+=(s,e)=>changed();prefer.Unchecked+=(s,e)=>changed();readers["processes.prefer_system32"]=()=>prefer.IsChecked==true;
                children.Children.Add(new Expander {Header="Границы правил",Margin=new Thickness(0,5,0,0),Content=Text("NTBox не повышает права. Явная политика загрузки DLL приложения сохраняется. Без добавленной инъекции соседний DLL-переходник всё ещё может загрузиться самостоятельно. Процессы без перехватов могут обращаться к хосту.",12,Muted)});
                var logs=Section("Журналы","Диагностика приложения; это не внешний захват установки. Лимиты доступны в исходниках.");
                Choice(logs,model,"diagnostics.file_trace","Файловые обращения",new[]{"off","failures","all"},new[]{"Выключено","Только ошибки","Все обращения"},"Файловый журнал NTBox.");
                Choice(logs,model,"diagnostics.registry_trace","Реестр",new[]{"off","failures","all"},new[]{"Выключено","Только ошибки","Все обращения"},"Журнал реестра NTBox.");
                foreach(var reader in readers)initial[reader.Key]=Catalog.Json().Serialize(reader.Value());
            }
        }
    }
}
