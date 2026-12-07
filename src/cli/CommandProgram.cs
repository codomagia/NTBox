using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Reflection;
using System.Runtime.Versioning;

[assembly: AssemblyTitle("NTBox Tools")]
[assembly: AssemblyVersion("1.0.5.0")]
[assembly: TargetFramework(".NETFramework,Version=v4.7.2", FrameworkDisplayName=".NET Framework 4.7.2")]

namespace NTBox.Studio {
    static class CommandProgram {
        static int Main(string[] args) {
            Console.OutputEncoding=new UTF8Encoding(false);
            try {
                string operation=args.Length==0?"capabilities":args[0];var options=new Dictionary<string,string>();
                var flags=new[]{"apply","allow-unresolved-paths","no-history"};
                var values=new[]{"bundle","output","source","description","task-id","backend","python","draft","arch","logs","inventory","selection","label","baseline","working","scopes","archive","registry-working","snapshot","source-root","trace","pids","project-file"};
                for(int i=1;i<args.Length;i++) {
                    if(!args[i].StartsWith("--",StringComparison.Ordinal))throw new ArgumentException("Expected --option");
                    string name=args[i].Substring(2);if(options.ContainsKey(name))throw new ArgumentException("Duplicate option: "+name);
                    if(flags.Contains(name))options.Add(name,"true");
                    else if(values.Contains(name) && i+1<args.Length)options.Add(name,args[++i]);
                    else throw new ArgumentException("Unknown option or missing value: "+name);
                }
                string specific=operation=="profile-from-com"?"inventory baseline working draft output arch backend python trace pids":operation=="com-closure"?"inventory snapshot output arch backend python trace pids":operation=="audit-profile-draft"?"draft inventory baseline working output arch backend python trace pids allow-unresolved-paths":operation=="capture-rebase"?"inventory source-root output backend python":operation=="environment-project"?"inventory snapshot output backend python":operation=="capture-export"?"inventory selection snapshot output backend python":operation=="selection-from-diff"?"inventory baseline working output backend python":operation=="profile-from-export"?"archive registry-working arch output backend python":operation=="registry-snapshot"?"scopes label output backend python":operation=="registry-compare"?"baseline working output backend python":operation=="environment-sample"?"inventory label output backend python":operation=="environment-compare"?"baseline working output backend python":operation=="capture-inventory"?"logs output backend python":operation=="capture-plan" || operation=="capture-export"?"inventory selection output backend python":operation=="diagnostics"?"output description":operation=="update"?"source arch apply":operation=="tasks"?"task-id":operation=="prepare"?"output draft backend python allow-unresolved-paths":operation=="prepare-profile"?"output arch backend python":operation=="package"?"output arch backend python allow-unresolved-paths project-file":"";
                foreach(string name in options.Keys)if(name!="bundle" && name!="no-history" && !specific.Split(' ').Contains(name))throw new ArgumentException("Option --"+name+" is not supported for "+operation);
                if(options.ContainsKey("no-history"))options["history"]="off";
                string bundle=Operations.Get(options,"bundle",AppDomain.CurrentDomain.BaseDirectory);
                if(operation=="capabilities" || operation=="help" || operation=="--help") {
                    Console.WriteLine(Profile.Json().Serialize(new {format="ntbox-capabilities",version=1,
                        standalone=new[]{"check","diagnostics","update","tasks"},requires_backend=new[]{"profile-from-com","com-closure","prepare-profile","prepare","package","capture-inventory","capture-plan","capture-export","environment-sample","environment-compare","registry-snapshot","registry-compare","selection-from-diff","profile-from-export","capture-rebase","environment-project","audit-profile-draft"},
                        protocol="ntbox-operation-result/v1",task_history=".ntbox/tasks",terminal_history_limit=40,
                        global_options=new[]{"--bundle PATH (default: directory containing NTBox Studio CLI.exe)","--no-history (do not persist task records)"},
                        arguments=new Dictionary<string,string[]> {
                            {"check",new string[0]}, {"diagnostics",new[]{"--output NEW_ZIP_PATH","--description TEXT (optional)"}},
                            {"update",new[]{"--source UPDATE_KIT_DIRECTORY","--arch x86|x64 (optional, inferred)","--apply (otherwise preview)"}},
                            {"tasks",new[]{"--task-id ID (optional)"}},
                            {"profile-from-com",new[]{"--inventory INVENTORY_JSON","--baseline BASELINE_PHYSICAL_REGISTRY_JSON","--working WORKING_PHYSICAL_REGISTRY_JSON","--draft INPUT_PREPARED_NTBOX_TOML (optional)","--output NEW_DRAFT_DIRECTORY","--arch x86|x64 (optional, inferred)","--trace PROCMON_CSV (optional)","--pids RUNTIME_PIDS (required with trace)","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"com-closure",new[]{"--inventory INVENTORY_JSON","--snapshot COMPLETE_PHYSICAL_REGISTRY_SNAPSHOT_JSON","--output NEW_DIRECTORY","--arch x86|x64 (optional, inferred)","--trace PROCMON_CSV (optional, separate evidence)","--pids COMMA_SEPARATED_RUNTIME_PIDS (required with trace)","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"audit-profile-draft",new[]{"--draft PREPARED_NTBOX_TOML","--inventory INVENTORY_JSON","--baseline BASELINE_SAMPLE_JSON","--working WORKING_SAMPLE_JSON","--output NEW_JSON_PATH","--arch x86|x64 (optional, inferred)","--trace PROCMON_CSV (optional)","--pids COMMA_SEPARATED_RUNTIME_PIDS (required with trace)","--allow-unresolved-paths (optional, preserve with report)","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"capture-rebase",new[]{"--inventory ARCHIVED_INVENTORY_JSON","--source-root ARCHIVED_REPOSITORY_DIRECTORY","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"environment-project",new[]{"--inventory INVENTORY_JSON","--snapshot COMPLETE_PHYSICAL_REGISTRY_SNAPSHOT_JSON","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"selection-from-diff",new[]{"--inventory INVENTORY_JSON","--baseline BASELINE_SAMPLE_JSON","--working WORKING_SAMPLE_JSON","--output NEW_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"profile-from-export",new[]{"--archive COMPLETED_EXACT_EXPORT_DIRECTORY","--registry-working PHYSICAL_SNAPSHOT_JSON (required for new registry ownership)","--arch x86|x64 (optional, inferred)","--output NEW_DRAFT_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"registry-snapshot",new[]{"--scopes PHYSICAL_REGISTRY_SCOPES_JSON","--label USER_SUPPLIED_LABEL","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"registry-compare",new[]{"--baseline BEFORE_SNAPSHOT_JSON","--working AFTER_SNAPSHOT_JSON","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"environment-sample",new[]{"--inventory INVENTORY_JSON","--label USER_SUPPLIED_LABEL","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"environment-compare",new[]{"--baseline BASELINE_SAMPLE_JSON","--working WORKING_SAMPLE_JSON","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"capture-inventory",new[]{"--logs CAPTURE_LOG_DIRECTORY","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"capture-plan",new[]{"--inventory INVENTORY_JSON","--selection SELECTION_JSON","--output NEW_JSON_PATH","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"capture-export",new[]{"--inventory INVENTORY_JSON","--selection SELECTION_JSON","--snapshot SAVED_REGISTRY_SNAPSHOT_JSON (optional; registry resources only)","--output NEW_ARCHIVE_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)"}},
                            {"prepare-profile",new[]{"--output NEW_DRAFT_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--arch x86|x64 (optional, inferred)","--python EXECUTABLE (optional)"}},
                            {"prepare",new[]{"--draft HASH_BOUND_NTBOX_TOML","--output NEW_PORTABLE_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--python EXECUTABLE (optional)","--allow-unresolved-paths (optional)"}},
                            {"package",new[]{"--project-file LAB_PROJECT_JSON (optional, explicit existing project)","--output NEW_PORTABLE_DIRECTORY","--backend ABSOLUTE_OPERATIONS_BACKEND_PY","--arch x86|x64 (optional, inferred)","--python EXECUTABLE (optional)","--allow-unresolved-paths (optional)"}}},
                        bundled_backend=Operations.BundledBackend()!=null,bundled_python=Operations.BundledPython()!=null,
                        note="A full Studio release includes the preparation backend and Python; explicit --backend/--python overrides remain available. Automatic installer capture is not implemented."}));return 0;
                }
                if(operation=="tasks") {
                    var tasks=Operations.Tasks(bundle);string id=Operations.Get(options,"task-id");
                    if(id!="")tasks=tasks.Where(t=>t.task_id==id).ToList();
                    Console.WriteLine(Profile.Json().Serialize(new {format="ntbox-task-list",version=1,tasks=tasks}));return 0;
                }
                var result=Operations.Run(operation,bundle,options);Console.WriteLine(Profile.Json().Serialize(result));
                return result.status=="completed"?0:operation=="check"?2:1;
            } catch(Exception error) {
                var result=new OperationResult {status="failed",error_code="invalid_request",operation=args.Length>0?args[0]:"arguments",summary=error.Message,finished_utc=DateTime.UtcNow.ToString("o")};result.errors.Add(error.Message);
                Console.WriteLine(Profile.Json().Serialize(result));return 1;
            }
        }
    }
}
