// Preparation only. Reflection-only metadata: never instantiate payload types,
// load application code for execution, resolve references or consult the GAC.
using System;
using System.IO;
using System.Reflection;
using System.Text;

class Metadata {
    static string B(string text) { return Convert.ToBase64String(Encoding.UTF8.GetBytes(text)); }
    static int Main(string[] args) {
        if (args.Length != 1 || (args[0] != "index" && args[0] != "inspect")) return 2;
        Console.InputEncoding = Encoding.UTF8;
        Console.OutputEncoding = new UTF8Encoding(false);
        string path;
        while ((path = Console.ReadLine()) != null) {
            try {
                if (args[0] == "index") {
                    AssemblyName name = AssemblyName.GetAssemblyName(path);
                    Console.WriteLine("A\t" + B(path) + "\t" + B(name.FullName));
                } else {
                    Assembly assembly = Assembly.ReflectionOnlyLoad(File.ReadAllBytes(path));
                    Console.WriteLine("A\t" + B(path) + "\t" + B(assembly.FullName) + "\t" + B(assembly.ImageRuntimeVersion));
                    foreach (AssemblyName name in assembly.GetReferencedAssemblies())
                        Console.WriteLine("R\t" + B(path) + "\t" + B(name.FullName));
                }
            } catch (Exception error) {
                Console.WriteLine("E\t" + B(path) + "\t" + B(error.GetType().FullName + ": " + error.Message));
            }
        }
        return 0;
    }
}
