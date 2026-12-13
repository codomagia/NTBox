#include "registry.h"
#include "win_platform.h"

#define BUCKETS 8192u
typedef struct value {
    struct value *next;
    nb_char *name;
    unsigned type, size, deleted;
    unsigned char *data;
    nb_char *relative,*before,*after;
} value;
struct nb_key {
    struct nb_key *hash_next, *all_next, *parent;
    nb_registry *owner;
    nb_char *path;
    unsigned view, deleted;
    value *base, *cow;
};
struct nb_registry {
    void *lock; /* SRWLOCK: pointer-sized, zero-initialized. */
    unsigned sealed;
    nb_char *root;
    nb_key *all;
    nb_key *buckets[BUCKETS];
};
static void *alloc(size_t size) { return HeapAlloc(GetProcessHeap(), 8, size ? size : 1); }
static void release(void *p) { if(p) HeapFree(GetProcessHeap(), 0, p); }
static void release_data(void *p, size_t size) {
    volatile unsigned char *bytes=p;
    if(bytes) while(size--) *bytes++=0;
    release(p);
}
static void copy(void *d, const void *s, size_t n) {
    unsigned char *dst=d; const unsigned char *src=s;
    while(n--) *dst++=*src++;
}
static size_t length(const nb_char *s) { size_t n=0; if(s) while(s[n]) n++; return n; }
static nb_char *dup(const nb_char *s) {
    size_t n=length(s); nb_char *d=alloc((n+1)*sizeof(nb_char));
    if(d) { if(n) copy(d,s,n*sizeof(nb_char)); d[n]=0; } return d;
}
static int equal(const nb_char *a, const nb_char *b) {
    if(!a || !b) return !length(a) && !length(b);
    while(*a && *b) { if(RtlUpcaseUnicodeChar(*a++) != RtlUpcaseUnicodeChar(*b++)) return 0; }
    return *a==*b;
}
static unsigned hash(const nb_char *p, unsigned view) {
    unsigned h=2166136261u ^ view;
    while(*p) { h ^= RtlUpcaseUnicodeChar(*p++); h *= 16777619u; }
    return h % BUCKETS;
}
static int valid_path(const nb_char *p, unsigned view) {
    size_t n=length(p);
    if(!n || n>32767 || p[0]=='\\' || p[n-1]=='\\' || (view!=32 && view!=64)) return 0;
    /* Forward slash is a literal key character (e.g. MMS TCP/IP), not a separator. */
    for(size_t i=0;i<n;i++) if(p[i]=='\\' && p[i+1]=='\\') return 0;
    return 1;
}
static nb_key *find_key(nb_registry *db,const nb_char *path,unsigned view) {
    for(nb_key *k=db->buckets[hash(path,view)];k;k=k->hash_next)
        if(!k->deleted && k->view==view && equal(k->path,path)) return k;
    return 0;
}
static int known_key(nb_registry *db,const nb_char *path,unsigned view) {
    for(nb_key *k=db->buckets[hash(path,view)];k;k=k->hash_next)
        if(k->view==view && equal(k->path,path)) return 1;
    return 0;
}
/* Resolve an owned logical HKCR name only when its physical source is unique.
 * No HKCR records are synthesized or saved. Mixed HKCU/HKLM keys need a real
 * merged view and are rejected, rather than choosing one and losing values.
 * An explicitly imported legacy HKCR key retains its existing identity. */
