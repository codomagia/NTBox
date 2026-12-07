"""Drive real WPF fields/save, then verify the shared Lab source and portable bytes."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'src/management'))
from ntbox.bundle import initialize
from ntbox.project_identity import read,new_record,write_new
from ntbox.working_profile import import_profile,status
from tools.package_lifecycle import package

GUI=ROOT/'artifacts/studio/wizard/NTBox Studio exp 2.0.0.exe'

HARNESS=r'''
using System;
using System.IO;
using System.Threading.Tasks;
using System.Reflection;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using NTBox.Projects;
using NTBox.ProjectStudio;
class Test {
 static int CountTabs(DependencyObject root) {
  int n=root is TabControl?1:0;foreach(object child in LogicalTreeHelper.GetChildren(root))if(child is DependencyObject)n+=CountTabs((DependencyObject)child);return n;
 }
 static byte[] Pixel(RenderTargetBitmap image,int x,int y) {
  var pixel=new byte[4];image.CopyPixels(new Int32Rect(x,y,1,1),pixel,4,0);return pixel;
 }
 static void SamePixel(RenderTargetBitmap before,RenderTargetBitmap after,int x,int y) {
  var first=Pixel(before,x,y);var second=Pixel(after,x,y);
  for(int i=0;i<4;i++)if(Math.Abs(first[i]-second[i])>2)throw new Exception("Sidebar changed color during loading: "+String.Join(",",first)+" -> "+String.Join(",",second));
 }
 static void Click(DependencyObject root,string id) {Find<Button>(root,id).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));}
 static void Section(DependencyObject root,TabControl tabs,int index) {
  Find<ListBox>(root,"project.roles").SelectedIndex=index<2?0:1;tabs.SelectedIndex=index;
 }
 static void Settings(DependencyObject root,TabControl tabs,int group) {
  Section(root,tabs,3+group);
 }
 static void CurrentSettings(DependencyObject root,TabControl tabs) {
  Section(root,tabs,8);
 }
 static TreeViewItem Child(ItemsControl parent,string id) {
  foreach(TreeViewItem row in parent.Items)if(row.Tag!=null&&(string)row.Tag.GetType().GetField("Id").GetValue(row.Tag)==id)return row;
  throw new Exception("Resource tree item missing: "+id);
 }
 static async Task Idle(TreeView tree) {
  for(int i=0;i<150&&!tree.IsEnabled;i++)await Task.Delay(100);
  if(!tree.IsEnabled)throw new Exception("Resource operation timed out");
 }
 static void Cell(DataGrid grid,object row,int column,string value) {
  grid.SelectedItem=row;grid.CurrentCell=new DataGridCellInfo(row,grid.Columns[column]);grid.ScrollIntoView(row);grid.UpdateLayout();grid.BeginEdit();grid.UpdateLayout();
  var box=grid.Columns[column].GetCellContent(row) as TextBox;
  if(box==null)throw new Exception("Cell editor did not open");box.Text=value;
 }
 static T Find<T>(DependencyObject root,string id) where T:DependencyObject {
  if(root is T && AutomationProperties.GetAutomationId(root)==id)return (T)root;
  foreach(object child in LogicalTreeHelper.GetChildren(root)) {
   var obj=child as DependencyObject;if(obj==null)continue;
   T found=Find<T>(obj,id);if(found!=null)return found;
  } return null;
 }
 [STAThread] static int Main(string[] args) {
  var app=new Application();var workspace=new Catalog(args[0]+"/Lab",args[0]+"/Portables");
  var view=new ProjectsWindow(workspace,args[1],WorkspaceSettings.FilePath(args[0]));bool entered=false;
  if(args.Length>5){view.Window.Width=int.Parse(args[4]);view.Window.Height=int.Parse(args[5]);}
  view.Window.ContentRendered+=async(s,e)=>{
   if(entered)return;entered=true;
   try {
    TextBox input=null;
    for(int i=0;i<150;i++) {await Task.Delay(100);input=Find<TextBox>(view.Window,"application.id");if(input!=null)break;}
    if(input==null)throw new Exception("Settings form did not load");
    if(args[3]=="settings") {
     string file=WorkspaceSettings.FilePath(args[0]);
     for(int attempt=0;attempt<2;attempt++) {
      int pass=attempt;Exception failure=null;
      var timer=new System.Windows.Threading.DispatcherTimer {Interval=TimeSpan.FromMilliseconds(100)};
      timer.Tick+=(sender,eventArgs)=>{
       timer.Stop();Window dialog=null;
       try {
        foreach(Window candidate in app.Windows)if(AutomationProperties.GetAutomationId(candidate)=="studio.settings.window")dialog=candidate;
        if(dialog==null)throw new Exception("Settings window did not open");
        var lab=Find<TextBox>(dialog,"settings.lab");var ports=Find<TextBox>(dialog,"settings.portables");
        if(lab.Text!=workspace.Lab||ports.Text!=workspace.Portables)throw new Exception("Current roots not shown");
        if(pass==0) {
         ports.Text=lab.Text;Click(dialog,"settings.save");
         if(String.IsNullOrWhiteSpace(Find<TextBlock>(dialog,"settings.error").Text)||File.Exists(file))throw new Exception("Invalid roots were persisted");
         Click(dialog,"settings.cancel");
        } else {
         lab.Text=Path.Combine(args[0],"Other Lab");ports.Text=Path.Combine(args[0],"Other Portables");
         Click(dialog,"settings.save");
        }
       }catch(Exception ex){failure=ex;if(dialog!=null)dialog.Close();}
      };
      timer.Start();Click(view.Window,"studio.settings");if(failure!=null)throw failure;
      if(pass==0&&File.Exists(file))throw new Exception("Cancel created settings");
     }
     for(int i=0;i<150;i++){await Task.Delay(100);var list=(ListBox)typeof(ProjectsWindow).GetField("list",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(view);if(list.Items.Count==0)break;}
     var saved=Catalog.Default(args[0]);if(saved.Lab!=Path.Combine(args[0],"Other Lab")+Path.DirectorySeparatorChar||saved.Portables!=Path.Combine(args[0],"Other Portables")+Path.DirectorySeparatorChar)throw new Exception("Saved roots not restored");
     if(Directory.Exists(saved.Lab)||Directory.Exists(saved.Portables))throw new Exception("Settings unexpectedly created data roots");
     view.Render(args[2]);view.Window.Close();return;
    }
    if(args[3]=="flash") {
     var list=(ListBox)typeof(ProjectsWindow).GetField("list",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(view);
     view.Window.UpdateLayout();var before=new RenderTargetBitmap((int)list.ActualWidth,(int)list.ActualHeight,96,96,PixelFormats.Pbgra32);before.Render(list);
     list.IsEnabled=false;view.Window.UpdateLayout();
     var image=new RenderTargetBitmap((int)list.ActualWidth,(int)list.ActualHeight,96,96,PixelFormats.Pbgra32);image.Render(list);
     view.Render(args[2]);
     SamePixel(before,image,2,(int)list.ActualHeight-4);
     var row=(ListBoxItem)list.SelectedItem;var at=row.TranslatePoint(new Point(),list);
     SamePixel(before,image,(int)(at.X+row.ActualWidth-12),(int)(at.Y+8));
     list.IsEnabled=true;view.Window.Close();return;
    }
    var tabs=Find<TabControl>(view.Window,"profile.views");Settings(view.Window,tabs,0);
    if(tabs.Items.Count!=12||CountTabs(view.Window)!=1)throw new Exception("Two-area navigation is incomplete");
    if(Find<ListBox>(view.Window,"project.roles").Items.Count!=2)throw new Exception("Old data roles remain");
    view.Window.UpdateLayout();
    var page=(StackPanel)typeof(ProjectsWindow).GetField("page",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(view);
    if(tabs.TranslatePoint(new Point(),page).Y>1)throw new Exception("Project header clutters the tabs");
    int[] groups={0,0,1,1,1,1,1,1,1,1,1,1};
    for(int index=0;index<tabs.Items.Count;index++) {
     Find<ListBox>(view.Window,"project.roles").SelectedIndex=groups[index];tabs.SelectedIndex=index;view.Window.UpdateLayout();
     for(int other=0;other<tabs.Items.Count;other++)if((((TabItem)tabs.Items[other]).Visibility==Visibility.Visible)!=(groups[other]==groups[index]))throw new Exception("Data roles are mixed");
     var active=(DependencyObject)((TabItem)tabs.Items[index]).Content;
     if((Find<Button>(active,"profile.save")!=null)!=(index>=3&&index<=7))throw new Exception("Save is not scoped to independent settings tabs");
     if((Find<Button>(active,"profile.preview")!=null)!=(index==9))throw new Exception("Preview is outside portable build");
     if((Find<Button>(active,"composition.build")!=null)!=(index==9))throw new Exception("Composition build remains in resource selection");
     if((Find<TreeView>(active,"composition.tree")!=null)!=(index==1))throw new Exception("Selection is outside preparation");
     if((Find<TextBox>(active,"application.id")!=null)!=(index==3))throw new Exception("Editable settings are outside portable");
     if(index==10||index==11) {
      var grid=Find<DataGrid>(active,index==10?"portable.state":"portable.logs");
      var state=Find<TextBlock>(active,index==10?"portable.state-status":"portable.logs-status");
      for(int i=0;i<150&&!state.Text.Contains("каталог ");i++)await Task.Delay(100);
      if(!state.Text.Contains("каталог "))throw new Exception("Portable user data/logs failed to load: "+state.Text);
      string location=workspace.Scan().projects.Find(x=>x.project_id==args[1]).portable.path;
      string directory=Path.Combine(location,index==10?".ntbox/state":".ntbox/logs");
      int expected=Directory.Exists(directory)?Directory.GetFiles(directory,"*",SearchOption.AllDirectories).Length:0;
      if(grid.Items.Count!=expected)throw new Exception("Portable data inventory incomplete");
      foreach(var row in grid.Items){string path=(string)row.GetType().GetProperty("Path").GetValue(row,null);if(!path.StartsWith(index==10?".ntbox/state/":".ntbox/logs/"))throw new Exception("User data and log scopes are mixed");}
     }
    }
    foreach(int index in new[]{3,4,5,6,7}) {
     if(((TabItem)tabs.Items[index]).Header.ToString()=="Настройки")throw new Exception("Merged settings tab remains");
     if(Find<Expander>((DependencyObject)((TabItem)tabs.Items[index]).Content,"settings.section."+(index-3))!=null)throw new Exception("Settings still hidden in expanders");
    }
    if(Find<ComboBox>(view.Window,"project.target")!=null)throw new Exception("Multi-portable selector remains");Settings(view.Window,tabs,0);
    string working=Path.Combine(workspace.Scan().projects.Find(x=>x.project_id==args[1]).lab_paths[0],"profile/ntbox.toml");
    var resourceGrid=Find<DataGrid>(view.Window,"profile.resources");int sourceCount=0;
    foreach(ProjectsWindow.InventoryRow row in resourceGrid.Items)if(row.HasSource){sourceCount++;var editor=ProjectsWindow.SourceEditorStart(row.SourceFile);if(Path.GetFileName(editor.FileName)!="notepad.exe"||editor.UseShellExecute||editor.Arguments!="\""+row.SourceFile+"\"")throw new Exception("Source editor does not explicitly use Notepad");}
    if(sourceCount!=2)throw new Exception("Expected registry/path policy composition source actions");
    if(args[3]=="portable") {
     Section(view.Window,tabs,2);view.Window.UpdateLayout();var files=Find<DataGrid>(view.Window,"portable.resources");
     for(int i=0;i<150&&files.Items.Count==0;i++)await Task.Delay(100);
     if(files.Items.Count<10)throw new Exception("Full portable inventory did not load");
     Find<TextBox>(view.Window,"portable.file-search").Text="App/readme.txt";
     if(files.Items.Count!=1)throw new Exception("File search did not filter inventory");files.SelectedIndex=0;
     var text=Find<TextBox>(view.Window,"portable.file-preview");
     for(int i=0;i<100&&!text.Text.Contains("Workbench preview fixture");i++)await Task.Delay(100);
     if(!text.Text.Contains("Workbench preview fixture"))throw new Exception("Actual file preview missing");
     CurrentSettings(view.Window,tabs);view.Window.UpdateLayout();var actual=Find<DataGrid>(view.Window,"portable.settings");
     for(int i=0;i<150&&actual.Items.Count==0;i++)await Task.Delay(100);
     if(actual.Items.Count<25)throw new Exception("Full settings/defaults did not load");
     Find<TextBox>(view.Window,"portable.settings-search").Text="application.id";
     if(actual.Items.Count!=1)throw new Exception("Setting search did not filter");actual.SelectedIndex=0;
     var setting=Find<TextBox>(view.Window,"portable.setting-detail").Text;
     if(!setting.Contains("Settings fixture")||setting.Contains("STAGED ONLY"))throw new Exception("Actual settings mixed with staged Lab edit");
     view.Window.UpdateLayout();view.Render(args[2]);view.Window.Close();return;
    }
    if(args[3]=="resources") {
     Section(view.Window,tabs,1);view.Window.UpdateLayout();
     var tree=Find<TreeView>(view.Window,"composition.tree");if(tree==null)throw new Exception("Resource workbench missing");
     var files=Child(tree,"files");files.IsExpanded=true;await Idle(tree);
     TreeViewItem appNode;try{appNode=Child(files,"dir:App");}catch(Exception error){throw new Exception(error.Message+"; "+Find<TextBlock>(view.Window,"composition.status").Text+"; expanded="+files.IsExpanded);}
     appNode.IsExpanded=true;await Idle(tree);
     var readme=Child(appNode,"file:App/readme.txt");readme.IsSelected=true;await Idle(tree);
     if(!Find<TextBox>(view.Window,"composition.preview").Text.Contains("Workbench preview fixture"))throw new Exception("File preview did not load");
     if(!Find<TextBlock>(view.Window,"composition.origin").Text.Contains("App"))throw new Exception("Resource origin missing");
     Click(view.Window,"composition.toggle");await Idle(tree);
     if(Find<Button>(view.Window,"composition.toggle").Content.ToString()!="Включить")throw new Exception("File selection did not persist");
     var registry=Child(tree,"registry");registry.IsExpanded=true;await Idle(tree);
     var hive=Child(registry,"key:hkey_current_user");hive.IsExpanded=true;await Idle(tree);
     var key=Child(hive,"key:hkey_current_user\\uisettingsfixture");key.IsExpanded=true;await Idle(tree);
     TreeViewItem value=null;foreach(TreeViewItem row in key.Items)if(row.Header.ToString().Contains("Name"))value=row;
     if(value==null)throw new Exception("Registry value missing");value.IsSelected=true;await Idle(tree);
     if(Find<TextBox>(view.Window,"composition.preview").Text!="Registry fixture value")throw new Exception("Registry value preview incorrect");
     Click(view.Window,"composition.toggle");await Idle(tree);
     if(!File.ReadAllText(Path.Combine(Path.GetDirectoryName(working),"composition.json")).Contains("file:App/readme.txt"))throw new Exception("Selection file missing");
     Settings(view.Window,tabs,0);if(Find<Button>(view.Window,"profile.save").IsEnabled)throw new Exception("Resource read incorrectly enabled form save");Section(view.Window,tabs,1);
    } else if(args[3]=="edit"||args[3]=="tables") {
     bool tableTest=args[3]=="tables";
     if(tableTest) {
      Click(view.Window,"application.arguments.add");var arguments=Find<DataGrid>(view.Window,"application.arguments");
      Cell(arguments,arguments.SelectedItem,0,"one argument with spaces");
      Click(view.Window,"application.arguments.add");Click(view.Window,"application.arguments.remove");
      Settings(view.Window,tabs,1);view.Window.UpdateLayout();Click(view.Window,"redirects.add");
      var folders=Find<DataGrid>(view.Window,"redirects");object rule=folders.SelectedItem;
      Cell(folders,rule,0,"C:/NTBoxUIFixture/Data");Cell(folders,rule,1,".ntbox/state/ui-data");
      Settings(view.Window,tabs,2);view.Window.UpdateLayout();Click(view.Window,"registry.owned_keys.add");
      var roots=Find<DataGrid>(view.Window,"registry.owned_keys");
      Cell(roots,roots.SelectedItem,0,"HKEY_CURRENT_USER\\UISecond");
     } else {
      input.Text="Settings UI roundtrip";
      Section(view.Window,tabs,0);Section(view.Window,tabs,9);
      if(Find<Button>(view.Window,"profile.preview").IsEnabled)throw new Exception("Unsaved form allowed preview after role switch");
      Settings(view.Window,tabs,0);Section(view.Window,tabs,0);Find<ListBox>(view.Window,"project.roles").SelectedIndex=1;
      if(tabs.SelectedIndex!=3)throw new Exception("Returning to role lost its selected section");
      if(input.Text!="Settings UI roundtrip")throw new Exception("Role switching lost unsaved edit");
     }
     var save=Find<Button>(view.Window,"profile.save");
     if(!save.IsEnabled)throw new Exception("Form change did not enable Save");
     save.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
     bool saved=false;
     for(int i=0;i<150;i++) {await Task.Delay(100);if(tabs.IsEnabled&&!save.IsEnabled){saved=true;break;}}
     if(!saved)throw new Exception("Save did not finish");
     string raw=File.ReadAllText(working);
     if(!raw.Contains(tableTest?"ui-data":"Settings UI roundtrip"))throw new Exception("Raw source did not reflect form save");
     Settings(view.Window,tabs,0);
     input=Find<TextBox>(view.Window,"application.id");
     if(!tableTest&&input.Text!="Settings UI roundtrip")throw new Exception("Form reload lost edit");
     if(!tableTest) {
      Section(view.Window,tabs,9);view.Window.UpdateLayout();
      var extra=Find<Expander>(view.Window,"profile.extra");if(extra.IsExpanded)throw new Exception("Extra actions expanded by default");
      Click(view.Window,"profile.preview");
      for(int i=0;i<150&&!tabs.IsEnabled;i++)await Task.Delay(100);
      var changes=Find<DataGrid>(view.Window,"profile.changes");if(changes.Visibility!=Visibility.Visible||changes.Items.Count==0)throw new Exception("Preview did not show the change table");
      Section(view.Window,tabs,2);view.Window.UpdateLayout();var overview=(DependencyObject)((TabItem)tabs.Items[0]).Content;
      if(Find<DataGrid>(overview,"profile.changes")!=null||Find<Button>(overview,"profile.preview")!=null)throw new Exception("Preview cluttered Overview");
      Section(view.Window,tabs,9);
     }
    } else if(args[3]=="external") {
     string original=File.ReadAllText(working);string edited=original.Replace("id = \""+input.Text+"\"","id = \"External source edit\"");
     File.WriteAllText(working,"invalid = [");Click(view.Window,"profile.reload");
     for(int i=0;i<150&&!tabs.IsEnabled;i++)await Task.Delay(100);
     if(Find<TextBox>(view.Window,"application.id")!=null)throw new Exception("Invalid source retained editable forms");
     resourceGrid=Find<DataGrid>(view.Window,"profile.resources");if(resourceGrid==null)throw new Exception("Source repair actions disappeared");
     File.WriteAllText(working,edited);Click(view.Window,"profile.reload");
     for(int i=0;i<150&&!tabs.IsEnabled;i++)await Task.Delay(100);
     input=Find<TextBox>(view.Window,"application.id");if(input==null||input.Text!="External source edit")throw new Exception("External file edit was not reloaded");
    } else {
     if(args[3]=="materials") {
      Section(view.Window,tabs,0);var table=Find<DataGrid>(view.Window,"materials.files");
      for(int i=0;i<100&&table.Items.Count==0;i++)await Task.Delay(100);
      if(table.Items.Count!=1)throw new Exception("Preparation material missing or runtime data mixed in");table.SelectedIndex=0;
      var text=Find<TextBox>(view.Window,"materials.preview");for(int i=0;i<100&&!text.Text.Contains("TRACE MATERIAL ONLY");i++)await Task.Delay(100);
      if(!text.Text.Contains("TRACE MATERIAL ONLY"))throw new Exception("Lab material did not load");
     }else{int section=int.Parse(args[3]);Settings(view.Window,tabs,section);}
    }
    view.Window.UpdateLayout();view.Render(args[2]);view.Window.Close();
   }catch(Exception error){File.WriteAllText(args[2]+".error",error.ToString());app.Shutdown(1);}
  };
  return app.Run(view.Window);
 }
}
'''


def build_harness(directory,gui=GUI):
    directory=Path(directory);directory.mkdir(exist_ok=True,parents=True)
    if gui.resolve()!=(directory/gui.name).resolve():shutil.copy2(gui,directory/gui.name)
    source=directory/'Harness.cs';source.write_text(HARNESS,encoding='utf-8')
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    refs=Path(os.environ['ProgramFiles(x86)'])/'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
    names=('mscorlib','System','System.Core','System.Xaml','WindowsBase','PresentationCore','PresentationFramework')
    exe=directory/'Harness.exe'
    subprocess.run([str(compiler),'/noconfig','/nologo','/utf8output','/target:exe','/nostdlib+','/out:'+str(exe),'/reference:'+str(directory/gui.name),
                    *['/reference:'+str(refs/(n+'.dll')) for n in names],str(source)],check=True,capture_output=True)
    return exe


@unittest.skipUnless(os.name=='nt' and GUI.is_file(),'Build WPF first')
class ProfileEditorTests(unittest.TestCase):
    def test_real_form_save_updates_source_and_preserves_portable(self):
        self.check_ui('edit')

    def test_table_cell_add_remove_and_save_preserves_last_edit(self):
        self.check_ui('tables')

    def test_busy_sidebar_and_selected_project_keep_theme_colors(self):
        self.check_ui('flash')

    def test_flat_tabs_and_external_source_repair_reload(self):
        self.check_ui('external')

    def test_settings_cancel_validation_save_and_catalog_switch(self):
        self.check_ui('settings')

    def test_preparation_materials_do_not_mix_with_runtime(self):
        self.check_ui('materials')

    def test_actual_portable_inventory_settings_and_preview(self):
        self.check_ui('portable')

    def test_resource_tree_preview_and_selection_preserve_source(self):
        self.check_ui('resources')

    def check_ui(self,mode):
        with tempfile.TemporaryDirectory(prefix='NTBox UI settings ') as directory:
            base=Path(directory);workspace=base/'Workspace';bundle=workspace/'Portables/Fixture';(bundle/'App').mkdir(parents=True)
            shutil.copy2(ROOT/'artifacts/runtime/native-zig/x64/registry_app.exe',bundle/'App/main.exe')
            config=initialize(bundle,'App/main.exe','Settings fixture')
            config.write_text(config.read_text().replace('payload = "."','payload = "App"').replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER'+chr(92)+'UISettingsFixture'])),encoding='utf-8')
            (bundle/'App/readme.txt').write_text('Workbench preview fixture',encoding='utf-8')
            (bundle/'.ntbox/registry/base.reg').write_text('Windows Registry Editor Version 5.00\n[HKEY_CURRENT_USER'+chr(92)+'UISettingsFixture]\n"Name"="Registry fixture value"\n',encoding='utf-8')
            package(config,'x64');pid=read(bundle/'.ntbox/project.json',portable=True)['project_id']
            project=workspace/'Lab/Fixture';project.mkdir(parents=True);write_new(project/'project.json',new_record('Settings fixture',project_id=pid),portable=False)
            (bundle/'.ntbox/state').mkdir(exist_ok=True);(bundle/'.ntbox/state/user-marker.txt').write_text('USER DATA',encoding='utf-8')
            (bundle/'.ntbox/logs').mkdir(exist_ok=True);(bundle/'.ntbox/logs/log-marker.txt').write_text('RUNTIME LOG',encoding='utf-8')
            (project/'captures').mkdir();(project/'captures/trace.txt').write_text('TRACE MATERIAL ONLY',encoding='utf-8')
            info=import_profile(project,bundle)
            if mode=='portable':
                path=project/'profile/ntbox.toml';path.write_text(path.read_text().replace('Settings fixture','STAGED ONLY'),encoding='utf-8')
                info=status(project,bundle)
            before={p.relative_to(bundle).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.rglob('*') if p.is_file()}
            parent=GUI.parent/'tests';parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=parent) as harness:
                exe=build_harness(harness);picture=base/'form.png'
                result=subprocess.run([str(exe),str(workspace),pid,str(picture),mode,*(['840','540'] if mode in ('tables','resources','portable') else [])],capture_output=True,timeout=35,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode,0,(picture.with_suffix('.png.error').read_text() if picture.with_suffix('.png.error').exists() else result.stderr))
            if mode=='portable':
                cli=ROOT / 'artifacts/cli/NTBox Projects CLI.exe'
                def actual(command,*extra):
                    reply=subprocess.run([str(cli),command,'--workspace',str(workspace),'--project-id',pid,*extra],capture_output=True,timeout=20)
                    self.assertEqual(reply.returncode,0,reply.stderr);return json.loads(reply.stdout.decode('utf-8-sig'))
                inspected=actual('portable-inspect')
                self.assertEqual({r['Path'] for r in inspected['Files']},set(before))
                fields={r['Key']:r for r in inspected['Settings']}
                self.assertEqual(fields['application.id']['Value'],'Settings fixture')
                self.assertEqual(fields['application.bootstrap']['Value'],'launcher')
                self.assertIn('По умолчанию',fields['application.bootstrap']['Origin'])
                decoded=actual('portable-read','--file','.ntbox/base.bin')
                self.assertIn('NBS1',decoded['Format'])
                denied=actual('portable-read','--file','../outside.txt');self.assertEqual(denied['Status'],'Не прочитано')
            updated=status(project,bundle)
            if mode in ('flash','settings','resources','portable','materials'):
                self.assertEqual(updated['revision'],info['revision'])
            elif mode=='external':
                self.assertEqual(updated['settings']['application.id'],'External source edit')
            elif mode=='edit':
                self.assertEqual(updated['settings']['application.id'],'Settings UI roundtrip')
                self.assertEqual(updated['settings']['application.arguments'],info['settings']['application.arguments'])
            else:
                self.assertEqual(updated['settings']['application.arguments'],['one argument with spaces'])
                self.assertEqual(updated['settings']['redirects'],[{'source':'C:/NTBoxUIFixture/Data','target':'.ntbox/state/ui-data'}])
                self.assertEqual(updated['settings']['registry.owned_keys'],info['settings']['registry.owned_keys']+['HKEY_CURRENT_USER'+chr(92)+'UISecond'])
            self.assertNotIn('[processes]',updated['text']);self.assertNotIn('[diagnostics]',updated['text'])
            self.assertTrue(picture.is_file())
            self.assertEqual(before,{p.relative_to(bundle).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.rglob('*') if p.is_file()})
