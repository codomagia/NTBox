using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace NTBox.Projects {
    public sealed class ProjectRecord {
        public string format {get;set;}
        public int version {get;set;}
        public string project_id {get;set;}
        public string name {get;set;}
        public string created_utc {get;set;}
        public string build_id {get;set;}
    }
    public sealed class BundleLocation {
        public string path {get;set;}
        public string build_id {get;set;}
        public bool available {get;set;}
        public bool external {get;set;}
    }
    public sealed class ProjectItem {
        public string project_id {get;set;}
        public string name {get;set;}
        public List<string> lab_paths=new List<string>();
        public BundleLocation portable {get;set;}
        public bool connection_required {get;set;}
        public bool conflict {get {return lab_paths.Count>1;}}
        public string status {get {return conflict?"Конфликт ID в Lab":lab_paths.Count==0?"Без материалов Lab":portable!=null&&portable.available?"Портативка подключена":"Подготовка проекта";}}
    }
    public sealed class CatalogResult {
        public string format="ntbox-project-catalog";
        public int version=2;
        public string lab_root {get;set;}
        public string portables_root {get;set;}
        public List<ProjectItem> projects=new List<ProjectItem>();
        public List<string> issues=new List<string>();
    }
    public sealed class Connection {
        public string project_id {get;set;}
        public string path {get;set;}
    }
    public sealed class ConnectionFile {
        public string format="ntbox-project-connections";
        public int version=2;
        public List<Connection> portables=new List<Connection>();
    }

    // Common management code: neither UI handlers nor the runtime own this catalog.
    public sealed class Catalog {
        public readonly string Lab,Portables;
        public Catalog(string lab,string portables) {
            Lab=Full(lab);Portables=Full(portables);
            if(Inside(Lab,Portables)||Inside(Portables,Lab))throw new ArgumentException("Lab и Portables должны быть разными, не вложенными папками.");
        }
        public static JavaScriptSerializer Json() {return new JavaScriptSerializer {MaxJsonLength=64*1024*1024,RecursionLimit=32};}
        static string Full(string path) {if(String.IsNullOrWhiteSpace(path))throw new ArgumentException("Пустой путь.");return Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar)+Path.DirectorySeparatorChar;}
        static bool Inside(string root,string path) {return Full(path).StartsWith(Full(root),StringComparison.OrdinalIgnoreCase);}
        static string Id(string value) {Guid id;if(!Guid.TryParseExact(value,"D",out id)||id==Guid.Empty)throw new InvalidDataException("Ожидается непустой UUID в формате xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx.");return id.ToString("D");}
        static string Name(string value) {value=(value??"").Trim();if(value.Length==0||value.Length>120||value.Any(Char.IsControl))throw new ArgumentException("Название должно содержать от 1 до 120 символов без управляющих знаков.");return value;}
        static string Read(string path) {if(new FileInfo(path).Length>128*1024)throw new InvalidDataException("Слишком большой файл метаданных: "+path);return File.ReadAllText(path,Encoding.UTF8);}
        static void Ordinary(string path) {
            string current=Path.GetFullPath(path);
            while(current!=null) {
                if((Directory.Exists(current)||File.Exists(current))&&(File.GetAttributes(current)&FileAttributes.ReparsePoint)!=0)throw new IOException("Ссылка или junction не используется: "+current);
                current=Path.GetDirectoryName(current);
            }
        }
        static void WriteNew(string path,object value) {
            Ordinary(path);
            using(var stream=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            using(var writer=new StreamWriter(stream,new UTF8Encoding(false)))writer.Write(Json().Serialize(value));
        }
        public static ProjectRecord ReadRecord(string file,bool portable) {
            Ordinary(file);string raw=Read(file);var fields=Json().DeserializeObject(raw) as Dictionary<string,object>;
            if(fields==null||!fields.ContainsKey("version")||!(fields["version"] is int)||!fields.ContainsKey("project_id")||!(fields["project_id"] is string)||!fields.ContainsKey("name")||!(fields["name"] is string)||(portable&&(!fields.ContainsKey("build_id")||!(fields["build_id"] is string))))throw new InvalidDataException("Некорректные типы полей проекта: "+file);
            var item=Json().Deserialize<ProjectRecord>(raw);
            if(item==null||item.format!=(portable?"ntbox-portable-project":"ntbox-project")||item.version!=1)throw new InvalidDataException("Несовместимый формат проекта: "+file);
            item.project_id=Id(item.project_id);item.name=Name(item.name);
            if(portable)item.build_id=Id(item.build_id);
            return item;
        }
        static ProjectRecord Record(string id,string name,bool portable) {return new ProjectRecord {format=portable?"ntbox-portable-project":"ntbox-project",version=1,project_id=Id(id),name=Name(name),created_utc=DateTime.UtcNow.ToString("o"),build_id=portable?Guid.NewGuid().ToString("D"):null};}
        public static string DefaultWorkspace() {
            string root=Environment.GetEnvironmentVariable("NTBOX_WORKSPACE_ROOT");if(!String.IsNullOrWhiteSpace(root))return Path.GetFullPath(root);
            for(var p=new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);p!=null;p=p.Parent)
                if(Directory.Exists(Path.Combine(p.FullName,"Lab"))&&Directory.Exists(Path.Combine(p.FullName,"Portables")))return p.FullName;
            return Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Workspace");
        }
        public static Catalog Default(string workspace) {
            string root=workspace??DefaultWorkspace();
            var saved=WorkspaceSettings.Load(WorkspaceSettings.FilePath(root));
            return new Catalog(Environment.GetEnvironmentVariable("NTBOX_LAB_ROOT")??(saved==null?Path.Combine(root,"Lab"):saved.lab),Environment.GetEnvironmentVariable("NTBOX_PORTABLES_ROOT")??(saved==null?Path.Combine(root,"Portables"):saved.portables));
        }
        string ConnectionsPath {get {return Path.Combine(Lab,".studio","connections.json");}}
        ConnectionFile Connections() {
            Ordinary(ConnectionsPath);
            if(!File.Exists(ConnectionsPath))return new ConnectionFile();
            string raw=Read(ConnectionsPath);var envelope=Json().DeserializeObject(raw) as Dictionary<string,object>;
            if(envelope==null||!envelope.ContainsKey("format")||!envelope.ContainsKey("version")||!(envelope["version"] is int)||!envelope.ContainsKey("portables"))throw new InvalidDataException("Неполный список внешних портативок.");
            var data=Json().Deserialize<ConnectionFile>(raw);
            if(data==null||data.format!="ntbox-project-connections"||data.version!=2||data.portables==null)throw new InvalidDataException("Несовместимый список внешних портативок.");
            var ids=new HashSet<string>(StringComparer.OrdinalIgnoreCase);var paths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var row in data.portables) {if(row==null)throw new InvalidDataException("Пустая связь портативки.");row.project_id=Id(row.project_id);if(String.IsNullOrWhiteSpace(row.path)||!Path.IsPathRooted(row.path))throw new InvalidDataException("Ожидается полный путь портативки.");row.path=Full(row.path);if(!ids.Add(row.project_id)||!paths.Add(row.path))throw new InvalidDataException("Один проект может иметь только одну связь с портативкой.");}
            return data;
        }
        void SaveConnections(ConnectionFile data) {
            string path=ConnectionsPath,temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
            try {WriteNew(temp,data);if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);}
            finally {if(File.Exists(temp))File.Delete(temp);}
        }
        IDisposable Lock() {
            Ordinary(Lab);Directory.CreateDirectory(Path.Combine(Lab,".studio"));Ordinary(Path.Combine(Lab,".studio"));
            string path=Path.Combine(Lab,".studio","catalog.lock");Ordinary(path);
            return new FileStream(path,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
        }
        static IEnumerable<string> Children(string root,List<string> issues) {
            if(!Directory.Exists(root))return new string[0];
            try {Ordinary(root);return Directory.GetDirectories(root).Where(p=>!Path.GetFileName(p).StartsWith(".",StringComparison.Ordinal)).OrderBy(p=>p,StringComparer.OrdinalIgnoreCase).ToArray();}
            catch(Exception e) {issues.Add(root+": "+e.Message);return new string[0];}
        }
        public CatalogResult Scan() {
            var result=new CatalogResult {lab_root=Lab,portables_root=Portables};
            var byId=new Dictionary<string,ProjectItem>(StringComparer.OrdinalIgnoreCase);
            Func<ProjectRecord,ProjectItem> ensure=r=>{ProjectItem item;if(!byId.TryGetValue(r.project_id,out item)) {item=new ProjectItem {project_id=r.project_id,name=r.name};byId.Add(r.project_id,item);}return item;};
            foreach(string folder in Children(Lab,result.issues)) {
                try {
                    Ordinary(folder);string file=Path.Combine(folder,"project.json");
                    if(File.Exists(file)) {var r=ReadRecord(file,false);var item=ensure(r);item.lab_paths.Add(Full(folder));item.name=r.name;}
                    else if(Directory.Exists(Path.Combine(folder,"runs")))result.issues.Add("Нет обязательного project.json: "+folder);
                }catch(Exception e){result.issues.Add(folder+": "+e.Message);}
            }
            var candidates=new Dictionary<string,List<BundleLocation>>(StringComparer.OrdinalIgnoreCase);
            var bindings=new Dictionary<string,Connection>(StringComparer.OrdinalIgnoreCase);
            bool connectionsValid=true;var paths=new Dictionary<string,Connection>(StringComparer.OrdinalIgnoreCase);
            foreach(string folder in Children(Portables,result.issues))paths[Full(folder)]=null;
            try {foreach(var row in Connections().portables){paths[row.path]=row;bindings[row.project_id]=row;}}
            catch(Exception e){connectionsValid=false;result.issues.Add(e.Message);}
            foreach(var entry in paths) {
                string folder=entry.Key;
                try {
                    if(!Directory.Exists(folder)) {
                        if(entry.Value!=null)ensure(Record(entry.Value.project_id,Path.GetFileName(folder.TrimEnd(Path.DirectorySeparatorChar)),false)).portable=new BundleLocation {path=folder,available=false,external=!Inside(Portables,folder)};
                        continue;
                    }
                    Ordinary(folder);string file=Path.Combine(folder,".ntbox","project.json");
                    if(!File.Exists(file)) {
                        if(File.Exists(Path.Combine(folder,"ntbox.toml")))result.issues.Add("Нет обязательного .ntbox/project.json: "+folder);
                        if(entry.Value!=null)result.issues.Add("Внешняя портативка потеряла ID: "+folder);
                        continue;
                    }
                    var r=ReadRecord(file,true);
                    if(entry.Value!=null&&r.project_id!=entry.Value.project_id) {result.issues.Add("ID внешней портативки изменился: "+folder);continue;}
                    var item=ensure(r);var location=new BundleLocation {path=folder,build_id=r.build_id,available=File.Exists(Path.Combine(folder,"ntbox.toml")),external=!Inside(Portables,folder)};
                    List<BundleLocation> list;if(!candidates.TryGetValue(r.project_id,out list))candidates[r.project_id]=list=new List<BundleLocation>();list.Add(location);
                    if(entry.Value!=null)item.portable=location;
                }catch(Exception e){result.issues.Add(folder+": "+e.Message);}
            }
            foreach(var pair in candidates)if(!bindings.ContainsKey(pair.Key)) {
                var item=byId[pair.Key];if(connectionsValid&&pair.Value.Count==1)item.portable=pair.Value[0];
                else {item.connection_required=true;result.issues.Add(connectionsValid?"Найдено несколько копий портативки для "+item.name+". Подключите одну явно; автоматический выбор отключён.":"Связь для "+item.name+" не выбрана: сначала исправьте индекс подключений.");}
            }
            foreach(var pair in bindings) {ProjectItem item;if(byId.TryGetValue(pair.Key,out item)&&item.portable==null){item.portable=new BundleLocation {path=pair.Value.path,available=false,external=!Inside(Portables,pair.Value.path)};}}
            result.projects=byId.Values.OrderBy(x=>x.name,StringComparer.CurrentCultureIgnoreCase).ThenBy(x=>x.project_id).ToList();
            foreach(var item in result.projects)if(item.conflict)result.issues.Add("Два проекта Lab имеют один ID: "+item.project_id+". Автоматический выбор отключён.");
            return result;
        }
        ProjectItem Project(string id,bool requireLab) {
            id=Id(id);var p=Scan().projects.FirstOrDefault(x=>x.project_id==id);
            if(p==null||(requireLab&&p.lab_paths.Count==0))throw new InvalidOperationException("Проект не найден в Lab.");
            if(p.conflict)throw new InvalidOperationException("Сначала устраните конфликт ID в Lab.");return p;
        }
        string CreateInternal(string name,string id) {
            name=Name(name);id=Id(id);
            if(Scan().projects.Any(p=>p.project_id==id&&p.lab_paths.Count>0))throw new InvalidOperationException("Проект с этим ID уже есть в Lab.");
            string folder=Path.Combine(Lab,"project-"+id.Substring(0,8));
            if(!Inside(Lab,folder)||Full(folder)==Lab)throw new InvalidOperationException("Проект должен быть внутри Lab.");
            Ordinary(folder);
            if(Directory.Exists(folder))throw new IOException("Папка уже существует.");
            Directory.CreateDirectory(folder);WriteNew(Path.Combine(folder,"project.json"),Record(id,name,false));
            // Create lazily used project containers; never copy payload/state/traces here implicitly.
            foreach(string leaf in new[]{"profile","captures","analysis","runs","backups"}) {Ordinary(Path.Combine(folder,leaf));Directory.CreateDirectory(Path.Combine(folder,leaf));}
            return folder;
        }
        public string Archive(string id) {
            using(Lock()) {
                var p=Project(id,true);string source=p.lab_paths[0];Ordinary(source);
                string archive=Path.Combine(Lab,".archive");Ordinary(archive);Directory.CreateDirectory(archive);
                string destination=Path.Combine(archive,id+"-"+Guid.NewGuid().ToString("N"));
                // Do not move a project while a preparation helper owns its lock.
                string file=Path.Combine(source,"preparation","operation.lock");
                if(File.Exists(file))using(var stream=new FileStream(file,FileMode.Open,FileAccess.ReadWrite,FileShare.None)){}
                Directory.Move(source,destination);return destination;
            }
        }
        public string Create(string name) {using(Lock())return CreateInternal(name,Guid.NewGuid().ToString("D"));}
        public string Restore(string id) {using(Lock()){var p=Project(id,false);if(p.lab_paths.Count>0)throw new InvalidOperationException("Проект уже существует в Lab.");return CreateInternal(p.name,p.project_id);}}
        public string FromPortable(string bundle) {
            using(Lock()) {
                string folder=Full(bundle);Ordinary(folder);
                if(Inside(Lab,folder)||Inside(folder,Lab))throw new InvalidOperationException("Портативка и Lab должны быть раздельными папками.");
                if(!File.Exists(Path.Combine(folder,"ntbox.toml")))throw new InvalidOperationException("Выберите готовую портативку NTBox с ntbox.toml и .ntbox/project.json.");
                string file=Path.Combine(folder,".ntbox","project.json");Ordinary(file);
                if(!File.Exists(file))throw new InvalidOperationException("В папке нет .ntbox/project.json. Нужна готовая портативка NTBox с существующим Project ID.");
                using(var lease=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                    var record=ReadRecord(file,true);var data=Connections();
                    var previous=data.portables.FirstOrDefault(x=>Full(x.path)==folder);
                    if(previous!=null&&previous.project_id!=record.project_id)throw new InvalidOperationException("Внешний путь уже связан с другим ID. Проверьте прежнюю связь.");
                    var existing=Scan().projects.FirstOrDefault(x=>x.project_id==record.project_id);
                    if(existing!=null&&existing.conflict)throw new InvalidOperationException("Сначала устраните конфликт ID в Lab.");
                    string target=existing!=null&&existing.lab_paths.Count==1?existing.lab_paths[0]:Path.Combine(Lab,"project-"+record.project_id.Substring(0,8));
                    bool create=existing==null||existing.lab_paths.Count==0;string stage=null,ownRecord=null;bool published=false;
                    if(create) {
                        Ordinary(target);if(Directory.Exists(target)||File.Exists(target))throw new IOException("Папка проекта уже занята.");
                        stage=Path.Combine(Lab,".project-import-"+Guid.NewGuid().ToString("N"));Ordinary(stage);
                    }
                    try {
                        if(create) {
                            Directory.CreateDirectory(stage);var metadata=Record(record.project_id,record.name,false);ownRecord=Json().Serialize(metadata);
                            WriteNew(Path.Combine(stage,"project.json"),metadata);
                            foreach(string leaf in new[]{"profile","captures","analysis","runs","backups"})Directory.CreateDirectory(Path.Combine(stage,leaf));
                            if(!Inside(Lab,target)||Full(target)==Lab)throw new IOException("Путь проекта вне Lab.");
                            Directory.Move(stage,target);published=true;
                        }
                        data.portables.RemoveAll(x=>x.project_id==record.project_id);
                        data.portables.Add(new Connection {project_id=record.project_id,path=folder});SaveConnections(data);
                        return Full(target);
                    }catch {
                        // Remove only our known metadata/empty containers; never recursively delete.
                        string cleanup=published?target:stage;
                        if(create&&cleanup!=null&&Inside(Lab,cleanup)&&Full(cleanup)!=Lab&&Directory.Exists(cleanup)) {
                            Ordinary(cleanup);string metadata=Path.Combine(cleanup,"project.json");
                            if(File.Exists(metadata)&&Read(metadata)==ownRecord)File.Delete(metadata);
                            foreach(string leaf in new[]{"profile","captures","analysis","runs","backups"}) {string path=Path.Combine(cleanup,leaf);Ordinary(path);if(Directory.Exists(path)&&!Directory.EnumerateFileSystemEntries(path).Any())Directory.Delete(path);}
                            if(!Directory.EnumerateFileSystemEntries(cleanup).Any())Directory.Delete(cleanup);
                        }
                        throw;
                    }
                }
            }
        }
        public ProjectRecord Connect(string id,string bundle) {
            using(Lock()) {
                var project=Project(id,true);string folder=Full(bundle);Ordinary(folder);
                if(Inside(Lab,folder)||Inside(folder,Lab))throw new InvalidOperationException("Портативка не должна находиться внутри Lab.");
                if(!File.Exists(Path.Combine(folder,"ntbox.toml"))||!Directory.Exists(Path.Combine(folder,".ntbox")))throw new InvalidOperationException("Выберите готовую папку NTBox с ntbox.toml и .ntbox.");
                // Validate the connection index before creating any identity file.
                var data=Connections();string file=Path.Combine(folder,".ntbox","project.json");ProjectRecord record;
                record=ReadRecord(file,true);
                if(record.project_id!=project.project_id)throw new InvalidOperationException("Портативка относится к другому проекту. Используйте «Из портативки…». ID и связь не изменены.");
                var previous=data.portables.FirstOrDefault(x=>Full(x.path)==folder);
                if(previous!=null&&previous.project_id!=project.project_id)throw new InvalidOperationException("Папка уже подключена к другому ID.");
                data.portables.RemoveAll(x=>x.project_id==project.project_id);
                data.portables.Add(new Connection {project_id=project.project_id,path=folder});SaveConnections(data);
                return record;
            }
        }
    }
}
