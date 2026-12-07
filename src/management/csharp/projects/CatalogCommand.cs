using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;

namespace NTBox.Projects {
    public static class CatalogCommand {
        public static object Run(string[] args) {
            string command=args.Length==0?"list":args[0];var options=new Dictionary<string,string>();
            for(int i=1;i<args.Length;i++) {
                string key=args[i];if(!key.StartsWith("--",StringComparison.Ordinal)||options.ContainsKey(key))throw new ArgumentException("Неизвестный или повторный параметр: "+key);
                if(new[]{"--workspace","--lab","--portables","--name","--project-id","--path","--file","--input","--revision","--preview-id","--backend","--python"}.Contains(key)&&i+1<args.Length)options.Add(key,args[++i]);
                else throw new ArgumentException("Неизвестный параметр или нет значения: "+key);
            }
            string specific=command.StartsWith("prepare-",StringComparison.Ordinal)?"--project-id --input --backend --python":command=="archive"?"--project-id":command.StartsWith("profile-",StringComparison.Ordinal)?"--project-id --path --file --input --revision --preview-id --backend --python":command=="materials-list"?"--project-id":command=="materials-read"?"--project-id --file":command=="materials-add"?"--project-id --input":command=="create"?"--name":command=="from-portable"?"--path":command=="portable-inspect"?"--project-id":command=="portable-read"?"--project-id --file":command=="connect"?"--project-id --path":command=="restore"?"--project-id":"";
            foreach(string key in options.Keys)if(!new[]{"--workspace","--lab","--portables"}.Contains(key)&&!specific.Split(' ').Contains(key))throw new ArgumentException("Параметр не подходит для команды: "+key);
            string settingsFile=WorkspaceSettings.FilePath(Get(options,"--workspace",null));
            if(command=="settings-save") {var saved=WorkspaceSettings.Save(settingsFile,Require(options,"--lab"),Require(options,"--portables"));return new {success=true,path=settingsFile,lab=saved.Lab,portables=saved.Portables};}
            var defaults=Catalog.Default(Get(options,"--workspace",null));var catalog=new Catalog(Get(options,"--lab",defaults.Lab),Get(options,"--portables",defaults.Portables));
            if(command=="settings-show")return new {path=settingsFile,lab=catalog.Lab,portables=catalog.Portables};
            if(command=="archive")return new {success=true,path=catalog.Archive(Require(options,"--project-id"))};
            if(command.StartsWith("prepare-",StringComparison.Ordinal)) {
                string id=Guid.Parse(Require(options,"--project-id")).ToString("D");
                var p=catalog.Scan().projects.FirstOrDefault(x=>x.project_id==id);
                if(p==null||p.lab_paths.Count!=1)throw new ArgumentException("Выберите единственный проект Lab.");
                return new {success=true,result=WorkingProfile.Prepare(command.Substring(8),p.lab_paths[0],options)};
            }
            if(command=="materials-list"||command=="materials-read"||command=="materials-add") {
                string id=Guid.Parse(Require(options,"--project-id")).ToString("D");var p=catalog.Scan().projects.FirstOrDefault(x=>x.project_id==id);
                if(p==null||p.lab_paths.Count!=1)throw new ArgumentException("Выберите единственный проект Lab.");
                if(command=="materials-read")return ProjectMaterials.Read(p.lab_paths[0],id,Require(options,"--file"));
                if(command=="materials-add")return ProjectMaterials.Add(p.lab_paths[0],id,Require(options,"--input"));
                return ProjectMaterials.List(p.lab_paths[0],id);
            }
            if(command=="portable-inspect"||command=="portable-read") {
                string id=Guid.Parse(Require(options,"--project-id")).ToString("D");var p=catalog.Scan().projects.FirstOrDefault(x=>x.project_id==id);
                if(p==null||p.portable==null||!p.portable.available)throw new ArgumentException("Портативка не подключена или недоступна.");
                if(command=="portable-read")return ConnectedPortable.Preview(p.portable.path,id,Require(options,"--file"));
                return ConnectedPortable.Read(p.portable.path,id);
            }
            if(command.StartsWith("profile-",StringComparison.Ordinal)) {
                string id=Guid.Parse(Require(options,"--project-id")).ToString("D"),path=Path.GetFullPath(Require(options,"--path")).TrimEnd(Path.DirectorySeparatorChar);
                var p=catalog.Scan().projects.FirstOrDefault(x=>x.project_id==id);
                if(p==null||p.lab_paths.Count!=1||(p.portable==null||!p.portable.available||!p.portable.path.TrimEnd(Path.DirectorySeparatorChar).Equals(path,StringComparison.OrdinalIgnoreCase)))throw new ArgumentException("Выберите проект Lab и подключённую к нему сборку.");
                if(command=="profile-composition"&&options.ContainsKey("--input")) {
                    var input=Catalog.Json().DeserializeObject(File.ReadAllText(options["--input"])) as Dictionary<string,object>;
                    if(input!=null&&input.ContainsKey("action")&&Convert.ToString(input["action"])=="build")catalog.Connect(id,path);
                }
                return new {success=true,result=WorkingProfile.Run(command.Substring(8),p.lab_paths[0],path,options)};
            }
            if(command=="help")return new {format="ntbox-project-commands",version=1,commands=new[]{"prepare-status --project-id UUID","prepare-configure|before|install|installed|after|runtime|selection|trace-import|build --project-id UUID --input JSON_REQUEST","archive --project-id UUID","list","materials-list --project-id UUID","materials-read --project-id UUID --file RELATIVE","materials-add --project-id UUID --input FILE","portable-inspect --project-id UUID","portable-read --project-id UUID --file RELATIVE","settings-show","settings-save --lab LAB --portables PORTABLES","create --name NAME","from-portable --path BUNDLE","connect --project-id UUID --path BUNDLE","restore --project-id UUID","profile-composition --input JSON_REQUEST","profile-status","profile-import [--revision REV]","profile-read --file RELATIVE","profile-save --file RELATIVE --input UTF8_FILE --revision REV","profile-settings --input JSON_PATCH --revision REV","profile-preview","profile-apply --preview-id ID","profile-recover --preview-id ID"},profile_options="--project-id UUID --path BUNDLE [--backend SCRIPT --python EXE]",roots="--workspace ROOT or --lab LAB --portables PORTABLES",note="Working profile and backups stay in Lab. No application launch or host integration."};
            if(command=="list")return catalog.Scan();
            if(command=="create")return new {success=true,path=catalog.Create(Require(options,"--name"))};
            if(command=="from-portable") {string path=catalog.FromPortable(Require(options,"--path"));return new {success=true,path=path,project_id=Catalog.ReadRecord(Path.Combine(path,"project.json"),false).project_id};}
            if(command=="restore")return new {success=true,path=catalog.Restore(Require(options,"--project-id"))};
            if(command=="connect")return new {success=true,identity=catalog.Connect(Require(options,"--project-id"),Require(options,"--path"))};
            throw new ArgumentException("Неизвестная команда каталога: "+command);
        }
        static string Get(Dictionary<string,string> items,string key,string fallback) {string value;return items.TryGetValue(key,out value)?value:fallback;}
        static string Require(Dictionary<string,string> items,string key) {string value=Get(items,key,null);if(String.IsNullOrWhiteSpace(value))throw new ArgumentException("Требуется "+key);return value;}
    }
}
