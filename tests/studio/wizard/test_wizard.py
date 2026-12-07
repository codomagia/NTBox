"""Run native WPF through the real file-only preparation cycle, without installing anything."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
GUI = ROOT / 'artifacts/studio/wizard/NTBox Studio exp 2.0.0.exe'
CLI = ROOT / 'artifacts/cli/NTBox Projects CLI.exe'

HARNESS = r'''
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using NTBox.Projects;
using NTBox.ProjectStudio;
class Harness {
 static WizardWindow view;
 static object Get(string name){return typeof(WizardWindow).GetField(name,BindingFlags.Instance|BindingFlags.NonPublic).GetValue(view);}
 static T Find<T>(DependencyObject root,string id) where T:DependencyObject {
  if(root is T&&AutomationProperties.GetAutomationId(root)==id)return (T)root;
  for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){var found=Find<T>(VisualTreeHelper.GetChild(root,i),id);if(found!=null)return found;}
  return null;
 }
 static T Control<T>(string id) where T:DependencyObject {var x=Find<T>(view.Window,id);if(x==null)throw new Exception("Missing "+id);return x;}
 static void Check(bool ok,string message){if(!ok)throw new Exception(message);}
 static async Task Ready(){for(int i=0;i<1500;i++){await Task.Delay(25);if(!(bool)Get("busy")&&Get("state")!=null){await Task.Delay(60);return;}}throw new Exception("Timeout");}
 static async Task Click(string id){var b=Control<Button>(id);Check(b.IsEnabled,"Disabled "+id);b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Ready();}
 static void Shot(string file){view.Window.UpdateLayout();var v=(FrameworkElement)view.Window.Content;var image=new RenderTargetBitmap((int)v.ActualWidth,(int)v.ActualHeight,96,96,PixelFormats.Pbgra32);image.Render(v);var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(image));using(var stream=new FileStream(file,FileMode.CreateNew))png.Save(stream);}
 [STAThread] static int Main(string[] args){var app=new Application();view=new WizardWindow(new Catalog(Path.Combine(args[0],"Lab"),Path.Combine(args[0],"Portables")),args[1],Path.Combine(args[0],".studio/settings.json"));view.Window.ContentRendered+=async(s,e)=>{
  try {
   await Ready();Shot(Path.Combine(args[0],"before.png"));
   Check(!Control<Button>("wizard.next").IsEnabled,"Next before snapshot must be blocked");
   var mode=Control<CheckBox>("wizard.snapshot.expanded");Check(mode.IsChecked==false,"Standard scan is the default");
   mode.IsChecked=true;
   var modeRoots=(TextBox)typeof(WizardWindow).GetField("rootsBox",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(view);
   Check(modeRoots.Text.Contains(":\\"),"Expanded mode lists fixed volumes");
   Shot(Path.Combine(args[0],"expanded.png"));mode.IsChecked=false;
   var expand=Find<Expander>(view.Window,""); // Explicit snapshot settings stay collapsed by default.
   foreach(var box in new[]{"wizard.snapshot.roots","wizard.snapshot.registry"}){
    var field=(TextBox)typeof(WizardWindow).GetField(box.EndsWith("roots")?"rootsBox":"registryBox",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(view);
    field.Text=box.EndsWith("roots")?Path.Combine(args[0],"Host"):"[]";
   }
   Control<TextBox>("wizard.name").Text="Native WPF fixture";
   await Click("wizard.snapshot.before");
   Check((int)Get("step")==1,"Before advances to installation");Check(!Control<Button>("wizard.next").IsEnabled,"Explicit installation completion required");
   var dir=Path.Combine(args[0],"Host/Application");Directory.CreateDirectory(dir);File.Copy(args[2],Path.Combine(dir,"main.exe"));File.WriteAllText(Path.Combine(dir,"data.txt"),"fixture content");
   await Click("wizard.installed");Check(!Control<Button>("wizard.next").IsEnabled,"Second snapshot required");
   await Click("wizard.snapshot.after");await Click("wizard.next");
   var table=Control<DataGrid>("wizard.resources");Check(table.Columns.Count==6,"Two evidence and two flag columns");
   var row=table.Items.Cast<PreparationResource>().Single();Check(!row.collect&&!row.virtualize,"No hidden selection");row.collect=true;row.virtualize=true;
   await Click("wizard.selection.save");Shot(Path.Combine(args[0],"selection.png"));
   await Click("wizard.next");Control<TextBox>("wizard.build.exe").Text=Path.Combine(dir,"main.exe");Control<TextBox>("wizard.build.destination").Text=Path.Combine(args[0],"Portables/Fixture");
   await Click("wizard.build");
   Check(Directory.Exists(Path.Combine(args[0],"Portables/Fixture")),"Real portable created");Shot(Path.Combine(args[0],"result.png"));
   File.WriteAllText(Path.Combine(args[0],"ui-pass.txt"),"native before/install/after/selection/build PASS");view.Window.Close();
  }catch(Exception error){File.WriteAllText(Path.Combine(args[0],"ui-error.txt"),error.ToString()+"\n"+((TextBlock)Get("status")).Text);app.Shutdown(1);}
 };return app.Run(view.Window);}
}
'''


@unittest.skipUnless(os.name == 'nt' and GUI.is_file(), 'Build WPF first')
class WizardTests(unittest.TestCase):
    def test_native_file_only_preparation_and_headless_status(self):
        evidence = os.environ.get('NTBOX_WIZARD_EVIDENCE')
        if evidence:
            base = Path(evidence); base.mkdir(parents=True, exist_ok=False)
        else:
            temp = tempfile.TemporaryDirectory(prefix='NTBox WPF wizard ')
            self.addCleanup(temp.cleanup); base = Path(temp.name)
        (base / 'Host').mkdir()
        def cli(*args):
            result = subprocess.run([str(CLI), *map(str,args), '--workspace', str(base)], capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            value = json.loads(result.stdout.decode('utf-8-sig')); self.assertEqual(result.returncode, 0, value); return value
        project = Path(cli('create','--name','Новый проект')['path'])
        pid = json.loads((project / 'project.json').read_text())['project_id']
        parent=GUI.parent/'tests';parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as folder:
            folder=Path(folder);source=folder/'WizardHarness.cs';source.write_text(HARNESS,encoding='utf-8');shutil.copy2(GUI,folder/GUI.name)
            compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
            refs=Path(os.environ['ProgramFiles(x86)'])/'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
            names=('mscorlib','System','System.Core','System.Xaml','WindowsBase','PresentationCore','PresentationFramework')
            exe=folder/'WizardHarness.exe'
            compiled=subprocess.run([str(compiler),'/noconfig','/nologo','/utf8output','/target:exe','/nostdlib+','/out:'+str(exe),'/reference:'+str(folder/GUI.name),*['/reference:'+str(refs/(n+'.dll')) for n in names],str(source)],capture_output=True)
            self.assertEqual(compiled.returncode,0,compiled.stdout.decode('utf-8-sig'))
            result=subprocess.run([str(exe),str(base),pid,str(ROOT/'artifacts/runtime/native-zig/x64/registry_app.exe')],capture_output=True,timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode,0,(base/'ui-error.txt').read_text() if (base/'ui-error.txt').exists() else result.stderr)
        state=cli('prepare-status','--project-id',pid)['result']
        self.assertTrue(state['output']);self.assertFalse(state['output']['portability_validated'])
        self.assertTrue((base/'Portables/Fixture/Start.exe').is_file())
        portable=json.loads((base/'Portables/Fixture/.ntbox/project.json').read_text())
        self.assertEqual(portable['project_id'],pid)
        archived=cli('archive','--project-id',pid)
        self.assertTrue(Path(archived['path']).exists());self.assertFalse(project.exists())
        self.assertTrue((base/'Portables/Fixture/Start.exe').is_file())