static unsigned classes_path(nb_registry *db,const nb_char *path,unsigned view,int create,nb_char **out) {
    const nb_char *logical=(const nb_char*)L"HKEY_CLASSES_ROOT";
    size_t n=length(logical),total=length(path);
    if(total<=n || path[n]!='\\') return NB_NOT_FOUND;
    for(size_t i=0;i<n;i++) if(RtlUpcaseUnicodeChar(path[i])!=logical[i]) return NB_NOT_FOUND;
    const nb_char *prefixes[]={ (const nb_char*)L"HKEY_CURRENT_USER\\Software\\Classes",
                               (const nb_char*)L"HKEY_LOCAL_MACHINE\\Software\\Classes" };
    nb_char *names[2]={0};unsigned st=NB_NOT_FOUND;
    for(unsigned i=0;i<2;i++) {
        size_t p=length(prefixes[i]);
        if(p+total-n>32767) { st=NB_INVALID; goto done; }
        names[i]=alloc((p+total-n+1)*2);
        if(!names[i]) { st=NB_NOMEM; goto done; }
        copy(names[i],prefixes[i],p*2);copy(names[i]+p,path+n,(total-n+1)*2);
    }
    size_t cut[2]={length(names[0]),length(names[1])};
    for(;;) {
        int user=find_key(db,names[0],view)!=0,machine=find_key(db,names[1],view)!=0;
        if(user && machine) { st=50; break; } /* ERROR_NOT_SUPPORTED, not a lossy merge. */
        if(user || machine) {
            unsigned selected=user?0:1;
            /* Restore the complete requested name after looking at ancestors. */
            size_t p=length(prefixes[selected]);
            copy(names[selected]+p,path+n,(total-n+1)*2);
            *out=names[selected];names[selected]=0;st=0;break;
        }
        if(!create || cut[0]<=length(prefixes[0]) || cut[1]<=length(prefixes[1])) break;
        for(unsigned i=0;i<2;i++) {
            while(cut[i] && names[i][cut[i]-1]!='\\') cut[i]--;
            if(cut[i]) names[i][--cut[i]]=0;
        }
    }
done:
    release(names[0]);release(names[1]);return st;
}
static unsigned check(nb_registry *db,nb_key *key) {
    if(!key || key->owner!=db) return NB_INVALID;
    return key->deleted ? NB_KEY_DELETED : NB_OK;
}
static value *find_value(value *head,const nb_char *name) {
    for(;head;head=head->next) if(equal(head->name,name)) return head;
    return 0;
}
static value *visible(nb_key *k,const nb_char *name) {
    value *v=find_value(k->cow,name);
    if(!v) v=find_value(k->base,name);
    return v && !v->deleted ? v : 0;
}
static unsigned put(value **head,const nb_char *name,unsigned type,const void *data,unsigned size,unsigned deleted) {
    if(size && !data) return NB_INVALID;
    value *v=alloc(sizeof(value));
    if(!v) return NB_NOMEM;
    v->name=dup(name); v->data=size ? alloc(size) : 0;
    if(!v->name || (size && !v->data)) { release(v->name); release(v->data); release(v); return NB_NOMEM; }
    if(size) copy(v->data,data,size);
    v->size=size; v->type=type; v->deleted=deleted;
    /* Replace one overlay value atomically under the database lock. */
    value **at=head;
    while(*at && !equal((*at)->name,name)) at=&(*at)->next;
    if(*at) { value *old=*at; v->next=old->next; *at=v; release(old->name); release_data(old->data,old->size);
        release(old->relative); release(old->before); release(old->after); release(old); }
    else { v->next=*head; *head=v; }
    return NB_OK;
}
static unsigned create_locked(nb_registry *db,const nb_char *path,unsigned view,nb_key **out,unsigned *created) {
    nb_key *k=find_key(db,path,view);
    if(k) { *out=k; if(created) *created=0; return NB_OK; }
    /* Build missing parents iteratively to avoid recursion on long input. */
    nb_char *prefix=dup(path);
    if(!prefix) return NB_NOMEM;
    nb_key *parent=0;
    for(size_t i=0;;i++) {
        nb_char ch=prefix[i];
        if(ch!='\\' && ch!=0) continue;
        prefix[i]=0; k=find_key(db,prefix,view);
        if(!k) {
            k=alloc(sizeof(nb_key));
            if(!k) { release(prefix); return NB_NOMEM; }
            k->path=dup(prefix);
            if(!k->path) { release(k); release(prefix); return NB_NOMEM; }
            k->owner=db; k->view=view; k->parent=parent;
            unsigned b=hash(prefix,view); k->hash_next=db->buckets[b]; db->buckets[b]=k;
            k->all_next=db->all; db->all=k;
        }
        parent=k; prefix[i]=ch;
        if(!ch) break;
    }
    release(prefix); *out=k; if(created) *created=1; return NB_OK;
}
NB_API nb_registry *nb_new(void) { return alloc(sizeof(nb_registry)); }
static void free_values(value *v) {
    while(v) { value *next=v->next; release(v->name); release_data(v->data,v->size);
        release(v->relative); release(v->before); release(v->after); release(v); v=next; }
}
NB_API void nb_free(nb_registry *db) {
    /* Owner must stop all callers and release external handles before destruction. */
    if(!db) return;
    nb_key *k=db->all;
    while(k) { nb_key *next=k->all_next; free_values(k->base); free_values(k->cow); release(k->path); release(k); k=next; }
    release(db->root); release(db);
}
NB_API void nb_seal(nb_registry *db) {
    if(!db) return; AcquireSRWLockExclusive(&db->lock); db->sealed=1; ReleaseSRWLockExclusive(&db->lock);
}
static unsigned create_api(nb_registry *db,const nb_char *p,unsigned view,nb_key **out,unsigned *created,int seed) {
    if(out) *out=0;
    if(created) *created=0;
    if(!db || !out || !valid_path(p,view)) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock);
    unsigned st=0;nb_char *physical=0;
    if(!seed && !find_key(db,p,view) && !find_key(db,(const nb_char*)L"HKEY_CLASSES_ROOT",view)) {
        st=classes_path(db,p,view,1,&physical);
        if(st==NB_NOT_FOUND) st=0;
    }
    if(!st) st=(seed && db->sealed) ? NB_SEALED : create_locked(db,physical?physical:p,view,out,created);
    release(physical);
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_seed_key(nb_registry *db,const nb_char *p,unsigned view,nb_key **out) { return create_api(db,p,view,out,0,1); }
NB_API unsigned nb_create(nb_registry *db,const nb_char *p,unsigned view,nb_key **out,unsigned *created) { return create_api(db,p,view,out,created,0); }
NB_API unsigned nb_open(nb_registry *db,const nb_char *p,unsigned view,nb_key **out) {
    if(out) *out=0;
    if(!db || !out || !valid_path(p,view)) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); *out=find_key(db,p,view);
    unsigned st=*out ? NB_OK : NB_NOT_FOUND;
    if(st==NB_NOT_FOUND && !known_key(db,p,view)) {
        nb_char *physical=0;st=classes_path(db,p,view,0,&physical);
        if(!st) { *out=find_key(db,physical,view);if(!*out) st=NB_NOT_FOUND; }
        release(physical);
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
static unsigned set_api(nb_registry *db,nb_key *k,const nb_char *name,unsigned type,const void *data,unsigned size,int seed) {
    if(!db) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock);
    unsigned st=check(db,k);
    if(!st && seed && db->sealed) st=NB_SEALED;
    if(!st) st=put(seed ? &k->base : &k->cow,name,type,data,size,0);
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_seed_value(nb_registry *db,nb_key *k,const nb_char *n,unsigned t,const void *d,unsigned s) { return set_api(db,k,n,t,d,s,1); }
NB_API unsigned nb_set(nb_registry *db,nb_key *k,const nb_char *n,unsigned t,const void *d,unsigned s) { return set_api(db,k,n,t,d,s,0); }
static int safe_relative(const nb_char *s) {
    size_t n=length(s),start=0;
    if(!n || n>32767 || s[0]=='\\' || s[0]=='/') return 0;
    for(size_t i=0;i<=n;i++) {
        if(s[i]==':') return 0;
        if(!s[i] || s[i]=='\\' || s[i]=='/') {
            if(i-start==2 && s[start]=='.' && s[start+1]=='.') return 0;
            start=i+1;
        }
    }
    return 1;
}
NB_API unsigned nb_set_root(nb_registry *db,const nb_char *root) {
    size_t n=length(root);
    if(!db || n<3 || n>32767 || !((root[1]==':' && (root[2]=='\\' || root[2]=='/')) || (root[0]=='\\' && root[1]=='\\'))) return NB_INVALID;
    nb_char *next=dup(root); if(!next) return NB_NOMEM;
    while(n>3 && (next[n-1]=='\\' || next[n-1]=='/')) next[--n]=0;
    AcquireSRWLockExclusive(&db->lock); release(db->root); db->root=next; ReleaseSRWLockExclusive(&db->lock);
    return NB_OK;
}
NB_API unsigned nb_seed_binding(nb_registry *db,nb_key *k,const nb_char *name,unsigned type,
    const nb_char *relative,const nb_char *before,const nb_char *after) {
    if(!db || (type!=1 && type!=2) || !safe_relative(relative) || length(before)>32767 || length(after)>32767) return NB_INVALID;
    nb_char *r=dup(relative),*b=dup(before),*a=dup(after);
    if(!r || !b || !a) { release(r); release(b); release(a); return NB_NOMEM; }
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    if(!st && db->sealed) st=NB_SEALED;
    if(!st) st=put(&k->base,name,type,0,0,0);
    if(!st) { value *v=find_value(k->base,name); v->relative=r; v->before=b; v->after=a; }
    ReleaseSRWLockExclusive(&db->lock);
    if(st) { release(r); release(b); release(a); }
    return st;
}
static unsigned resolve_binding(nb_registry *db,value *v,nb_char **out,unsigned *bytes) {
    if(!db->root) return NB_INVALID;
    size_t r=length(db->root),p=length(v->relative),b=length(v->before),a=length(v->after);
    size_t separator=(db->root[r-1]=='\\' || db->root[r-1]=='/')?0:1;
    size_t n=b+r+separator+p+a;
    if(n>32767) return NB_INVALID;
    nb_char *text=alloc((n+1)*2); if(!text) return NB_NOMEM;
    size_t pos=0;
    if(b) { copy(text,v->before,b*2); pos+=b; }
    copy(text+pos,db->root,r*2); pos+=r;
    if(separator) text[pos++]='\\';
    for(size_t i=0;i<p;i++) text[pos++]=v->relative[i]=='/'?'\\':v->relative[i];
    if(a) { copy(text+pos,v->after,a*2); pos+=a; }
    if(b==8 && !a && equal(v->before,(const nb_char*)L"file:///")) {
        /* Canonical local file URI, UTF-8 percent encoding. Binding metadata
         * stays relative; Windows drive, spaces and Unicode resolve at query. */
        if(r<3 || db->root[1]!=':') { release(text);return NB_INVALID; }
        nb_char *uri=alloc((8+(n-b)*9+1)*2);
        if(!uri) {release(text);return NB_NOMEM;}
        copy(uri,text,16);size_t used=8;
        const nb_char *hex=(const nb_char*)L"0123456789ABCDEF";
        for(size_t i=8;i<pos;i++) {
            unsigned cp=text[i];if(cp=='\\') cp='/';
            if(cp>=0xd800 && cp<=0xdbff) {
                if(i+1>=pos || text[i+1]<0xdc00 || text[i+1]>0xdfff) {release(text);release(uri);return NB_INVALID;}
                cp=0x10000+((cp-0xd800)<<10)+(text[++i]-0xdc00);
            } else if(cp>=0xdc00 && cp<=0xdfff) {release(text);release(uri);return NB_INVALID;}
            if((cp>='a' && cp<='z') || (cp>='A' && cp<='Z') || (cp>='0' && cp<='9') ||
                cp=='-' || cp=='_' || cp=='.' || cp=='~' || cp=='/' || cp==':') uri[used++]=(nb_char)cp;
            else {
                unsigned char bytes[4];unsigned count;
                if(cp<0x80) {bytes[0]=(unsigned char)cp;count=1;}
                else if(cp<0x800) {bytes[0]=(unsigned char)(0xc0|(cp>>6));bytes[1]=(unsigned char)(0x80|(cp&63));count=2;}
                else if(cp<0x10000) {bytes[0]=(unsigned char)(0xe0|(cp>>12));bytes[1]=(unsigned char)(0x80|((cp>>6)&63));bytes[2]=(unsigned char)(0x80|(cp&63));count=3;}
                else {bytes[0]=(unsigned char)(0xf0|(cp>>18));bytes[1]=(unsigned char)(0x80|((cp>>12)&63));bytes[2]=(unsigned char)(0x80|((cp>>6)&63));bytes[3]=(unsigned char)(0x80|(cp&63));count=4;}
                for(unsigned j=0;j<count;j++) {uri[used++]='%';uri[used++]=hex[bytes[j]>>4];uri[used++]=hex[bytes[j]&15];}
            }
        }
        release(text);text=uri;pos=used;n=used;
        if(n>32767) {release(text);return NB_INVALID;}
    }
    text[pos]=0; *out=text; *bytes=(unsigned)(n+1)*2; return NB_OK;
}
NB_API unsigned nb_query(nb_registry *db,nb_key *k,const nb_char *n,unsigned *type,void *data,unsigned *size) {
    if(!db || !size) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock);
    unsigned st=check(db,k); value *v=st ? 0 : visible(k,n);
    if(!st && !v) st=NB_NOT_FOUND;
    nb_char *resolved=0;
    if(!st) {
        unsigned actual=v->size; const void *raw=v->data;
        if(v->relative) { st=resolve_binding(db,v,&resolved,&actual); raw=resolved; }
        if(!st) {
            unsigned capacity=*size; *size=actual; if(type) *type=v->type;
            if(data && capacity<actual) st=NB_MORE_DATA;
            else if(data && actual) copy(data,raw,actual);
        }
    }
    release(resolved);
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_delete_value(nb_registry *db,nb_key *k,const nb_char *n) {
    if(!db) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    if(!st && !visible(k,n)) st=NB_NOT_FOUND;
    if(!st) st=put(&k->cow,n,0,0,0,1);
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_delete_key(nb_registry *db,nb_key *k) {
    if(!db) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    if(!st && !k->parent) st=NB_INVALID;
    if(!st) for(nb_key *child=db->all;child;child=child->all_next)
        if(child->parent==k && !child->deleted) { st=NB_HAS_CHILDREN; break; }
    if(!st) k->deleted=1;
    ReleaseSRWLockExclusive(&db->lock); return st;
}
static unsigned name_result(const nb_char *name,nb_char *out,unsigned *chars) {
    unsigned required=(unsigned)length(name)+1, capacity=*chars; *chars=required;
    if(!out) return NB_OK;
    if(capacity<required) return NB_MORE_DATA;
    copy(out,name,required*sizeof(nb_char)); return NB_OK;
}
NB_API unsigned nb_enum_key(nb_registry *db,nb_key *k,unsigned index,nb_char *out,unsigned *chars) {
    if(!db || !chars) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    if(!st) {
        st=NB_NO_MORE;
        for(nb_key *c=db->all;c;c=c->all_next) if(c->parent==k && !c->deleted) {
            if(index) { index--; continue; }
            st=name_result(c->path+length(k->path)+1,out,chars); break;
        }
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_enum_value(nb_registry *db,nb_key *k,unsigned index,nb_char *out,unsigned *chars,unsigned *type) {
    if(!db || !chars) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    if(!st) {
        st=NB_NO_MORE;
        for(unsigned layer=0;layer<2 && st==NB_NO_MORE;layer++) {
            for(value *v=layer ? k->base : k->cow;v;v=v->next) {
                if(v->deleted || (layer && find_value(k->cow,v->name))) continue;
                if(index) { index--; continue; }
                if(type) *type=v->type;
                st=name_result(v->name,out,chars); break;
            }
        }
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_info(nb_registry *db,nb_key *k,nb_key_info *out) {
    if(!db || !out) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=check(db,k);
    nb_key_info result={0};
    if(!st) {
        for(nb_key *c=db->all;c;c=c->all_next) if(c->parent==k && !c->deleted) {
            unsigned chars=(unsigned)(length(c->path)-length(k->path)-1);
            result.subkeys++;
            if(chars>result.max_subkey_chars) result.max_subkey_chars=chars;
        }
        for(unsigned layer=0;layer<2 && !st;layer++) for(value *v=layer?k->base:k->cow;v;v=v->next) {
            if(v->deleted || (layer && find_value(k->cow,v->name))) continue;
            unsigned chars=(unsigned)length(v->name),bytes=v->size;
            if(v->relative) {
                nb_char *resolved=0; st=resolve_binding(db,v,&resolved,&bytes); release(resolved);
                if(st) break;
            }
            result.values++;
            if(chars>result.max_value_chars) result.max_value_chars=chars;
            if(bytes>result.max_value_bytes) result.max_value_bytes=bytes;
        }
        if(!st) *out=result;
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_visit(nb_registry *db, nb_visitor visitor, void *context) {
    if(!db || !visitor) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock);
    unsigned st=NB_OK;
    for(nb_key *k=db->all;k && !st;k=k->all_next) {
        if(k->deleted) continue;
        st=visitor(context,k->path,k->view,0,0,0,0);
        for(unsigned layer=0;layer<2 && !st;layer++) {
            for(value *v=layer ? k->base : k->cow;v && !st;v=v->next) {
                if(v->deleted || (layer && find_value(k->cow,v->name))) continue;
                if(v->relative) { st=50; break; } /* Legacy export cannot preserve binding metadata. */
                st=visitor(context,k->path,k->view,v->name,v->type,v->data,v->size);
            }
        }
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
NB_API unsigned nb_visit_ex(nb_registry *db,nb_visitor_ex visitor,void *context) {
    if(!db || !visitor) return NB_INVALID;
    AcquireSRWLockExclusive(&db->lock); unsigned st=NB_OK;
    for(nb_key *k=db->all;k && !st;k=k->all_next) {
        if(k->deleted) continue;
        st=visitor(context,k->path,k->view,0,0,0,0,0,0,0);
        for(unsigned layer=0;layer<2 && !st;layer++) for(value *v=layer?k->base:k->cow;v && !st;v=v->next) {
            if(v->deleted || (layer && find_value(k->cow,v->name))) continue;
            st=visitor(context,k->path,k->view,v->name,v->type,v->data,v->size,v->relative,v->before,v->after);
        }
    }
    ReleaseSRWLockExclusive(&db->lock); return st;
}
