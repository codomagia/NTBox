using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

namespace NTBox.Projects {
    // Both WPF and Projects CLI call the same backend entry and protocol.
    public static class WorkingProfile {
        static string Quote(string value) {
            var s=new StringBuilder("\"");int slashes=0;
            foreach(char c in value) {if(c=='\\')slashes++;else {s.Append('\\',c=='"'?slashes*2+1:slashes);s.Append(c);slashes=0;}}
            s.Append('\\',slashes*2);return s.Append('"').ToString();
        }
        public static Dictionary<string,object> Run(string operation,string project,string bundle,Dictionary<string,string> options) {
            return Execute("project_profile.py",operation,project,bundle,options,180000);
        }
        public static Dictionary<string,object> Prepare(string operation,string project,Dictionary<string,string> options) {
            return Execute("preparation_backend.py",operation,project,null,options,7200000);
        }
        static Dictionary<string,object> Execute(string script,string operation,string project,string bundle,Dictionary<string,string> options,int timeout) {
            string root=AppDomain.CurrentDomain.BaseDirectory,backend=null,python=null;
            if(File.Exists(Path.Combine(root,"release.json"))) {backend=Path.Combine(root,"backend/tools/"+script);python=Path.Combine(root,"python/python.exe");}
            else {
                for(var p=new DirectoryInfo(root);p!=null;p=p.Parent)
                    if(File.Exists(Path.Combine(p.FullName,"src/management/tools/"+script))) {backend=Path.Combine(p.FullName,"src/management/tools/"+script);break;}
                python=Environment.GetEnvironmentVariable("NTBOX_STUDIO_PYTHON")??"python";
            }
            string value;if(options.TryGetValue("--backend",out value))backend=value;if(options.TryGetValue("--python",out value))python=value;
            if(backend==null||!File.Exists(backend))throw new IOException("Нужен полный комплект Studio с backend подготовки.");
            var args=new List<string> {"-X","utf8","-B",backend,operation,"--project",project};
            if(bundle!=null){args.Add("--bundle");args.Add(bundle);}
            foreach(string key in new[]{"--file","--input","--revision","--preview-id"})if(options.TryGetValue(key,out value)) {args.Add(key);args.Add(value);}
            var start=new ProcessStartInfo(python,String.Join(" ",args.Select(Quote))) {UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            using(var process=Process.Start(start)) {
                var stdout=process.StandardOutput.ReadToEndAsync();var stderr=process.StandardError.ReadToEndAsync();
                if(!process.WaitForExit(timeout)) {process.Kill();throw new IOException("Подготовка превысила время ожидания. Материалы сохранены в Lab.");}
                string text=stdout.GetAwaiter().GetResult(),error=stderr.GetAwaiter().GetResult();
                var result=Catalog.Json().Deserialize<Dictionary<string,object>>(text);
                if(result==null||!result.ContainsKey("success"))throw new IOException("Некорректный ответ backend: "+error);
                if(process.ExitCode!=0||!Convert.ToBoolean(result["success"]))throw new IOException(Convert.ToString(result.ContainsKey("error")?result["error"]:error));
                return (Dictionary<string,object>)result["result"];
            }
        }
    }
}
