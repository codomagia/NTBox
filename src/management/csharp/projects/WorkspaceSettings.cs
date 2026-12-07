using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace NTBox.Projects {
    public sealed class WorkspacePreferences {
        public string format="ntbox-studio-settings";
        public int version=1;
        public string lab {get;set;}
        public string portables {get;set;}
    }
    public static class WorkspaceSettings {
        public static string FilePath(string workspace) {return Path.Combine(Path.GetFullPath(workspace??Catalog.DefaultWorkspace()),".studio","settings.json");}
        public static WorkspacePreferences Load(string file) {
            if(!File.Exists(file))return null;
            if(new FileInfo(file).Length>16384)throw new InvalidDataException("Слишком большой файл настроек Studio: "+file);
            string raw=File.ReadAllText(file,Encoding.UTF8);var fields=Catalog.Json().DeserializeObject(raw) as Dictionary<string,object>;
            if(fields==null||fields.Count!=4||!fields.ContainsKey("format")||!fields.ContainsKey("version")||!fields.ContainsKey("lab")||!fields.ContainsKey("portables")||!(fields["format"] is string)||!(fields["version"] is int)||!(fields["lab"] is string)||!(fields["portables"] is string))throw new InvalidDataException("Некорректные поля настроек Studio: "+file);
            var value=Catalog.Json().Deserialize<WorkspacePreferences>(raw);
            if(value.format!="ntbox-studio-settings"||value.version!=1)throw new InvalidDataException("Несовместимый формат настроек Studio: "+file);
            Validate(value.lab,value.portables);return value;
        }
        static Catalog Validate(string lab,string portables) {
            foreach(string path in new[]{lab,portables}) {
                if(String.IsNullOrWhiteSpace(path)||!Path.IsPathRooted(path)||Path.GetPathRoot(path).Length<3)throw new ArgumentException("Укажите полный путь к каждой папке.");
                if(File.Exists(path))throw new ArgumentException("Вместо папки выбран файл: "+path);
            }
            return new Catalog(lab,portables);
        }
        public static Catalog Save(string file,string lab,string portables) {
            var catalog=Validate(lab,portables);
            var value=new WorkspacePreferences {lab=catalog.Lab,portables=catalog.Portables};
            string directory=Path.GetDirectoryName(Path.GetFullPath(file)),temporary=file+"."+Guid.NewGuid().ToString("N")+".tmp";
            Directory.CreateDirectory(directory);
            try {
                using(var stream=new FileStream(temporary,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                using(var writer=new StreamWriter(stream,new UTF8Encoding(false)))writer.Write(Catalog.Json().Serialize(value));
                if(File.Exists(file))File.Replace(temporary,file,null);else File.Move(temporary,file);
            }finally {if(File.Exists(temporary))File.Delete(temporary);}
            return catalog;
        }
    }
}
