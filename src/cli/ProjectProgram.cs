using System;
using System.Text;
using NTBox.Projects;

namespace NTBox.ProjectTools {
    public static class ProjectProgram {
        [STAThread] public static int Main(string[] args) {
            Console.OutputEncoding=new UTF8Encoding(false);
            try {Console.WriteLine(Catalog.Json().Serialize(CatalogCommand.Run(args)));return 0;}
            catch(Exception error) {Console.WriteLine(Catalog.Json().Serialize(new {success=false,error=error.Message}));return 1;}
        }
    }
}
