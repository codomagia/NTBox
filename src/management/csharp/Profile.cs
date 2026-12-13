using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace NTBox.Studio {
    // Deliberately limited to the bundle TOML subset. Unsupported TOML fails
    // explicitly; every parsed field, including explicit managed rules, survives.
    public sealed class Toml {
        string source; int at;
        Dictionary<string, object> root = new Dictionary<string, object>();
        public static Dictionary<string, object> Parse(string text) { return new Toml {source=text}.Read(); }
        Exception Error(string message) { return new FormatException(message+" (строка "+(source.Take(at).Count(c=>c=='\n')+1)+")"); }
        void Space(bool lines) {
            while(at<source.Length) {
                char c=source[at];
                if(c==' ' || c=='\t' || c=='\r' || (lines && c=='\n')) {at++;continue;}
                if(c=='#') {while(at<source.Length && source[at]!='\n') at++;if(lines)continue;}
                break;
            }
        }
        string Key() {
            int start=at;while(at<source.Length && (char.IsLetterOrDigit(source[at]) || source[at]=='_' || source[at]=='-'))at++;
            if(at==start)throw Error("Ожидается имя поля");return source.Substring(start,at-start);
        }
        string String() {
            char quote=source[at++];var text=new StringBuilder();bool closed=false;
            while(at<source.Length) {
                char c=source[at++];if(c==quote) {closed=true;break;}
                if(c<' ' && c!='\t')throw Error("Многострочная строка не поддержана");
                if(c=='\\' && quote=='\"') {
                    if(at==source.Length)throw Error("Незавершённая escape-последовательность");
                    c=source[at++];
                    switch(c) {
                        case 'b':text.Append('\b');break;case 't':text.Append('\t');break;
                        case 'n':text.Append('\n');break;case 'r':text.Append('\r');break;
                        case 'f':text.Append('\f');break;case '\\':text.Append('\\');break;case '"':text.Append('"');break;
                        case 'u': case 'U':
                            int length=c=='u'?4:8;
                            if(at+length>source.Length)throw Error("Неполный Unicode escape");
                            int cp=int.Parse(source.Substring(at,length),NumberStyles.HexNumber,CultureInfo.InvariantCulture);at+=length;
                            if(cp<0 || cp>0x10ffff || cp>=0xd800 && cp<=0xdfff)throw Error("Некорректный Unicode escape");
                            text.Append(char.ConvertFromUtf32(cp));break;
                        default:throw Error("Неподдержанный escape");
                    }
                } else text.Append(c);
            }
            if(!closed)throw Error("Строка не закрыта");return text.ToString();
        }
        object Value() {
            Space(true);if(at==source.Length)throw Error("Ожидается значение");
            char c=source[at];if(c=='"' || c=='\'')return String();
            if(c=='[') {
                at++;var list=new List<object>();Space(true);
                while(at<source.Length && source[at]!=']') {
                    list.Add(Value());Space(true);if(at<source.Length && source[at]==',') {at++;Space(true);continue;}break;
                }
                if(at==source.Length || source[at++]!=']')throw Error("Массив не закрыт");return list;
            }
            int start=at;while(at<source.Length && !char.IsWhiteSpace(source[at]) && source[at]!=',' && source[at]!=']' && source[at]!='#')at++;
            string token=source.Substring(start,at-start);if(token=="true")return true;if(token=="false")return false;
            long number;if(Regex.IsMatch(token,@"^-?(0|[1-9][0-9]*)$") && long.TryParse(token,out number))return number;
            throw Error("Неподдержанное значение TOML");
        }
        Dictionary<string, object> Read() {
            var current=root;var declared=new HashSet<Dictionary<string,object>>();
            while(true) {
                Space(true);if(at==source.Length)return root;
                if(source[at]=='[') {
                    at++;bool array=at<source.Length && source[at]=='[';if(array)at++;
                    var names=new List<string>();Space(false);names.Add(Key());Space(false);
                    while(at<source.Length && source[at]=='.') {at++;names.Add(Key());Space(false);}
                    if(at==source.Length || source[at++]!=']' || (array && (at==source.Length || source[at++]!=']')))throw Error("Заголовок не закрыт");
                    current=root;
                    for(int i=0;i<names.Count;i++) {
                        string name=names[i];bool last=i==names.Count-1;object found;
                        if(last && array) {
                            if(!current.TryGetValue(name,out found))current[name]=found=new List<object>();
                            var list=found as List<object>;if(list==null)throw Error("Таблица конфликтует с полем");
                            var item=new Dictionary<string,object>();list.Add(item);current=item;
                        } else {
                            if(!current.TryGetValue(name,out found))current[name]=found=new Dictionary<string,object>();
                            var list=found as List<object>;if(list!=null) {if(list.Count==0)throw Error("Пустая родительская таблица");found=list[list.Count-1];}
                            current=found as Dictionary<string,object>;if(current==null)throw Error("Таблица конфликтует с полем");
                        }
                    }
                    // Object identity distinguishes nested tables of different array items.
                    if(!array && !declared.Add(current))throw Error("Повторная таблица");
                } else {
                    string name=Key();Space(false);if(at==source.Length || source[at++]!='=')throw Error("Ожидается =");
                    if(current.ContainsKey(name))throw Error("Повторное поле "+name);current[name]=Value();
                }
                Space(false);if(at<source.Length && source[at]!='\n')throw Error("Лишний текст после значения");
            }
        }
        public static string Quote(string value) {
            var b=new StringBuilder("\"");
            foreach(char c in value) {
                if(c=='"')b.Append("\\\"");else if(c=='\\')b.Append("\\\\");else if(c=='\n')b.Append("\\n");else if(c=='\r')b.Append("\\r");else if(c=='\t')b.Append("\\t");
                else if(c<' ')b.Append("\\u"+((int)c).ToString("x4"));else b.Append(c);
            }
            return b.Append('"').ToString();
        }
        static string Scalar(object value) {
            if(value is string)return Quote((string)value);if(value is bool)return (bool)value?"true":"false";
            var list=value as IList;if(list!=null)return "["+string.Join(", ",list.Cast<object>().Select(Scalar))+"]";
            return Convert.ToString(value,CultureInfo.InvariantCulture);
        }
        static void Table(StringBuilder output,Dictionary<string,object> table,string prefix,string header) {
            if(header!=null)output.AppendLine().AppendLine(header);
            foreach(var item in table) {
                var list=item.Value as IList;
                if(item.Value is Dictionary<string,object> || (list!=null && list.Count>0 && list[0] is Dictionary<string,object>))continue;
                output.Append(item.Key).Append(" = ").AppendLine(Scalar(item.Value));
            }
            foreach(var item in table) {
                string name=prefix.Length==0?item.Key:prefix+"."+item.Key;var child=item.Value as Dictionary<string,object>;
                if(child!=null)Table(output,child,name,"["+name+"]");
                var list=item.Value as IList;
                if(list!=null && list.Count>0 && list[0] is Dictionary<string,object>)foreach(var entry in list)Table(output,(Dictionary<string,object>)entry,name,"[["+name+"]]");
            }
        }
        public static string Write(Dictionary<string,object> data) {var b=new StringBuilder();Table(b,data,"",null);return b.ToString().Replace("\r\n","\n");}
    }

    public sealed class Profile {
        public string PathName, Root, OriginalHash;
        public Dictionary<string,object> Data;
        public static JavaScriptSerializer Json() {return new JavaScriptSerializer {MaxJsonLength=64*1024*1024,RecursionLimit=128};}
        public static string Hash(byte[] bytes) {using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(bytes)).Replace("-","").ToLowerInvariant();}
        public static Profile Open(string path) {
            path=Path.GetFullPath(path);var bytes=File.ReadAllBytes(path);
            return new Profile {PathName=path,Root=Path.GetDirectoryName(path),OriginalHash=Hash(bytes),Data=Toml.Parse(File.ReadAllText(path,Encoding.UTF8))};
        }
        public Dictionary<string,object> Section(string name) {
            object value;if(!Data.TryGetValue(name,out value))Data[name]=value=new Dictionary<string,object>();
            var result=value as Dictionary<string,object>;if(result==null)throw new FormatException("Ожидается таблица "+name);return result;
        }
        public string Get(string section,string key,string fallback="") {object v;return Section(section).TryGetValue(key,out v)?Convert.ToString(v,CultureInfo.InvariantCulture):fallback;}
        public bool Flag(string section,string key) {object v;return Section(section).TryGetValue(key,out v) && v is bool && (bool)v;}
        public string Local(string relative) {
            if(string.IsNullOrWhiteSpace(relative) || Path.IsPathRooted(relative) || relative.Contains(':') || relative.Replace('\\','/').Split('/').Contains(".."))throw new FormatException("Нужен путь внутри portable: "+relative);
            string result=Path.GetFullPath(Path.Combine(Root,relative.Replace('/',Path.DirectorySeparatorChar)));
            if(!result.Equals(Root,StringComparison.OrdinalIgnoreCase) && !result.StartsWith(Root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new FormatException("Путь выходит за portable");
            return result;
        }
        public bool PlansMatch() {
            string plan=Path.Combine(Root,".ntbox","launch.bin");if(!File.Exists(plan))return false;
            using(var file=File.OpenRead(plan)) {
                byte[] header=new byte[40];if(file.Read(header,0,header.Length)!=header.Length)return false;
                uint version=BitConverter.ToUInt32(header,4);
                if(version<2 || version>5)return false;
                string processPath=Path.Combine(Root,".ntbox","processes.bin");
                {
                    if(!File.Exists(processPath))return false;
                    byte[] policy=File.ReadAllBytes(processPath);
                    if(policy.Length!=44 || Encoding.ASCII.GetString(policy,0,4)!="NBP1" || BitConverter.ToUInt32(policy,4)!=1 || (BitConverter.ToUInt32(policy,8)&~7u)!=0 || !policy.Skip(12).SequenceEqual(header.Skip(8)))return false;
                }
                if(Get("application","mode")=="portable" && !CredentialsPlanMatches(header))return false;
                if(!StateAccessPlanMatches(header))return false;
                if(Get("application","bootstrap")=="named-export") {
                    string entry=Path.Combine(Root,".ntbox","bootstrap.bin");if(!File.Exists(entry))return false;
                    byte[] bytes=File.ReadAllBytes(entry);
                    if(bytes.Length!=2216 || Encoding.ASCII.GetString(bytes,0,4)!="NBE1" || BitConverter.ToUInt32(bytes,4)!=1 || !bytes.Skip(8).Take(32).SequenceEqual(header.Skip(8)))return false;
                    string module=Encoding.Unicode.GetString(bytes,40,2048).TrimEnd('\0');
                    string symbol=Encoding.ASCII.GetString(bytes,2088,128).TrimEnd('\0');
                    if(module!=Local(Get("application","bootstrap_module")).Substring(Root.Length+1).Replace('\\','/') || symbol!=Get("application","bootstrap_export"))return false;
                }
                return Encoding.ASCII.GetString(header,0,4)=="NBL1" && BitConverter.ToString(header,8,32).Replace("-","").ToLowerInvariant()==OriginalHash;
            }
        }
        bool StateAccessPlanMatches(byte[] launchHeader) {
            var path=Path.Combine(Root,".ntbox","state-access.bin");
            object value;
            if(!Section("state_access").TryGetValue("full_control",out value))return !File.Exists(path);
            var targets=value as IList;
            if(targets==null || targets.Count>32)return false;
            if(targets.Count==0)return !File.Exists(path);
            if(Get("application","mode")!="portable" || !File.Exists(path))return false;
            if(new FileInfo(path).Length!=40+targets.Count*2048)return false;
            var raw=File.ReadAllBytes(path);
            if(Encoding.ASCII.GetString(raw,0,4)!="NBA1" || BitConverter.ToUInt32(raw,4)!=targets.Count ||
               !raw.Skip(8).Take(32).SequenceEqual(launchHeader.Skip(8)))return false;
            var state=Local(Get("storage","state"));
            if(state.Equals(Root,StringComparison.OrdinalIgnoreCase))return false;
            var prefix=state.Substring(Root.Length+1).Replace('\\','/');
            var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            for(int i=0;i<targets.Count;i++) {
                var target=targets[i] as string;
                if(target==null || target.Split('/').Any(part=>part.Length==0 || part.EndsWith(".") ||
                   part.EndsWith(" ") || part.IndexOfAny(Path.GetInvalidFileNameChars())>=0) || !seen.Add(target))return false;
                byte[] expected=Encoding.Unicode.GetBytes(prefix+"/"+target);
                if(expected.Length>=2048 || !raw.Skip(40+2048*i).Take(2048).SequenceEqual(expected.Concat(new byte[2048-expected.Length])))return false;
            }
            return true;
        }

        bool CredentialsPlanMatches(byte[] launchHeader) {
            string path=Path.Combine(Root,".ntbox","credentials.bin");
            if(!File.Exists(path))return false;
            byte[] raw=File.ReadAllBytes(path);
            if(raw.Length<44 || Encoding.ASCII.GetString(raw,0,4)!="NBK1")return false;
            uint count=BitConverter.ToUInt32(raw,4);
            if(count>32 || raw.Length!=44+(long)count*256 || !raw.Skip(12).Take(32).SequenceEqual(launchHeader.Skip(8)))return false;
            object value;var targets=new List<string>();
            if(Section("credentials").TryGetValue("targets",out value)) {
                var list=value as IList;if(list==null)return false;
                foreach(object item in list) {var name=item as string;if(name==null)return false;targets.Add(name);}
            }
            if(targets.Count!=count)return false;
            uint crc=0xffffffffu;
            foreach(byte b in raw.Skip(4).Take(4).Concat(raw.Skip(44))) {
                crc^=b;
                for(int bit=0;bit<8;bit++)crc=(crc>>1)^(0xedb88320u & (uint)-(int)(crc&1));
            }
            if((crc^0xffffffffu)!=BitConverter.ToUInt32(raw,8))return false;
            for(int i=0;i<targets.Count;i++) {
                byte[] encoded=Encoding.Unicode.GetBytes(targets[i]+"\0");
                if(encoded.Length>256)return false;
                byte[] expected=new byte[256];Array.Copy(encoded,expected,encoded.Length);
                if(!raw.Skip(44+i*256).Take(256).SequenceEqual(expected))return false;
            }
            return true;
        }
        public List<string> Validate() {
            var errors=new List<string>();
            Action<Action> check=action=>{try {action();}catch(Exception e) {errors.Add(e.Message);}};
            if(Get("application","id").Trim().Length==0)errors.Add("Укажите имя профиля.");
            if(Get("application","mode")!="portable" && Get("application","mode")!="capture")errors.Add("Неизвестный режим запуска.");
            if(Get("application","children")!="inherit" && Get("application","children")!="none")errors.Add("Неизвестная политика дочерних процессов.");
            check(()=>{
                string bootstrap=Get("application","bootstrap","launcher");
                if(bootstrap!="launcher" && bootstrap!="export-proxy" && bootstrap!="named-export")throw new FormatException("Unknown bootstrap mode");
                string instancePolicy=Get("application","instance_policy","native");
                if(instancePolicy!="native" && instancePolicy!="firefox-profile" && instancePolicy!="chrome-profile" && instancePolicy!="brave-profile")throw new FormatException("Unsupported instance policy");
                if(instancePolicy=="firefox-profile") {
                    object configured;
                    if(Get("application","mode")!="portable" || (bootstrap!="launcher" && bootstrap!="named-export") ||
                       !Path.GetFileName(Get("application","executable").Replace('/','\\')).Equals("firefox.exe",StringComparison.OrdinalIgnoreCase) ||
                       (Section("application").TryGetValue("arguments",out configured) && ((IList)configured).Count!=0))
                        throw new FormatException("firefox-profile requires portable Firefox, launcher or named-export, and empty arguments");
                }
                if(instancePolicy=="chrome-profile") {
                    object configured;
                    if(Get("application","mode")!="portable" || (bootstrap!="launcher" && bootstrap!="export-proxy") ||
                       !Path.GetFileName(Get("application","executable").Replace('/','\\')).Equals("chrome.exe",StringComparison.OrdinalIgnoreCase) ||
                       (bootstrap=="export-proxy" && !Path.GetFileName(Get("application","bootstrap_dll").Replace('/','\\')).Equals("version.dll",StringComparison.OrdinalIgnoreCase)) ||
                       (Section("application").TryGetValue("arguments",out configured) && ((IList)configured).Count!=0))
                        throw new FormatException("chrome-profile requires portable Chrome, launcher or VERSION.dll, and empty arguments");
                }
                if(instancePolicy=="brave-profile") {
                    object configured;
                    if(Get("application","mode")!="portable" || bootstrap!="launcher" ||
                       !Path.GetFileName(Get("application","executable").Replace('/','\\')).Equals("brave.exe",StringComparison.OrdinalIgnoreCase) ||
                       (Section("application").TryGetValue("arguments",out configured) && ((IList)configured).Count!=0))
                        throw new FormatException("brave-profile requires portable Brave, launcher, and empty arguments");
                }
                if(bootstrap=="export-proxy" || bootstrap=="named-export") {
                    string dll=Local(Get("application","bootstrap_dll"));
                    if(!dll.EndsWith(".dll",StringComparison.OrdinalIgnoreCase) || !File.Exists(dll))throw new FormatException("Missing bootstrap DLL");
                    object args;if(Get("application","mode")!="portable" || (Section("application").TryGetValue("arguments",out args) && ((IList)args).Count!=0))throw new FormatException("Export proxy requires portable mode and arguments on the original EXE");
                } else if(Section("application").ContainsKey("bootstrap_dll"))throw new FormatException("bootstrap_dll requires export-proxy");
            });
            check(()=>{
                if(Get("application","bootstrap")=="named-export") {
                    string module=Local(Get("application","bootstrap_module"));
                    if(!module.EndsWith(".dll",StringComparison.OrdinalIgnoreCase) || !File.Exists(module))throw new FormatException("Missing bootstrap target module");
                    if(!System.Text.RegularExpressions.Regex.IsMatch(Get("application","bootstrap_export"),@"\A[A-Za-z_][A-Za-z0-9_]{0,126}\z"))throw new FormatException("Invalid bootstrap export name");
                } else if(Section("application").ContainsKey("bootstrap_module") || Section("application").ContainsKey("bootstrap_export"))throw new FormatException("Bootstrap target requires named-export");
            });
            if(Data.ContainsKey("processes"))check(()=>{
                var processes=Section("processes");
                if(processes.Keys.Any(k=>k!="restricted_token" && k!="prefer_system32"))throw new FormatException("Unknown process setting");
                string restricted=Get("processes","restricted_token","box");
                if(restricted!="box" && restricted!="host")throw new FormatException("restricted_token must be box or host");
                object prefer;if(processes.TryGetValue("prefer_system32",out prefer) && !(prefer is bool))throw new FormatException("prefer_system32 must be boolean");
                if(Get("application","mode")=="capture" && (restricted!="box" || Flag("processes","prefer_system32")))throw new FormatException("Capture requires default process policy");
            });
            if(Get("application","mode")=="capture" && Get("application","children")=="none")errors.Add("Capture requires inherited children");
            if(Flag("com","managed_registry_discovery") && !Flag("com","registry_discovery"))errors.Add("Managed COM требует автоматического поиска COM.");
            foreach(string field in new[]{"executable","working_directory"})check(()=>{
                string path=Local(Get("application",field));
                if(field=="executable"?!File.Exists(path):!Directory.Exists(path))errors.Add("Не найден "+field+": "+path);
            });
            foreach(string field in new[]{"snapshot","path_rules"})check(()=>{string path=Local(Get("registry",field));if(Get("application","mode")!="capture" && !File.Exists(path))errors.Add("Не найден "+field);});
            foreach(string field in new[]{"payload","state","logs"})check(()=>Local(Get("storage",field)));
            foreach(string field in new[]{"state","logs"})check(()=>{if(Local(Get("storage",field))==Root)errors.Add("Для "+field+" нужна отдельная папка.");});
            object owned;
            if(Section("registry").TryGetValue("owned_keys",out owned))foreach(object item in (IList)owned) {
                if(!(item is string) || !Regex.IsMatch((string)item,@"^HKEY_(?:LOCAL_MACHINE|CURRENT_USER|CLASSES_ROOT)\\.+"))errors.Add("Владение должно указывать подветку реестра: "+item);
            }
            foreach(string field in new[]{"file_trace","registry_trace"})if(!new[]{"off","failures","all"}.Contains(Get("diagnostics",field,"off")))errors.Add("Неизвестный уровень диагностики.");
            object items;
            if(Data.TryGetValue("redirects",out items)) {
                var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach(var item in (IList)items) {
                    var rule=(Dictionary<string,object>)item;string source=Convert.ToString(rule["source"]);
                    if(!seen.Add(source))errors.Add("Повторное перенаправление: "+source);
                    if(!Regex.IsMatch(source,@"^(?:[a-zA-Z]:[\\/]|\\\\[^\\]|%[A-Za-z_][A-Za-z0-9_]*%\\[^%:]+)") || source.IndexOfAny(new[]{'*','?','\0'})>=0)errors.Add("Некорректный исходный путь: "+source);
                    check(()=>Local(Convert.ToString(rule["target"])));
                }
            }
            return errors;
        }
        public string SaveDraft() {
            if(Hash(File.ReadAllBytes(PathName))!=OriginalHash)throw new IOException("Исходный профиль изменился на диске. Откройте его заново.");
            var errors=Validate();if(errors.Count>0)throw new FormatException(string.Join("\n",errors));
            string folder=Path.Combine(Root,".ntbox","studio","drafts",DateTime.UtcNow.ToString("yyyyMMdd-HHmmss")+"-"+Guid.NewGuid().ToString("N").Substring(0,8));
            Directory.CreateDirectory(folder);string config=Path.Combine(folder,"ntbox.toml");
            byte[] bytes=new UTF8Encoding(false).GetBytes(Toml.Write(Data));
            using(var f=new FileStream(config,FileMode.CreateNew))f.Write(bytes,0,bytes.Length);
            var report=new Dictionary<string,object>{{"format","ntbox-studio-draft"},{"version",1},{"source_config",PathName},{"source_sha256",OriginalHash},{"draft_sha256",Hash(bytes)},{"created_utc",DateTime.UtcNow.ToString("o")},{"active_profile_changed",false}};
            File.WriteAllText(Path.Combine(folder,"draft.json"),Json().Serialize(report),new UTF8Encoding(false));return config;
        }
    }
}
