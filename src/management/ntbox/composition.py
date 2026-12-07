"""Project resource workbench. Selection lives in Lab; builds create a new output."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile
import uuid

from ntbox.bundle import load
from ntbox.capture_export import write_reg
from ntbox.native_profile import parse_snapshot
from ntbox.project_identity import new_record
from ntbox.working_profile import (context, manifest, revision, local, no_links,
                                  sha, atomic, json_bytes, guard, controls, machine, pending)

FORMAT='ntbox-composition-selection'
LIMIT=200


class Resources:
    def __init__(self,project,bundle):
        self.project,self.bundle,self.project_id,self.build_id,self.original=context(project,bundle)
        self.profile=self.project/'profile';self.manifest=manifest(self.profile)
        self.profile_revision=revision(self.profile)
        if self.manifest['project_id']!=self.project_id['project_id']:raise ValueError('Working project identity differs')
        if controls(self.bundle,self.manifest['baseline'])!=self.manifest['baseline']:
            raise ValueError('Портативка изменилась после импорта. Сначала обновите рабочую основу.')
        self.config=load(self.profile/'ntbox.toml',check_files=False)
        self.selection=local(self.profile,'composition.json')
        self.raw=self.selection.read_bytes() if self.selection.exists() else b''
        self.choices={}
        if self.raw:
            if len(self.raw)>4*1024*1024:raise ValueError('Composition selection exceeds limit')
            record=json.loads(self.raw)
            if set(record)!={'format','version','project_id','choices'} or record['format']!=FORMAT or type(record['version']) is not int or record['version']!=1 or record['project_id']!=self.project_id['project_id'] or not isinstance(record['choices'],dict):raise ValueError('Unsupported composition selection')
            self.choices=record['choices']
            if len(self.choices)>50000 or any(type(v) is not bool for v in self.choices.values()):raise ValueError('Invalid selection choices')
        self.revision=hashlib.sha256(self.profile_revision.encode()+b'\0'+self.raw).hexdigest()
        self.nodes={}
        self.add('files','root','Файлы программы','',None,str(self.bundle))
        self.add('registry','root','Реестр','',None,str(self.config['paths']['snapshot']))
        self.add('paths','root','Правила путей','',None,str(self.config['paths']['path_rules']))
        for relative in sorted(self.manifest['assets']):
            local(self.bundle,relative)
            parts=relative.split('/');parent='files'
            for i in range(1,len(parts)):
                path='/'.join(parts[:i]);node='dir:'+path
                if node not in self.nodes:self.add(node,'directory',parts[i-1],path,parent,str(self.bundle))
                parent=node
            self.add('file:'+relative,'file',parts[-1],relative,parent,str(local(self.bundle,relative)),expected_sha256=self.manifest['assets'][relative])
        self.snapshot=parse_snapshot(self.config['paths']['snapshot'].read_bytes())
        for key in self.snapshot['keys']:
            parts=key['path'].split('\\');parent='registry'
            for i in range(1,len(parts)+1):
                path='\\'.join(parts[:i]);node='key:'+path.casefold()
                if node not in self.nodes:self.add(node,'key',parts[i-1],path,parent,str(self.config['paths']['snapshot']))
                parent=node
            for value in key['values']:
                node='value:'+json.dumps([key['path'].casefold(),value['name'].casefold()],ensure_ascii=True,separators=(',',':'))
                self.add(node,'value',value['name'] or '(По умолчанию)',key['path'],parent,str(self.config['paths']['snapshot']),value=value)
        self.policy=json.loads(self.config['paths']['path_rules'].read_text(encoding='utf-8'))
        for name,value in self.policy.items():
            self.add('policy:'+name,'policy',name,name,'paths',str(self.config['paths']['path_rules']),policy=value)
        self.missing_choices=sorted(set(self.choices)-self.nodes.keys())
        for node in self.nodes.values():node['children'].sort(key=lambda n:(self.nodes[n]['kind'] not in ('directory','key'),self.nodes[n]['label'].casefold()))
        if revision(self.profile)!=self.profile_revision:raise ValueError('Рабочие источники изменились во время чтения.')

    def add(self,node,kind,label,path,parent,origin,**extra):
        self.nodes[node]=dict(id=node,kind=kind,label=label,path=path,parent=parent,origin=origin,children=[],**extra)
        if parent:self.nodes[parent]['children'].append(node)

    def included(self,node):
        while node:
            if node in self.choices:return self.choices[node]
            node=self.nodes[node]['parent']
        return True

    def summary(self,node):
        item=self.nodes[node]
        return {k:item[k] for k in ('id','kind','label','path','origin')}|dict(included=self.included(node),has_children=bool(item['children']),selectable=item['kind'] in ('file','directory','key','value'))

    def require_revision(self,expected):
        if expected!=self.revision:raise ValueError('Состав изменился. Перечитайте дерево перед записью или сборкой.')

    def protected(self):
        if self.missing_choices:raise ValueError('Выбор содержит исчезнувшие ресурсы. Пересмотрите или сбросьте выбор: '+self.missing_choices[0])
        app=self.config['config']['application']
        names=[app['executable'],*(app[k] for k in ('bootstrap_module','bootstrap_dll') if k in app)]
        names.extend(c['server'] for c in self.config['config'].get('com',{}).get('classes',[]))
        for name in names:
            node='file:'+local(self.bundle,name).relative_to(self.bundle).as_posix()
            if node not in self.nodes or not self.included(node):raise ValueError('Обязательный файл исключён или отсутствует: '+name)

    def browse(self,node,offset):
        if node not in self.nodes:raise ValueError('Unknown resource')
        if type(offset) is not int or offset<0:raise ValueError('Invalid page offset')
        rows=self.nodes[node]['children']
        return dict(revision=self.revision,node=self.summary(node),children=[self.summary(n) for n in rows[offset:offset+LIMIT]],next_offset=offset+LIMIT if offset+LIMIT<len(rows) else None,total=len(rows),selection_count=len(self.choices),missing_choices=self.missing_choices[:20],choices=self.choices)

    def read(self,node):
        if node not in self.nodes:raise ValueError('Unknown resource')
        item=self.nodes[node];result=dict(revision=self.revision,node=self.summary(node),choices=self.choices)
        if item['kind']=='file':
            path=local(self.bundle,item['path'])
            if sha(path)!=item['expected_sha256']:raise ValueError('Файл источника изменился после импорта: '+item['path'])
            with path.open('rb') as stream:raw=stream.read(65536)
            encoding='utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
            try:
                text=raw.decode(encoding)
                if '\0' in text or any(ord(c)<32 and c not in '\r\n\t' for c in text):raise ValueError('binary')
                result.update(format='Текст',text=text)
            except (UnicodeError,ValueError):result.update(format='Двоичные данные · HEX',text=raw[:1024].hex(' '))
            result.update(bytes=path.stat().st_size,sha256=item['expected_sha256'],truncated=path.stat().st_size>len(raw) or result['format'].startswith('Двоичные') and len(raw)>1024)
        elif item['kind']=='value':
            value=item['value'];raw=bytes.fromhex(value['data_hex']);kind=value['type']
            text=raw[:32768].hex(' ')
            try:
                if kind in (1,2,7):text=raw[:32768].decode('utf-16-le').rstrip('\0').replace('\0','\n')
                elif kind==4 and len(raw)==4:text=str(struct.unpack('<I',raw)[0])
                elif kind==11 and len(raw)==8:text=str(struct.unpack('<Q',raw)[0])
            except UnicodeError:pass
            result.update(format={1:'REG_SZ',2:'REG_EXPAND_SZ',3:'REG_BINARY',4:'REG_DWORD',7:'REG_MULTI_SZ',11:'REG_QWORD'}.get(kind,'REG_TYPE_'+str(kind)),type=kind,bytes=len(raw),text=text,data_hex=raw[:32768].hex(),truncated=len(raw)>32768)
            result['target_view']=32 if machine(self.original['paths']['executable'])==0x14c else 64
        elif item['kind']=='policy':
            text=json.dumps(item['policy'],ensure_ascii=False,indent=2)
            result.update(format='JSON',text=text[:65536],truncated=len(text)>65536)
        else:result.update(format='Каталог' if item['kind']=='directory' else 'Ветка',text='Дочерних ресурсов: '+str(len(item['children'])),truncated=False)
        result['provenance']='Файл из подключённой портативки; SHA-256 зафиксирован при импорте.' if item['kind'] in ('file','directory') else 'Рабочий источник Lab. Первичный захват определяется материалами проекта, а не угадывается по имени.'
        return result

    def select(self,node,included,expected):
        self.require_revision(expected)
        if node not in self.nodes or self.nodes[node]['kind'] not in ('file','directory','key','value') or type(included) is not bool:raise ValueError('Resource cannot be selected')
        descendants=[node]
        for child in descendants:descendants.extend(self.nodes[child]['children'])
        for child in descendants:self.choices.pop(child,None)
        self.choices[node]=included;self.protected()
        record=dict(format=FORMAT,version=1,project_id=self.project_id['project_id'],choices=self.choices)
        atomic(self.selection,json_bytes(record))
        return dict(saved=True)


def selected_registry(resources):
    keys=[]
    for key in resources.snapshot['keys']:
        node='key:'+key['path'].casefold();values=[]
        for value in key['values']:
            identity='value:'+json.dumps([key['path'].casefold(),value['name'].casefold()],ensure_ascii=True,separators=(',',':'))
            if resources.included(identity):values.append(value)
        if resources.included(node) or values:keys.append(dict(path=key['path'],values=values))
    # Include structural ancestors when a descendant is explicitly re-included.
    existing={k['path'].casefold() for k in keys}
    for key in list(keys):
        path=key['path'].rpartition('\\')[0]
        while path:
            if path.casefold() not in existing:keys.append(dict(path=path,values=[]));existing.add(path.casefold())
            path=path.rpartition('\\')[0]
    return dict(keys=sorted(keys,key=lambda k:k['path'].casefold()))


def build(resources,output,expected):
    resources.require_revision(expected);resources.protected()
    if resources.config['config']['application']['mode']!='portable':raise ValueError('Собирается только portable-профиль.')
    if pending(resources.project):raise ValueError('Сначала завершите восстановление предыдущего применения.')
    from ntbox.workspace import require_external
    from tools.package_lifecycle import package
    output=Path(output)
    if not output.is_absolute():raise ValueError('Output must be absolute')
    no_links(output);output=require_external(output).resolve()
    if output.exists():raise ValueError('Папка результата уже существует. Выберите новое имя.')
    for root in (resources.bundle,resources.project):
        if output==root or output.is_relative_to(root) or root.is_relative_to(output):raise ValueError('Новый комплект должен быть отдельно от источника и Lab.')
    output.parent.mkdir(parents=True,exist_ok=True)
    run=resources.project/'runs'/('composition-'+uuid.uuid4().hex);run.mkdir(parents=True)
    report=dict(format='ntbox-composition-build',version=1,project_id=resources.project_id['project_id'],source=str(resources.bundle),output=str(output),revision=resources.revision,choices=resources.choices,files=[],status='preparing')
    atomic(run/'report.json',json_bytes(report))
    try:
        with tempfile.TemporaryDirectory(prefix='.ntbox-composition-',dir=output.parent) as temporary:
            stage=Path(temporary)/'Bundle';stage.mkdir()
            for relative,expected_sha in resources.manifest['assets'].items():
                if not resources.included('file:'+relative):continue
                source=local(resources.bundle,relative)
                if sha(source)!=expected_sha:raise ValueError('Изменился исходный файл: '+relative)
                target=local(stage,relative);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
                if sha(target)!=expected_sha:raise ValueError('Ошибка копирования: '+relative)
                report['files'].append(dict(path=relative,sha256=expected_sha))
            for relative in resources.manifest['inputs']:
                source=local(resources.profile,relative);target=local(stage,relative)
                if target.exists():raise ValueError('Input collides with payload: '+relative)
                target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
            staged=load(stage/'ntbox.toml',check_files=False)
            staged['paths']['snapshot'].write_bytes(write_reg(selected_registry(resources)))
            # A working directory may legitimately be empty, but must remain inside payload.
            working=staged['paths']['working_directory']
            if not working.is_relative_to(staged['paths']['payload']):raise ValueError('Working directory must be inside payload')
            working.mkdir(parents=True,exist_ok=True)
            arch={0x14c:'x86',0x8664:'x64'}.get(machine(staged['paths']['executable']))
            if not arch:raise ValueError('Unsupported executable architecture')
            identity=new_record(resources.project_id['name'],project_id=resources.project_id['project_id'],portable=True)
            package(stage/'ntbox.toml',arch,project_identity=identity)
            reports=stage/'.ntbox/reports'
            if reports.exists():shutil.move(str(reports),str(run/'preparation-reports'))
            if revision(resources.profile)!=resources.profile_revision or (resources.selection.read_bytes() if resources.selection.exists() else b'')!=resources.raw:raise ValueError('Состав изменился во время сборки.')
            if controls(resources.bundle,resources.manifest['baseline'])!=resources.manifest['baseline']:raise ValueError('Source portable changed during build')
            if output.exists():raise ValueError('Output appeared during build')
            stage.rename(output)
            report.update(status='complete',build_id=identity['build_id'])
        atomic(run/'report.json',json_bytes(report))
        return dict(output=str(output),report=str(run/'report.json'),build_id=report['build_id'],files=len(report['files']))
    except Exception as error:
        report.update(status='failed',error=str(error));atomic(run/'report.json',json_bytes(report));raise


def operate(project,bundle,request):
    if not isinstance(request,dict) or 'action' not in request:raise ValueError('Composition action required')
    fields={'browse':{'node','offset'},'read':{'node'},'select':{'node','included','revision'},'build':{'output','revision'},'reset':{'revision'}}
    if request['action'] not in fields or set(request)-({'action'}|fields[request['action']]):raise ValueError('Unknown composition action or field')
    with guard(Path(project)/'.profile.lock'):
        action=request['action']
        resources=Resources(project,bundle)
        if action=='browse':return resources.browse(request.get('node','files'),request.get('offset',0))
        if action=='read':return resources.read(request['node'])
        if action=='select':
            resources.select(request['node'],request['included'],request.get('revision'))
            refreshed=Resources(project,bundle)
            return refreshed.read(request['node'])
        if action=='build':return build(resources,request['output'],request.get('revision'))
        if action=='reset':
            resources.require_revision(request.get('revision'))
            atomic(resources.selection,json_bytes(dict(format=FORMAT,version=1,project_id=resources.project_id['project_id'],choices={})))
            return Resources(project,bundle).browse('files',0)
        raise ValueError('Unknown composition action')
