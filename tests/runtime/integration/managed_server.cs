using System.Runtime.InteropServices;
[assembly: ComVisible(true)]
namespace NTBoxFixture {
    [Guid("E75C9A9E-19FA-4470-B4E5-AFC469AB6D32")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IValue { [PreserveSig] int Value(out uint answer); }
    [Guid("B1B2586D-9D61-49CD-8E22-6EF8D055A409")]
    [ClassInterface(ClassInterfaceType.None)]
    public class Server : IValue {
        public int Value(out uint answer) {
            answer = Dependency.Answer;
            string directory = System.Environment.GetEnvironmentVariable("NTBOX_MANAGED_FILE");
            if (!string.IsNullOrEmpty(directory)) {
                System.IO.Directory.CreateDirectory(directory);
                string file = System.IO.Path.Combine(directory,"managed-"+System.Threading.Thread.CurrentThread.ManagedThreadId+".txt");
                System.IO.File.WriteAllText(file,"virtual managed IO");
                if (!System.IO.File.Exists(file) || System.IO.File.ReadAllText(file)!="virtual managed IO") return -1;
                System.IO.File.Delete(file);
            }
            return 0;
        }
    }
}
