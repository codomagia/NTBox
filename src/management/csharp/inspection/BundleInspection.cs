using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using NTBox.Studio;

namespace NTBox.Inspection {
    public sealed class SettingInfo {
        public string Key {get;set;} public string Value {get;set;}
        public string Type {get;set;} public string Origin {get;set;}
        public string Meaning {get;set;} public string Resolved {get;set;}
    }
    public sealed class FileInfoRow {
        public string Path {get;set;} public string Category {get;set;}
        public string Kind {get;set;} public long Bytes {get;set;}
        public string Size {get {return Inspector.Size(Bytes);}}
    }
    public sealed class GroupInfo {
        public string Name {get;set;} public int Files {get;set;} public long Bytes {get;set;}
        public string Size {get {return Inspector.Size(Bytes);}}
    }
    public sealed class PreviewInfo {
        public string Path {get;set;} public string Format {get;set;}
        public string Text {get;set;} public bool Truncated {get;set;}
        public string Status {get;set;} public int Keys {get;set;} public int Values {get;set;}
    }
    public sealed class InspectionInfo {
        public string Root {get;set;} public string Config {get;set;}
        public List<SettingInfo> Settings=new List<SettingInfo>();
        public List<FileInfoRow> Files=new List<FileInfoRow>();
        public List<GroupInfo> Groups=new List<GroupInfo>();
        public List<PreviewInfo> Sources=new List<PreviewInfo>();
        public List<string> Issues=new List<string>();
        public long Bytes {get;set;} public bool InventoryComplete {get;set;}
        public bool PlansMatch {get;set;}
    }
    // Read-only inspection used by the experimental window and its headless entry.
    // No runtime loading, host registry access, preparation or mutation occurs here.
    public static class Inspector {
        // NBS1 uses the same 128 MiB payload ceiling as the native state reader.
        const int PreviewLimit=128*1024, BinaryLimit=128*1024*1024+48;
        static readonly Encoding Utf16=new UnicodeEncoding(false,false,true);
        static readonly Encoding Utf8=new UTF8Encoding(false,true);
        static readonly Dictionary<string,object> Defaults=new Dictionary<string,object> {
            {"application.bootstrap","launcher"}, {"application.bootstrap_dll",null},
            {"application.bootstrap_module",null}, {"application.bootstrap_export",null},
            {"processes.restricted_token","box"}, {"processes.prefer_system32",false},
            {"diagnostics.file_trace","off"}, {"diagnostics.registry_trace","off"},
            {"diagnostics.file_trace_max_bytes",16777216}, {"diagnostics.registry_trace_max_bytes",16777216},
            {"registry.com_metadata",false}, {"com.registry_discovery",false},
            {"com.managed_registry_discovery",false}, {"com.classes",new object[0]},
            {"redirects",new object[0]}
        };
        static readonly Dictionary<string,string> Meanings=new Dictionary<string,string> {
            {"version","Версия формата настроек NTBox."},
            {"application.id","Название комплекта в настройках."},
            {"application.executable","Какую программу запускает бокс."},
            {"application.working_directory","Рабочая папка запущенной программы."},
            {"application.arguments","Родные аргументы приложения. Параметры, переданные Start, добавляются после них."},
            {"application.mode","portable — выбранные ресурсы локально; capture — наблюдение за хостом."},
            {"application.children","inherit — передавать runtime дочерним процессам; none — не передавать."},
            {"application.bootstrap","Способ подключения: launcher, export-proxy или named-export."},
            {"application.bootstrap_dll","Входная DLL для альтернативного подключения, если оно выбрано."},
            {"application.bootstrap_module","Модуль с выбранным экспортом для named-export."},
            {"application.bootstrap_export","Имя экспортируемой функции входа для named-export."},
            {"storage.payload","Исходные файлы самой программы."},
            {"storage.state","Изменяемые данные приложения и сохранённый виртуальный реестр."},
            {"storage.logs","Журналы обращений. Их объём показан отдельно от данных пользователя."},
            {"registry.snapshot","Исходный текстовый реестр, из которого подготовлена база."},
            {"registry.path_rules","JSON с правилами адаптации путей внутри реестровых значений."},
            {"registry.owned_keys","Ветки, которые профиль относит к виртуальному реестру."},
            {"registry.com_metadata","Разрешить выбранные метаданные COM при подготовке."},
            {"processes.restricted_token","box — внедрять runtime в ограниченные процессы; host — оставлять их нативными."},
            {"processes.prefer_system32","Предпочтение системных DLL по существующей политике процессов."},
            {"diagnostics.file_trace","Уровень файлового журнала: off, failures или all."},
            {"diagnostics.registry_trace","Уровень журнала реестра: off, failures или all."},
            {"diagnostics.file_trace_max_bytes","Лимит файлового журнала в байтах на процесс/запуск."},
            {"diagnostics.registry_trace_max_bytes","Лимит журнала реестра в байтах на процесс/запуск."},
            {"com.registry_discovery","Искать native COM-регистрации в подготовленных ресурсах."},
            {"com.managed_registry_discovery","Также учитывать managed COM при подготовке."},
            {"com.classes","Явно заданные COM-классы; автоматически найденные также смотрите в com.bin."},
            {"redirects","Список правил перенаправления папок."}
        };
        public static string Size(long bytes) {
            double n=bytes;string[] units={"Б","КБ","МБ","ГБ","ТБ"};int i=0;
            while(n>=1024 && i<units.Length-1){n/=1024;i++;}
            return n.ToString(i==0?"0":"0.##",CultureInfo.InvariantCulture)+" "+units[i];
        }
        static bool Under(string path,string parent) {
            return path.Equals(parent,StringComparison.OrdinalIgnoreCase) || path.StartsWith(parent.TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);
        }
        public static string Local(string root,string relative) {
            string full=Path.GetFullPath(Path.Combine(root,relative.Replace('/',Path.DirectorySeparatorChar)));
            if(Path.IsPathRooted(relative) || !Under(full,root))throw new IOException("Путь выходит за комплект: "+relative);
            for(string p=full;Under(p,root);p=Path.GetDirectoryName(p)) {
                if((File.Exists(p)||Directory.Exists(p)) && (File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)
                    throw new IOException("Ссылочный путь пропущен: "+relative);
                if(p.Equals(root,StringComparison.OrdinalIgnoreCase))break;
            }
            return full;
        }
        static string Relative(string root,string path) {return path.Substring(root.TrimEnd(Path.DirectorySeparatorChar).Length+1).Replace('\\','/');}
        static string Description(string key) {
            string text;if(Meanings.TryGetValue(key,out text))return text;
            if(key.StartsWith("redirects[",StringComparison.Ordinal))return key.EndsWith(".source",StringComparison.Ordinal)?"Логический путь, к которому обращается приложение.":"Физическое место внутри комплекта, куда перенаправляется обращение.";
            if(key.StartsWith("com.classes[",StringComparison.Ordinal))return "Параметр явно заданного COM-класса или его managed-зависимости.";
            return "Значение из конфигурации. Исходный ключ показан без переименования.";
        }
        static void Flatten(InspectionInfo result,string key,object value) {
            var table=value as Dictionary<string,object>;
            if(table!=null){foreach(var pair in table)Flatten(result,key.Length==0?pair.Key:key+"."+pair.Key,pair.Value);return;}
            var list=value as IList;
            if(list!=null && list.Count>0 && list[0] is Dictionary<string,object>){for(int i=0;i<list.Count;i++)Flatten(result,key+"["+i+"]",list[i]);return;}
            AddSetting(result,key,value,"Задано в ntbox.toml");
        }
        static void AddSetting(InspectionInfo result,string key,object value,string origin) {
            string type=value==null?"не задано":value is string?"строка":value is bool?"логическое":value is IList?"массив":"число";
            string text=value==null?"(не задано)":value is string?(string)value:Profile.Json().Serialize(value);
            string resolved="";
            if(value is string && (key=="application.executable" || key=="application.working_directory" || key=="application.bootstrap_dll" || key=="application.bootstrap_module" || key.StartsWith("storage.",StringComparison.Ordinal) || key=="registry.snapshot" || key=="registry.path_rules" || key.EndsWith(".target",StringComparison.Ordinal) || key.EndsWith(".server",StringComparison.Ordinal))) {
                try{resolved=Local(result.Root,(string)value);}catch(Exception e){resolved=e.Message;}
            } else if(value is string && key.EndsWith(".source",StringComparison.Ordinal))resolved=Environment.ExpandEnvironmentVariables((string)value);
            result.Settings.Add(new SettingInfo {Key=key,Value=text,Type=type,Origin=origin,Meaning=Description(key),Resolved=resolved});
        }
        public static InspectionInfo Read(string input) {
            string config=Path.GetFullPath(Directory.Exists(input)?Path.Combine(input,"ntbox.toml"):input);
            if(!Path.GetFileName(config).Equals("ntbox.toml",StringComparison.OrdinalIgnoreCase))throw new IOException("Выберите ntbox.toml или папку комплекта.");
            string root=Path.GetDirectoryName(config);Local(root,"ntbox.toml");
            if(new FileInfo(config).Length>4*1024*1024)throw new IOException("TOML больше 4 МБ: просмотр конфигурации отменён.");
            var profile=Profile.Open(config);var result=new InspectionInfo {Root=root,Config=config,InventoryComplete=true};
            Flatten(result,"",profile.Data);
            foreach(var pair in Defaults)if(!result.Settings.Any(s=>s.Key==pair.Key || s.Key.StartsWith(pair.Key+"[",StringComparison.Ordinal)))AddSetting(result,pair.Key,pair.Value,pair.Value==null?"Не задано; используется только при выборе режима":"По умолчанию; в TOML отсутствует");
            try{result.PlansMatch=profile.PlansMatch();}catch(Exception e){result.Issues.Add("Согласованность планов: "+e.Message);}
            Walk(result,root,profile);
            result.Groups=result.Files.GroupBy(f=>f.Category).Select(g=>new GroupInfo {Name=g.Key,Files=g.Count(),Bytes=g.Sum(f=>f.Bytes)}).OrderByDescending(g=>g.Bytes).ToList();
            result.Bytes=result.Groups.Sum(g=>g.Bytes);result.Files=result.Files.OrderBy(f=>f.Path,StringComparer.OrdinalIgnoreCase).ToList();
            var paths=new List<string>{"ntbox.toml",profile.Get("registry","snapshot"),profile.Get("registry","path_rules"),"build-info.json"};
            paths.AddRange(result.Files.Where(f=>f.Path.StartsWith(".ntbox/",StringComparison.OrdinalIgnoreCase) && f.Path.Count(c=>c=='/')==1 && f.Path.EndsWith(".bin",StringComparison.OrdinalIgnoreCase)).Select(f=>f.Path));
            if(profile.Get("storage","state").Length>0)paths.Add(profile.Get("storage","state").Replace('\\','/').TrimEnd('/')+"/registry-test.bin");
            foreach(string path in paths.Where(p=>!string.IsNullOrEmpty(p)).Distinct(StringComparer.OrdinalIgnoreCase))result.Sources.Add(Preview(root,path));
            return result;
        }
        static string Category(string path,Profile profile) {
            foreach(string key in new[]{"state","logs"}) {
                string value=profile.Get("storage",key).Replace('\\','/').TrimEnd('/');
                if(value.Length>0 && (path.Equals(value,StringComparison.OrdinalIgnoreCase) || path.StartsWith(value+"/",StringComparison.OrdinalIgnoreCase)))return key=="state"?"Данные приложения и виртуальный реестр":"Журналы обращений";
            }
            if(path.StartsWith(".ntbox/registry/",StringComparison.OrdinalIgnoreCase))return "Исходные реестровые ресурсы";
            if(path.StartsWith(".ntbox/reports/",StringComparison.OrdinalIgnoreCase) || path.StartsWith(".ntbox/tasks/",StringComparison.OrdinalIgnoreCase))return "Отчёты и история операций";
            if(path.StartsWith(".ntbox/",StringComparison.OrdinalIgnoreCase))return "Планы, runtime и служебные файлы";
            string payload=profile.Get("storage","payload").Replace('\\','/').TrimEnd('/');
            if(payload.Length>0 && (payload=="." || path.StartsWith(payload+"/",StringComparison.OrdinalIgnoreCase)))return "Файлы самой программы";
            return "Настройки, запуск и прочие файлы";
        }
        static void Walk(InspectionInfo result,string directory,Profile profile) {
            try {
                foreach(string path in Directory.EnumerateFileSystemEntries(directory)) {
                    try {
                        var attributes=File.GetAttributes(path);
                        if((attributes&FileAttributes.ReparsePoint)!=0){result.InventoryComplete=false;result.Issues.Add("Ссылка пропущена: "+Relative(result.Root,path));continue;}
                        if((attributes&FileAttributes.Directory)!=0){Walk(result,path,profile);continue;}
                        result.Files.Add(new FileInfoRow {Path=Relative(result.Root,path),Bytes=new FileInfo(path).Length,Category=Category(Relative(result.Root,path),profile),Kind=Kind(path)});
                    }catch(Exception e){result.InventoryComplete=false;result.Issues.Add(Relative(result.Root,path)+": "+e.Message);}
                }
            }catch(Exception e){result.InventoryComplete=false;result.Issues.Add(directory+": "+e.Message);}
        }
        static bool IsText(string path) {return new[]{".toml",".reg",".json",".jsonl",".ini",".xml",".txt",".log",".md",".manifest",".csv",".js",".html",".css",".assemblies"}.Contains(Path.GetExtension(path).ToLowerInvariant());}
        static string Kind(string path) {
            string ext=Path.GetExtension(path).ToLowerInvariant();
            return IsText(path)?"Текст":ext==".bin"?"Бинарные данные NTBox":ext==".sqlite" || ext==".db"?"База данных приложения":ext==".exe" || ext==".dll"?"Исполняемый файл":"Данные приложения / иной формат";
        }
        public static PreviewInfo Preview(string root,string relative) {
            var result=new PreviewInfo {Path=relative,Status="Прочитано",Format=""};
            try {
                string path=Local(root,relative);
                if(!File.Exists(path)){result.Status="Отсутствует";result.Text="Файл не найден. Он может быть необязательным или ещё не созданным.";return result;}
                using(var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)) {
                    long length=file.Length;
                    byte[] start=new byte[(int)Math.Min(length,16)];ReadExact(file,start);
                    string magic=Encoding.ASCII.GetString(start,0,Math.Min(4,start.Length));file.Position=0;
                    if(Path.GetExtension(path).Equals(".bin",StringComparison.OrdinalIgnoreCase) && new[]{"NBL1","NBP1","NBF1","NBO1","NBD1","NBT1","NBR1","NBC1","NBC2","NBK1","NBA1","NBE1","NBS1"}.Contains(magic)) {
                        result.Format="Бинарный "+magic+" → расшифровка для просмотра";
                        if(length>BinaryLimit)throw new IOException("Файл больше предела формата (128 МБ данных): расшифровка ограничена. Размер учтён в списке файлов.");
                        byte[] raw=new byte[(int)length];ReadExact(file,raw);result.Text=Decode(raw,result);
                        if(result.Text.Length>PreviewLimit){result.Text=result.Text.Substring(0,PreviewLimit)+"\n[Предпросмотр обрезан]";result.Truncated=true;}
                        return result;
                    }
                    if(IsText(path)) {
                        int count=(int)Math.Min(length,PreviewLimit+4L);byte[] raw=new byte[count];ReadExact(file,raw);result.Truncated=length>PreviewLimit;
                        Encoding enc=Utf8;int skip=0;
                        if(raw.Length>=2 && raw[0]==255 && raw[1]==254){enc=Utf16;skip=2;}
                        else if(raw.Length>=2 && raw[0]==254 && raw[1]==255){enc=new UnicodeEncoding(true,false,true);skip=2;}
                        else if(raw.Length>=3 && raw[0]==239 && raw[1]==187 && raw[2]==191)skip=3;
                        // A bounded prefix can end halfway through an encoded character.
                        int usable=(int)Math.Min(raw.Length-skip,PreviewLimit);string text=null;
                        for(int trim=0;trim<=4 && usable>=trim;trim++)try{text=enc.GetString(raw,skip,usable-trim);break;}catch(DecoderFallbackException){if(!result.Truncated)throw;}
                        if(text==null)throw new IOException("Текст не распознан как UTF-8/UTF-16; исходные bytes не изменены.");
                        result.Format="Текст "+enc.WebName;result.Text=text+(result.Truncated?"\n[Показано начало файла; полный размер указан в списке]":"");return result;
                    }
                    result.Format=Kind(path)+"; HEX начала файла";byte[] bytes=new byte[(int)Math.Min(length,256)];ReadExact(file,bytes);result.Truncated=length>bytes.Length;
                    result.Text=BitConverter.ToString(bytes).Replace('-', ' ')+"\n\nЭто не текстовый файл. HEX — только представление bytes. EXE/DLL не загружаются; SQLite здесь не открывается как база данных.";
                }
            }catch(Exception e){result.Status="Не прочитано";result.Text=e.Message;}
            return result;
        }
        static void ReadExact(Stream file,byte[] bytes) {int at=0,n;while(at<bytes.Length && (n=file.Read(bytes,at,bytes.Length-at))>0)at+=n;if(at!=bytes.Length)throw new IOException("Файл изменился или обрезан при чтении.");}
        static uint U32(byte[] raw,int at) {if(at<0 || at>raw.Length-4)throw new IOException("Обрезанный бинарный план.");return BitConverter.ToUInt32(raw,at);}
        static string Wide(byte[] raw,int at,int bytes) {
            if(at<0 || bytes<0 || at>raw.Length-bytes || bytes%2!=0)throw new IOException("Неверная UTF-16 область плана.");
            string text=Utf16.GetString(raw,at,bytes);int end=text.IndexOf('\0');if(end<0)throw new IOException("Строка без терминатора.");return text.Substring(0,end);
        }
        static void Exact(byte[] raw,long length) {if(raw.LongLength!=length)throw new IOException("Неверный размер бинарного плана.");}
        static uint Crc(byte[] raw,int at) {uint c=~0u;for(int j=at;j<raw.Length;j++){c^=raw[j];for(int i=0;i<8;i++)c=(c>>1)^(0xedb88320u&(0u-(c&1)));}return ~c;}
        static string Value(uint type,byte[] bytes) {
            if(type==4 && bytes.Length==4)return BitConverter.ToUInt32(bytes,0).ToString(CultureInfo.InvariantCulture);
            if(type==11 && bytes.Length==8)return BitConverter.ToUInt64(bytes,0).ToString(CultureInfo.InvariantCulture);
            if(type==1 || type==2 || type==7)try{return Profile.Json().Serialize(Utf16.GetString(bytes).TrimEnd('\0'));}catch(DecoderFallbackException){}
            return BitConverter.ToString(bytes.Take(256).ToArray()).Replace('-', ' ')+(bytes.Length>256?" … [данные сокращены]":"");
        }
        static string TypeName(uint type) {
            string[] names={"REG_NONE","REG_SZ","REG_EXPAND_SZ","REG_BINARY","REG_DWORD","REG_DWORD_BIG_ENDIAN","REG_LINK","REG_MULTI_SZ","REG_RESOURCE_LIST","REG_FULL_RESOURCE_DESCRIPTOR","REG_RESOURCE_REQUIREMENTS_LIST","REG_QWORD"};
            return type<names.Length?names[type]:"неизвестный тип; bytes сохранены";
        }
        static byte[] Sample(byte[] raw,int at,uint length) {
            byte[] sample=new byte[(int)Math.Min(length,4096u)];Buffer.BlockCopy(raw,at,sample,0,sample.Length);return sample;
        }
        static string Decode(byte[] raw,PreviewInfo info) {
            string magic=Encoding.ASCII.GetString(raw,0,4);var s=new StringBuilder();s.AppendLine("Формат: "+magic);
            if(magic=="NBS1") {
                if(raw.Length<48 || U32(raw,36)!=raw.Length-48 || U32(raw,40)!=Crc(raw,48))throw new IOException("Неверный размер или CRC реестровой базы.");
                s.AppendLine("Идентификатор профиля: "+BitConverter.ToString(raw,4,32).Replace("-","").ToLowerInvariant());
                int at=48;bool shortened=false;
                while(at<raw.Length) {
                    uint mode=U32(raw,at),view=U32(raw,at+4),pk=U32(raw,at+8),nk=U32(raw,at+12),type=U32(raw,at+16),n=U32(raw,at+20);at+=24;
                    long length=((long)pk+nk)*2+n;
                    if(mode>2 || (view!=32 && view!=64) || pk==0 || pk>32768 || nk>32768 || length>raw.Length-at || (mode!=0 && nk==0) || (mode==0 && (nk!=0 || n!=0 || type!=0)))throw new IOException("Неверная запись реестра.");
                    string key=Wide(raw,at,(int)pk*2);at+=(int)pk*2;string name=nk==0?null:Wide(raw,at,(int)nk*2);at+=(int)nk*2;
                    uint a=0,b=0,c=0;
                    if(mode==2) {
                        if(n<12)throw new IOException("Обрезанная привязка пути.");
                        a=U32(raw,at);b=U32(raw,at+4);c=U32(raw,at+8);
                        if(a==0 || b==0 || c==0 || 12+((long)a+b+c)*2!=n)throw new IOException("Неверная привязка пути.");
                        // Validate even when the text preview has reached its limit.
                        Wide(raw,at+12,(int)a*2);Wide(raw,at+12+(int)a*2,(int)b*2);Wide(raw,at+12+((int)a+(int)b)*2,(int)c*2);
                    }
                    if(mode==0)info.Keys++;else info.Values++;
                    if(s.Length<PreviewLimit) {
                        if(mode==0)s.AppendLine("\n["+key+"]  view="+view);
                        else if(mode==1) {
                            bool secret=key.Equals(@"HKEY_CURRENT_USER\Software\NTBox\PortableCredentials",StringComparison.OrdinalIgnoreCase);
                            s.AppendLine(key+" | "+name+" | type="+type+" ("+TypeName(type)+") | "+n+" Б | "+
                                (secret?"[данные входа скрыты]":Value(type,Sample(raw,at,n))+(n>4096?" [предпросмотр значения сокращён]":"")));
                        }
                        else {
                            s.AppendLine(key+" | "+name+" | type="+type+" ("+TypeName(type)+") | динамический путь");
                            s.AppendLine("  относительная часть: "+Wide(raw,at+12,(int)a*2));
                            s.AppendLine("  префикс: "+Wide(raw,at+12+(int)a*2,(int)b*2)+"; суффикс: "+Wide(raw,at+12+((int)a+(int)b)*2,(int)c*2));
                        }
                    }else shortened=true;
                    at+=(int)n;
                }
                if(at!=raw.Length)throw new IOException("Обрезанный реестр.");
                info.Truncated=shortened;s.Insert(0,"Ключей: "+info.Keys+"; значений: "+info.Values+"\n");
                if(shortened)s.AppendLine("[Остальные записи учтены, текст сокращён]");return s.ToString();
            }
            uint count=U32(raw,4);
            if(magic=="NBL1") {
                Exact(raw,22698);if(count<2 || count>5)throw new IOException("Неизвестная версия launch.bin.");
                s.AppendLine("Версия: "+count);string[] names={"EXE","Рабочая папка","Состояние"};
                for(int i=0;i<3;i++)s.AppendLine(names[i]+": "+Wide(raw,40+i*2048,2048));
                s.AppendLine("Аргументы: "+Wide(raw,6184,16384));s.AppendLine("Profile ID: "+Wide(raw,22568,130));
            } else if(magic=="NBP1") {
                Exact(raw,44);if(count!=1)throw new IOException("Неизвестная версия processes.bin.");uint f=U32(raw,8);if((f&~7u)!=0)throw new IOException("Неизвестные process flags.");
                s.AppendLine("Флаги: "+f+"\nchildren: "+((f&1)!=0?"none":"inherit")+"\nrestricted_token: "+((f&2)!=0?"host":"box")+"\nprefer_system32: "+((f&4)!=0?"true":"false"));
            } else if(magic=="NBT1" || magic=="NBR1") {
                Exact(raw,2064);uint mode=U32(raw,4);if(mode>2)throw new IOException("Неизвестный режим журнала.");
                s.AppendLine("Режим: "+new[]{"off","failures","all"}[mode]+"\nЛимит: "+Size(U32(raw,8))+"\nПапка: "+Wide(raw,16,2048));
            } else if(magic=="NBK1") {
                if(count>32)throw new IOException("Слишком много записей учётных данных.");
                Exact(raw,44+(long)count*256);
                s.AppendLine("Выбранных записей: "+count);
                for(int i=0;i<count;i++)s.AppendLine(Wide(raw,44+i*256,256));
            } else if(magic=="NBA1") {
                if(count==0 || count>32)throw new IOException("Недопустимое число каталогов.");
                Exact(raw,40+(long)count*2048);
                s.AppendLine("Полный доступ текущему пользователю");
                for(int i=0;i<count;i++)s.AppendLine(Wide(raw,40+i*2048,2048));
            } else if(magic=="NBE1") {
                Exact(raw,2216);s.AppendLine("Модуль: "+Wide(raw,40,2048)+"\nЭкспорт: "+Encoding.ASCII.GetString(raw,2088,128).TrimEnd('\0'));
            } else {
                int step=magic=="NBO1"?1024:magic=="NBD1"?2048:magic=="NBF1"?4096:magic=="NBC1"?4112:magic=="NBC2"?4180:0;
                if(step==0)throw new IOException("Расшифровка формата пока отсутствует.");Exact(raw,8+(long)count*step);s.AppendLine("Записей: "+count);
                for(int i=0;i<count;i++) {
                    int at=8+i*step;if(s.Length>PreviewLimit){info.Truncated=true;s.AppendLine("[Текст остальных записей сокращён]");break;}
                    if(magic=="NBO1" || magic=="NBD1")s.AppendLine(Wide(raw,at,step));
                    else if(magic=="NBF1")s.AppendLine(Wide(raw,at,2048)+"\n  → "+Wide(raw,at+2048,2048));
                    else {
                        if(magic=="NBC2"){s.AppendLine("managed="+U32(raw,at)+"; CLR="+Wide(raw,at+4,64));at+=68;}
                        byte[] guid=new byte[16];Array.Copy(raw,at,guid,0,16);s.AppendLine("CLSID: "+new Guid(guid)+"\n  сервер: "+Wide(raw,at+16,2048)+"\n  manifest: "+Wide(raw,at+2064,2048));
                    }
                }
            }
            return s.ToString();
        }
    }
}
