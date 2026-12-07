"""Typed profile view and surgical TOML edits shared by GUI and headless tools."""
import copy
import json
import tomllib

FIELDS = {
    'application.id':str,'application.executable':str,'application.working_directory':str,
    'application.arguments':list,'application.children':str,'registry.owned_keys':list,
    'redirects':list,'processes.restricted_token':str,'processes.prefer_system32':bool,
    'diagnostics.file_trace':str,'diagnostics.registry_trace':str,
}
DEFAULTS = {'processes.restricted_token':'box','processes.prefer_system32':False,
            'diagnostics.file_trace':'off','diagnostics.registry_trace':'off','redirects':[]}


def view(config):
    result={}
    for field in FIELDS:
        value=config
        for part in field.split('.'):
            value=value.get(part) if isinstance(value,dict) else None
        result[field]=value if value is not None else DEFAULTS.get(field)
    return result


def literal(value):
    if type(value) is bool:return 'true' if value else 'false'
    if type(value) is str:return json.dumps(value,ensure_ascii=False)
    if type(value) is list:return '['+', '.join(literal(v) for v in value)+']'
    if type(value) is dict:return '{ '+', '.join(k+' = '+literal(v) for k,v in value.items())+' }'
    raise ValueError('Unsupported form value')


def scan(text):
    """Statement spans, equals and final comment; strings/arrays may span lines."""
    start=0;i=0;depth=0;quote=None;triple=False;equals=None;comment=None
    while i<len(text):
        c=text[i]
        if quote:
            if c=='\\' and quote=='"':i+=2;continue
            if c==quote:
                if not triple:quote=None
                elif text.startswith(quote*3,i):
                    while i+1<len(text) and text[i+1]==quote:i+=1
                    quote=None
            i+=1;continue
        if c in ('"',"'"):
            quote=c;triple=text.startswith(c*3,i);i+=3 if triple else 1;continue
        if c=='#':
            if depth==0:comment=i
            while i<len(text) and text[i]!='\n':i+=1
            continue
        if c in '[{':depth+=1
        elif c in ']}':depth-=1
        elif c=='=' and equals is None and depth==0:equals=i
        if c=='\n' and depth==0:
            yield start,i+1,equals,comment
            start=i+1;equals=None;comment=None
        i+=1
    if start<len(text):yield start,len(text),equals,comment


def single_path(obj):
    parts=[]
    while isinstance(obj,dict) and len(obj)==1:
        key,obj=next(iter(obj.items()));parts.append(key)
    return tuple(parts)


def patch(text,changes):
    original=tomllib.loads(text)
    if not isinstance(changes,dict) or changes.keys()-FIELDS.keys():raise ValueError('Unknown settings field')
    for field,value in changes.items():
        if type(value) is not FIELDS[field]:raise ValueError('Wrong type for '+field)
        if field in ('application.arguments','registry.owned_keys') and any(type(x) is not str for x in value):raise ValueError('Expected string list: '+field)
        if field=='redirects' and any(type(x) is not dict or set(x)!=set(('source','target')) or any(type(v) is not str for v in x.values()) for x in value):raise ValueError('Expected source/target pairs')
    # Unchanged defaults do not create optional tables or invalidate previews.
    current=view(original);changes={k:v for k,v in changes.items() if current[k]!=v}
    if not changes:return text
    expected=copy.deepcopy(original)
    for field,value in changes.items():
        parts=field.split('.');node=expected
        for part in parts[:-1]:node=node.setdefault(part,{})
        node[parts[-1]]=value
    statements=list(scan(text));section=();assignments={};headers=[]
    for start,end,equals,comment in statements:
        statement=text[start:comment if comment is not None else end].strip()
        if statement.startswith('['):
            array=statement.startswith('[[')
            header=tomllib.loads(statement+'\n__ntbox_form_marker__ = 0')
            section=single_path(header)[:-1] if not array else ('__array__',)
            headers.append((start,end,section,statement=='[[redirects]]'))
        elif equals is not None:
            key=single_path(tomllib.loads(text[start:equals]+'= 0'))
            assignments[section+key]=(start,end,equals,comment)
    replacements=[];additions={}
    for field,value in changes.items():
        path=tuple(field.split('.'))
        if field=='redirects':
            if path in assignments:
                start,end,equals,comment=assignments[path];replacements.append((start,end,''))
            else:
                for n,(start,end,section,is_redirect) in enumerate(headers):
                    if is_redirect:replacements.append((start,headers[n+1][0] if n+1<len(headers) else len(text),''))
            if value:
                blocks=''.join('\n[[redirects]]\nsource = '+literal(v['source'])+'\ntarget = '+literal(v['target'])+'\n' for v in value)
                replacements.append((len(text),len(text),blocks))
            else:additions.setdefault((),[]).append('redirects = []')
        elif path in assignments:
            start,end,equals,comment=assignments[path]
            stop=comment if comment is not None else end
            value_end=stop
            while value_end> equals+1 and text[value_end-1].isspace():value_end-=1
            value_start=equals+1
            while value_start<value_end and text[value_start] in ' \t':value_start+=1
            replacements.append((value_start,value_end,literal(value)))
        else:additions.setdefault(path[:-1],[]).append(path[-1]+' = '+literal(value))
    for section,lines in additions.items():
        existing=next((h for h in headers if h[2]==section),None)
        if section==():position=headers[0][0] if headers else len(text);content='\n'.join(lines)+'\n'
        elif existing:position=existing[1];content='\n'.join(lines)+'\n'
        else:position=len(text);content='\n['+'.'.join(section)+']\n'+'\n'.join(lines)+'\n'
        replacements.append((position,position,content))
    for start,end,value in sorted(replacements,reverse=True):text=text[:start]+value+text[end:]
    if tomllib.loads(text)!=expected:
        raise ValueError('This TOML layout needs the source editor; unrelated settings were not changed')
    return text
