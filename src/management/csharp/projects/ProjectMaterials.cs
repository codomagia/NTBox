using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using NTBox.Inspection;

namespace NTBox.Projects {
    public sealed class MaterialRow {
        public string path {get;set;} public string category {get;set;}
        public long bytes {get;set;} public string size {get{return Inspector.Size(bytes);}}
    }
    public sealed class MaterialList {
        public List<MaterialRow> files=new List<MaterialRow>();
        public List<string> issues=new List<string>();
    }
    // Evidence is never an implicit runtime resource. Adding it copies bytes only.
    public static class ProjectMaterials {
        static readonly string[] Roots={"captures","analysis","runs"};
        static void Ordinary(string path) {
            for(string p=Path.GetFullPath(path);p!=null;p=Path.GetDirectoryName(p))
                if((File.Exists(p)||Directory.Exists(p))&&(File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)throw new IOException("Ссылочный путь не используется: "+p);
        }
        static string Project(string root,string id) {
            root=Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar);Ordinary(root);
            if(Catalog.ReadRecord(Path.Combine(root,"project.json"),false).project_id!=id)throw new InvalidOperationException("ID проекта Lab изменился.");return root;
        }
        static string Material(string root,string file) {
            string clean=(file??"").Replace('\\','/');
            if(!Roots.Any(r=>clean.StartsWith(r+"/",StringComparison.Ordinal)))throw new IOException("Выберите материал из captures, analysis или runs.");
            return Inspector.Local(root,clean);
        }
        public static MaterialList List(string root,string id) {
            root=Project(root,id);var result=new MaterialList();
            Action<string,string> walk=null;walk=(folder,category)=>{
                try {
                    Ordinary(folder);if(!Directory.Exists(folder))return;
                    foreach(string file in Directory.EnumerateFileSystemEntries(folder)) {
                        try {Ordinary(file);if(Directory.Exists(file))walk(file,category);else result.files.Add(new MaterialRow {path=file.Substring(root.Length+1).Replace('\\','/'),category=category,bytes=new FileInfo(file).Length});}
                        catch(Exception error){result.issues.Add(error.Message);}
                    }
                }catch(Exception error){result.issues.Add(error.Message);}
            };
            string[] names={"Снимки и трассы","Анализ и отбор","Отчёты операций"};for(int i=0;i<Roots.Length;i++)walk(Path.Combine(root,Roots[i]),names[i]);
            result.files=result.files.OrderBy(f=>f.path,StringComparer.OrdinalIgnoreCase).ToList();return result;
        }
        public static PreviewInfo Read(string root,string id,string file) {
            root=Project(root,id);Material(root,file);return Inspector.Preview(root,file);
        }
        public static object Add(string root,string id,string source) {
            root=Project(root,id);source=Path.GetFullPath(source);Ordinary(source);
            if(!File.Exists(source))throw new FileNotFoundException("Материал не найден.",source);
            string parent=Inspector.Local(root,"captures/imported");Directory.CreateDirectory(parent);Ordinary(parent);
            if(Path.GetFileName(source).Equals(".ntbox-origin.json",StringComparison.OrdinalIgnoreCase))throw new IOException("Это имя зарезервировано для описания происхождения.");
            string token=Guid.NewGuid().ToString("N"),stage=Path.Combine(parent,".copy-"+token),target=Path.Combine(parent,token);
            Directory.CreateDirectory(stage);string name=Path.GetFileName(source),copy=Path.Combine(stage,name);string hash;
            try {
                using(var input=new FileStream(source,FileMode.Open,FileAccess.Read,FileShare.Read))
                using(var output=new FileStream(copy,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                using(var sha=SHA256.Create()) {
                    byte[] buffer=new byte[1024*1024];int n;
                    while((n=input.Read(buffer,0,buffer.Length))>0){output.Write(buffer,0,n);sha.TransformBlock(buffer,0,n,null,0);}
                    sha.TransformFinalBlock(new byte[0],0,0);hash=BitConverter.ToString(sha.Hash).Replace("-","").ToLowerInvariant();
                }
                string relative="captures/imported/"+token+"/"+name;
                var provenance=new {format="ntbox-material-origin",version=1,project_id=id,source=source,path=relative,sha256=hash,bytes=new FileInfo(copy).Length,added_utc=DateTime.UtcNow.ToString("o")};
                // The original name can itself be origin.json; keep metadata separate.
                File.WriteAllText(Path.Combine(stage,".ntbox-origin.json"),Catalog.Json().Serialize(provenance),new UTF8Encoding(false));
                Project(root,id);Directory.Move(stage,target);return provenance;
            }catch {
                // Only our two exact temporary files, never source material or a tree.
                Ordinary(stage);foreach(string file in new[]{copy,Path.Combine(stage,".ntbox-origin.json")})if(File.Exists(file))File.Delete(file);
                if(Directory.Exists(stage)&&!Directory.EnumerateFileSystemEntries(stage).Any())Directory.Delete(stage);throw;
            }
        }
    }
}
