using System;
using NTBox.Inspection;

namespace NTBox.Projects {
    // The same actual-portable reader is available to GUI and headless clients.
    public static class ConnectedPortable {
        static ProjectRecord Identity(string root,string id) {
            var record=Catalog.ReadRecord(Inspector.Local(root,".ntbox/project.json"),true);
            if(record.project_id!=id)throw new InvalidOperationException("ID подключённой портативки изменился. Чтение отменено.");return record;
        }
        public static InspectionInfo Read(string root,string id) {
            var before=Identity(root,id);var result=Inspector.Read(root);var after=Identity(root,id);
            if(before.build_id!=after.build_id)throw new InvalidOperationException("Портативка обновилась во время чтения. Обновите список.");return result;
        }
        public static PreviewInfo Preview(string root,string id,string file) {
            Identity(root,id);return Inspector.Preview(root,file);
        }
    }
}
