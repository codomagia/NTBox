using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

namespace NTBox {
    public static class ManagedBootstrap {
        private static readonly object Gate = new object();
        private static readonly Dictionary<string, string> Paths = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        private static readonly Dictionary<string, bool> Prepared = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
        private static bool installed;
        [ThreadStatic] private static bool resolving;

        private static Assembly Resolve(object sender, ResolveEventArgs args) {
            if (resolving) return null;
            string path;
            lock (Gate) { if (!Paths.TryGetValue(args.Name, out path)) return null; }
            try { resolving = true; return LoadLocal(path); }
            finally { resolving = false; }
        }

        private static bool Inside(string root, string path) {
            return path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
        }

        private static Assembly LoadLocal(string path) {
            Assembly assembly = Assembly.LoadFrom(path);
            if (!String.Equals(Path.GetFullPath(assembly.Location), path, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("CLR returned an assembly outside the declared file");
            return assembly;
        }

        // The plan contains an exact target identity and explicit bundle-relative files.
        // No registration, GAC writes, directory scanning, or fallback to other DLLs.
        public static int Prepare(string plan) {
            try {
                lock (Gate) {
                    string root = Directory.GetParent(Directory.GetParent(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location)).FullName).FullName;
                    plan = Path.GetFullPath(plan);
                    if (!Inside(root, plan)) throw new InvalidDataException("Plan escapes bundle");
                    if (Prepared.ContainsKey(plan)) return 0;
                    string[] lines = File.ReadAllLines(plan);
                    if (lines.Length < 2 || lines.Length > 34) throw new InvalidDataException("Invalid assembly plan");
                    Dictionary<string, string> pending = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    string target = null;
                    for (int i = 1; i < lines.Length; ++i) {
                        if (String.IsNullOrEmpty(lines[i]) || Path.IsPathRooted(lines[i]) || lines[i].IndexOf(':') >= 0)
                            throw new InvalidDataException("Expected relative assembly path");
                        string path = Path.GetFullPath(Path.Combine(root, lines[i]));
                        if (!Inside(root, path)) throw new InvalidDataException("Assembly escapes bundle");
                        string name = AssemblyName.GetAssemblyName(path).FullName;
                        if (i == 1) {
                            target = path;
                            if (!String.Equals(name, lines[0], StringComparison.OrdinalIgnoreCase))
                                throw new InvalidDataException("Managed target identity mismatch");
                        }
                        string previous;
                        if ((Paths.TryGetValue(name, out previous) || pending.TryGetValue(name, out previous)) &&
                            !String.Equals(previous, path, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("Conflicting managed assembly identity");
                        pending[name] = path;
                    }
                    foreach (KeyValuePair<string, string> pair in pending) Paths[pair.Key] = pair.Value;
                    foreach (Assembly loaded in AppDomain.CurrentDomain.GetAssemblies()) {
                        string declared;
                        if (pending.TryGetValue(loaded.FullName, out declared) &&
                            !String.Equals(Path.GetFullPath(loaded.Location), declared, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("Managed assembly identity already loaded from another file");
                    }
                    if (!installed) { AppDomain.CurrentDomain.AssemblyResolve += Resolve; installed = true; }
                    LoadLocal(target);
                    Prepared[plan] = true;
                    return 0;
                }
            } catch (Exception error) { return Marshal.GetHRForException(error); }
        }
    }
}
