using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;

namespace NTBox.Studio {
    public static class Support {
        const long FileLimit=4*1024*1024,TotalLimit=32*1024*1024;
        static bool Safe(string root,string path) {
            FileSystemInfo current=Directory.Exists(path)?(FileSystemInfo)new DirectoryInfo(path):new FileInfo(path);
            while(current!=null) {
                if(current.Exists && (current.Attributes&FileAttributes.ReparsePoint)!=0)return false;
                if(current.FullName.Equals(root,StringComparison.OrdinalIgnoreCase))return true;
                current=current is DirectoryInfo?((DirectoryInfo)current).Parent:((FileInfo)current).Directory;
            }
            return false;
        }
        static void Json(ZipArchive archive,string name,object value) {
            using(var writer=new StreamWriter(archive.CreateEntry(name).Open(),new UTF8Encoding(false)))writer.Write(Profile.Json().Serialize(value));
        }
        public static List<string> HealthErrors(Profile profile) {
            var errors=profile.Validate();
            try {NTBox.Projects.Catalog.ReadRecord(Path.Combine(profile.Root,".ntbox","project.json"),true);}
            catch(Exception error) {errors.Add("Идентификатор проекта: "+error.Message);}
            if(!profile.PlansMatch())errors.Add("Настройки запуска требуют повторной подготовки.");
            var required=new List<string> {".ntbox/runtime/ntbox_runtime.dll",".ntbox/trace.bin",".ntbox/registry-trace.bin"};
            required.Add(profile.Get("application","bootstrap","launcher")!="launcher"?profile.Get("application","bootstrap_dll"):"Start.exe");
            if(profile.Get("application","mode")=="portable")required.AddRange(new[]{".ntbox/runtime/ntbox_broker.exe",".ntbox/base.bin",".ntbox/owned.bin",".ntbox/directories.bin",".ntbox/redirects.bin",".ntbox/credentials.bin",".ntbox/com.bin"});
            foreach(string name in required)if(!File.Exists(Path.Combine(profile.Root,name)))errors.Add("Отсутствует файл: "+name);
            return errors;
        }
        public static void Export(string config,string description,string destination) {
            var profile=Profile.Open(config);destination=Path.GetFullPath(destination);
            if(File.Exists(destination) || Directory.Exists(destination))throw new IOException("Выберите новое имя отчёта: этот файл уже существует.");
            var sources=new List<Tuple<string,string>> {Tuple.Create(profile.PathName,"ntbox.toml")};
            var excluded=new List<string>();
            foreach(string category in new[]{"logs","reports"}) {
                string folder=category=="logs"?profile.Local(profile.Get("storage","logs")):Path.Combine(profile.Root,".ntbox","reports");
                if(!Directory.Exists(folder))continue;
                if(!Safe(profile.Root,folder)) {excluded.Add(category+": linked directory");continue;}
                var files=new DirectoryInfo(folder).GetFiles(category=="reports"?"*.json":"*").Where(f=>(f.Attributes&FileAttributes.ReparsePoint)==0).OrderByDescending(f=>f.LastWriteTimeUtc).ThenBy(f=>f.Name).ToList();
                int count=category=="logs"?24:8;
                sources.AddRange(files.Take(count).Select(f=>Tuple.Create(f.FullName,category+"/"+f.Name)));
                if(files.Count>count)excluded.Add(category+": "+(files.Count-count)+" older files omitted");
            }
            string temporary=Path.Combine(Path.GetDirectoryName(destination),".ntbox-report-"+Guid.NewGuid().ToString("N")+".tmp");
            try {
                using(var output=new FileStream(temporary,FileMode.CreateNew,FileAccess.ReadWrite))
                using(var archive=new ZipArchive(output,ZipArchiveMode.Create)) {
                    Json(archive,"report.json",new {format="ntbox-support",version=1,created_utc=DateTime.UtcNow.ToString("o"),
                        application=profile.Get("application","id"),description=description??"",root=profile.Root,
                        plans_match=profile.PlansMatch(),errors=HealthErrors(profile),file_logging=profile.Get("diagnostics","file_trace","off"),
                        registry_logging=profile.Get("diagnostics","registry_trace","off"),application_tested=false,
                        note="Existing logs only; no new trace enabled. Projects, state and registry snapshots are not collected."});
                    long remaining=TotalLimit;var included=new List<object>();byte[] buffer=new byte[65536];
                    foreach(var item in sources) {
                        if(!Safe(profile.Root,item.Item1)) {excluded.Add(item.Item2+": linked path");continue;}
                        if(remaining<=0) {excluded.Add(item.Item2+": total limit reached");continue;}
                        FileStream input;
                        try {input=new FileStream(item.Item1,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);}
                        catch(IOException error) {excluded.Add(item.Item2+": "+error.Message);continue;}
                        catch(UnauthorizedAccessException error) {excluded.Add(item.Item2+": "+error.Message);continue;}
                        using(input) {
                            long original=input.Length,take=Math.Min(original,Math.Min(FileLimit,remaining));
                            // Keep the end of logs; keep the beginning of configuration/reports.
                            long offset=item.Item2.StartsWith("logs/",StringComparison.Ordinal)?original-take:0;input.Position=offset;
                            long copied=0;
                            using(var target=archive.CreateEntry(item.Item2,CompressionLevel.Optimal).Open()) {
                                while(copied<take) {int read=input.Read(buffer,0,(int)Math.Min(buffer.Length,take-copied));if(read==0)break;target.Write(buffer,0,read);copied+=read;}
                            }
                            remaining-=copied;included.Add(new {path=item.Item2,original_bytes=original,included_bytes=copied,offset=offset,truncated=copied<original});
                        }
                    }
                    Json(archive,"collection.json",new {max_file_bytes=FileLimit,max_total_bytes=TotalLimit,files=included,omitted=excluded});
                }
                File.Move(temporary,destination);
            } finally {if(File.Exists(temporary))File.Delete(temporary);}
        }
        public static void SavePreparation(string program,string destination) {
            program=Path.GetFullPath(program);
            if(!File.Exists(program) || !program.EndsWith(".exe",StringComparison.OrdinalIgnoreCase))throw new IOException("Выберите существующий EXE программы.");
            var data=new {format="ntbox-preparation-request",version=1,program=program,created_utc=DateTime.UtcNow.ToString("o"),
                status="not_prepared",resources_collected=false,portable_created=false,
                next_steps=new[]{"Collect installation resources","Record normal application use","Prepare and verify standalone bundle"}};
            using(var stream=new FileStream(destination,FileMode.CreateNew,FileAccess.Write))
            using(var writer=new StreamWriter(stream,new UTF8Encoding(false)))writer.Write(Profile.Json().Serialize(data));
        }
    }
}
