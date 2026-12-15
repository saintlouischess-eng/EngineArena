"""Page large starting-position collections without changing their order.

Only archived setups use this layout. The public setup API still receives the
original list. The game actor reads one compressed page on a cache miss.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import zlib

from .record_codec import BadRecord, inflate_zlib

PAGE = 128
CACHE_PAGES = 12
MARKER = '_opening_catalog'


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS opening_catalog(
        tid TEXT, page INTEGER, digest BLOB NOT NULL, body BLOB NOT NULL,
        PRIMARY KEY(tid,page)) WITHOUT ROWID''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS remove_catalog AFTER DELETE ON tournaments
                  BEGIN DELETE FROM opening_catalog WHERE tid=OLD.id; END''')


def serialize(db, tid, settings, *, original_json=None):
    """Caller owns the transaction for both a setup and its catalogue."""
    from .store import encode
    from .game_archive import enable_guard
    if not db.in_transaction:
        raise RuntimeError('Opening inventory requires an active transaction')
    items=settings['openings']
    db.execute('DELETE FROM opening_catalog WHERE tid=?',(tid,))
    mode=settings.get('recording_mode')
    if mode is None and original_json is None:
        mode=('archive' if db.execute("SELECT 1 FROM preferences WHERE name='archive_converted_v1'").fetchone() else 'classic')
    if len(items)<=PAGE or (original_json is None and mode=='classic'):
        return encode(settings)
    enable_guard(db)
    manifest=hashlib.sha256()
    for number, start in enumerate(range(0,len(items),PAGE)):
        raw=encode(items[start:start+PAGE]).encode()
        h=hashlib.sha256(raw).digest()
        db.execute('INSERT INTO opening_catalog VALUES(?,?,?,?)',(tid,number,h,zlib.compress(raw,4)))
        manifest.update(h)
    # Preserve the original setup hash on conversion, including the historical
    # whitespace of JSON used by older roster revisions.
    lean={k:v for k,v in settings.items() if k!='openings'}
    spec={'version':1,'count':len(items),'sha256':manifest.hexdigest(),
          'settings_sha256':hashlib.sha256((original_json or encode(settings)).encode()).hexdigest(),
          'conditions_sha256':hashlib.sha256(encode(lean).encode()).hexdigest()}
    compact={(MARKER if k=='openings' else k):(spec if k=='openings' else value)
             for k,value in settings.items()}
    return encode(compact)


def settings_hash(raw, expanded):
    from .store import encode
    if MARKER in raw:
        spec=json.loads(raw).get(MARKER)
        if spec:
            lean={k:v for k,v in expanded.items() if k!='openings'}
            if spec.get('conditions_sha256')==hashlib.sha256(encode(lean).encode()).hexdigest():
                return spec['settings_sha256']
            raw=encode(expanded)
    return hashlib.sha256(raw.encode()).hexdigest()


class PageList:
    """Read-only position source. It never escapes to a live game task."""
    def __init__(self, db, tid, spec):
        self.db=db
        self.tid=tid
        if spec.get('version')!=1 or type(spec.get('count')) is not int or spec['count']<=0:
            raise BadRecord('Unknown opening catalogue version or size')
        self.size=spec['count']
        self.digest=spec['sha256']
        self.pages=OrderedDict()

    def __len__(self):
        return self.size

    def _decode(self, page, digest, compressed):
        raw=inflate_zlib(compressed)
        if hashlib.sha256(raw).digest()!=digest:
            raise BadRecord('A starting-position page failed verification')
        items=json.loads(raw)
        if not isinstance(items,list) or len(items)!=min(PAGE,self.size-page*PAGE):
            raise BadRecord('Unexpected number of saved starting positions')
        return items

    def __getitem__(self,index):
        if not 0<=index<self.size:
            raise IndexError(index)
        page,i=divmod(index,PAGE)
        if page not in self.pages:
            row=self.db.execute('SELECT digest,body FROM opening_catalog WHERE tid=? AND page=?',(self.tid,page)).fetchone()
            if not row:
                raise BadRecord('A starting-position page is missing')
            self.pages[page]=self._decode(page,*row)
            if len(self.pages)>CACHE_PAGES:
                self.pages.popitem(last=False)
        self.pages.move_to_end(page)
        return self.pages[page][i]

    def full(self):
        manifest=hashlib.sha256()
        items=[]
        for page,digest,body in self.db.execute('SELECT page,digest,body FROM opening_catalog WHERE tid=? ORDER BY page',(self.tid,)):
            if page*PAGE!=len(items):
                raise BadRecord('Opening catalogue page order is invalid')
            items.extend(self._decode(page,digest,body))
            manifest.update(digest)
        if len(items)!=self.size or manifest.hexdigest()!=self.digest:
            raise BadRecord('The opening catalogue failed verification')
        return items


def expand(db,tid,settings):
    spec=settings.get(MARKER)
    if spec is not None:
        values=PageList(db,tid,spec).full()
        return {('openings' if k==MARKER else k):(values if k==MARKER else v)
                for k,v in settings.items()}
    return settings
