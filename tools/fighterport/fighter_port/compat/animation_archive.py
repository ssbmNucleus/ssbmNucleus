"""Lossless FigaTree stream compaction and public-symbol alias packing.

The engine resolves action symbols inside each loaded archive. Equal animations
can share a span only if that archive retains every action's public symbol.
"""
import struct
from vault.echo.datroot import parse,build

def tracks(blob):
    data,rel,roots,xrefs=parse(blob)
    if not roots or xrefs or len({r for r,_ in roots})!=1:raise ValueError('One FigaTree root domain required')
    r=roots[0][0];cp,tp=struct.unpack_from('>II',data,r+12)
    stop=data.index(255,cp);counts=data[cp:stop]
    if not 1<=len(counts)<=140 or any(c>127 for c in counts):raise ValueError('Invalid signed FigaTree node counts')
    rows=[]
    for i in range(sum(counts)):
        at=tp+12*i;length=struct.unpack_from('>H',data,at)[0];ptr=struct.unpack_from('>I',data,at+8)[0]
        if ptr+length>len(data):raise ValueError('Truncated FOBJ stream')
        rows.append((data[at:at+8],data[ptr:ptr+length]))
    if set(rel)!={r+12,r+16}|{tp+12*i+8 for i in range(len(rows))}:raise ValueError('Unexpected FigaTree relocations')
    return data[r:r+12],counts,tuple(rows),tuple(n for _,n in roots)

def compact(blob,*,symbols=None):
    head,counts,rows,names=tracks(blob)
    names=tuple(symbols) if symbols is not None else names
    if not names or len(set(names))!=len(names):raise ValueError('Unique public symbols required')
    counts+=b'\xff';counts+=bytes(-len(counts)%4)
    cp=20;tp=cp+len(counts)
    data=bytearray(head+struct.pack('>II',cp,tp)+counts+bytes(12*len(rows)))
    rel=[12,16];buffers={}
    for i,(desc,buf) in enumerate(rows):
        if buf not in buffers:
            data+=bytes(-len(data)%4);buffers[buf]=len(data);data+=buf
        data[tp+12*i:tp+12*i+12]=desc+struct.pack('>I',buffers[buf]);rel.append(tp+12*i+8)
    data+=bytes(-len(data)%4)
    result=build(bytes(data),rel,[(0,n) for n in names],[])
    if tracks(result)[:3]!=tracks(blob)[:3]:raise ValueError('Compaction changed FOBJ content')
    return result

def track_fingerprint(blob):
    """Hash the same lossless animation identity used for alias grouping.

    Public symbol strings and container offsets may change during assembly;
    clock header, node counts, channel descriptors and streams may not.
    """
    import hashlib
    head,counts,rows,_=tracks(blob)
    digest=hashlib.sha256()
    for part in (head,counts,*(p for descriptor,stream in rows for p in (descriptor,stream))):
        digest.update(struct.pack('>Q',len(part)));digest.update(part)
    return digest.hexdigest()


def pack(entries, *, rig_sha256=None, clip_receipts=None):
    """Entries are (public symbol, archive bytes); return bank, spans, receipt."""
    import hashlib
    entries=list(entries)
    if (rig_sha256 is None)!=(clip_receipts is None):raise ValueError('Rig identity and all clip receipts must be supplied together')
    if rig_sha256 is not None:
        if not isinstance(rig_sha256,str) or len(rig_sha256)!=64 or set(clip_receipts)!={symbol for symbol,_ in entries}:
            raise ValueError('Exact clip receipt coverage and rig fingerprint required')
        from shared.ingame.rig_preflight import figatree_nodes
        for symbol,blob in entries:
            row=clip_receipts[symbol]
            if row.get('rig_sha256')!=rig_sha256 or row.get('nodes')!=figatree_nodes(blob):
                raise ValueError('Clip receipt belongs to a different or unbound frozen rig')
            pinned=row.get('blob',row.get('inputs',{}).get('packed',{}))
            identity=row.get('track_sha256')
            if identity is not None:
                if identity!=track_fingerprint(blob):raise ValueError('Clip receipt does not bind the actual animation streams')
            elif pinned.get('sha256')!=hashlib.sha256(blob).hexdigest():
                raise ValueError('Clip receipt does not bind the actual archive bytes')
    groups={};seen=set();input_bytes=0
    for symbol,blob in entries:
        if symbol in seen:raise ValueError('Duplicate action symbol')
        seen.add(symbol);view=tracks(blob)
        if symbol not in view[3]:raise ValueError('Requested public symbol is absent')
        key=view[:3]
        if key not in groups:groups[key]=[blob,[]]
        groups[key][1].append(symbol);input_bytes+=(len(blob)+31)&~31
    bank=bytearray();spans={};aliases=[]
    for blob,names in groups.values():
        packed=compact(blob,symbols=names);at=len(bank)
        for name in names:spans[name]=(at,len(packed))
        bank+=packed;bank+=bytes(-len(bank)%32)
        if len(names)>1:aliases.append(names)
    receipt=dict(input_bytes=input_bytes,bytes=len(bank),symbols=len(seen),unique_archives=len(groups),aliases=aliases)
    if rig_sha256 is not None:receipt.update(rig_sha256=rig_sha256,clip_rig_binding='ALL_INPUT_CLIPS_BOUND',source_acceptance='NOT_INFERRED_FROM_CODEC_RECEIPTS')
    return bytes(bank),spans,receipt
