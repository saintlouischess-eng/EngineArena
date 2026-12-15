"""Bounded PGN downloads from immutable records in a consistent WAL snapshot."""
import asyncio
from itertools import islice
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import zlib
from aiohttp import web
from .pgn_format import PgnContext, render_attempt, options
from .pgn_options import normalize,from_query


class RecordedPgnReader:
    """Stream original score sheets, filtered to the current official attempts.

    Each row is the journal at completion, not a new interpretation of old
    moves. Neither a previous attempt nor a game withdrawn from the standings
    may leak into this export. A missing sheet fails the whole download.
    """
    def __init__(self,path,tid):
        from .game_archive import RecordStreams
        self.db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=30)
        try:
            self.db.execute('PRAGMA query_only=ON')
            self.db.execute('BEGIN')
            if not self.db.execute('SELECT 1 FROM tournaments WHERE id=?',(tid,)).fetchone():
                raise ValueError('Tournament not found')
            self.streams=RecordStreams(self.db)
            self.count=self.db.execute('''SELECT coalesce(sum(n),0) FROM game_counts
                  WHERE tid=? AND invalid=0 AND has_official=1''',(tid,)).fetchone()[0]
            self.cursor=self.db.execute('''SELECT g.number,g.official,o.stream,o.pgn
              FROM games g LEFT JOIN outbox o ON o.aid=g.official
              WHERE g.tid=? AND g.invalid=0 AND g.official IS NOT NULL
              ORDER BY g.number''',(tid,))
            self.games=0
        except BaseException:
            self.db.close()
            raise

    def next_sheet(self):
        from .game_archive import pgn_text
        from .record_codec import BadRecord
        row=self.cursor.fetchone()
        if not row:
            if self.games!=self.count:
                raise BadRecord('Official game count changed in a recorded PGN snapshot.')
            return None
        number,aid,stream,pgn=row
        if stream!='games':raise BadRecord('Missing official score sheet in the PGN journal.')
        text=pgn_text(self.db,aid,pgn,self.streams)
        if not text:raise BadRecord('Empty official score sheet in the PGN journal.')
        self.games+=1
        return number+1,text

    def chunk(self):
        out=bytearray()
        for _ in range(128):
            entry=self.next_sheet()
            if entry is None:break
            out.extend(entry[1].encode('utf-8'))
            if len(out)>=512*1024:break
        return bytes(out)

    def close(self):
        try:self.streams.close()
        finally:self.db.close()


class OfficialPgnReader:
    def __init__(self,path,tid,style='compact',perspective='engine',annotations=None,*,export_options=None,roster_revision=None):
        self.style,self.perspective,self.annotations=options(style,perspective,annotations)
        self.export_options=normalize(export_options) if export_options is not None else None
        self.db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=30)
        try:
            self.db.execute('BEGIN')
            self.context=PgnContext(self.db,tid)
            if roster_revision is not None:
                import json
                saved=self.db.execute('SELECT body FROM rr_revisions WHERE tid=? AND revision=?',(tid,int(roster_revision))).fetchone()
                if not saved:raise ValueError('Roster revision not found')
                from .roster_history import full_text,game_rows
                body=json.loads(full_text(self.db,tid,int(roster_revision),saved[0]))
                self.context.settings=body['settings'];self.context.name=body['name']
                self.context.settings.pop('openings',None)
                self.context.settings.pop('rr_extensions',None)
                self.cursor=((aid,) for _,_,aid in game_rows(self.db,tid,int(roster_revision),saved[0]))
            else:
                self.cursor=self.db.execute('''SELECT official FROM games
                    WHERE tid=? AND invalid=0 AND official IS NOT NULL ORDER BY number''',(tid,))
        except BaseException:
            self.db.close();raise

    def chunk(self):
        return ''.join(render_attempt(self.db,r[0],self.style,self.perspective,self.annotations,self.context,export_options=self.export_options)
                       for r in islice(self.cursor,16)).encode('utf-8')

    def close(self):self.db.close()


def preview(path,tid,settings):
    if settings=={'preset':'recorded'}:
        from contextlib import closing
        with closing(RecordedPgnReader(path,tid)) as reader:
            entry=reader.next_sheet()
            if not entry:return {'pgn':'','game_number':None,'headers':[],'truncated':False}
            return preview_text(entry[1],entry[0])
    choices=normalize(settings)
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=30)
    try:
        db.execute('BEGIN');context=PgnContext(db,tid)
        row=db.execute('SELECT official,number FROM games WHERE tid=? AND invalid=0 AND official IS NOT NULL ORDER BY number LIMIT 1',(tid,)).fetchone()
        if not row:return {'pgn':'','game_number':None,'headers':[],'truncated':False}
        text=render_attempt(db,row[0],context=context,export_options=choices)
        return preview_text(text,row[1]+1)
    finally:db.close()


def preview_text(text,number):
    import re
    headers=re.findall(r'^\[(\w+) ',text.split('\n\n',1)[0],re.M)
    return {'pgn':text[:100000],'game_number':number,'headers':headers,'truncated':len(text)>100000,'characters':len(text)}


async def stream_official(request,path,tid):
    # One ordered reader worker per download; network backpressure limits queued
    # data to one chunk. Cancellation queues close after any in-flight read.
    filetype=request.query.get('filetype','pgn')
    if filetype not in ('pgn','txt','pgn.gz'):raise ValueError('Unknown game export file type')
    recorded=request.query.get('preset')=='recorded'
    if recorded and set(request.query)-{'token','preset','filetype','language'}:
        raise ValueError('A recorded PGN preserves the original choices. Select another preset for custom formatting.')
    annotations=request.query.get('annotations')
    annotations=None if annotations is None else [v for v in annotations.split(',') if v]
    presentation=None if recorded else from_query(request.query)
    executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='PgnDownload')
    loop=asyncio.get_running_loop();reader=[]
    compressor=zlib.compressobj(4,zlib.DEFLATED,31) if filetype=='pgn.gz' else None
    def open_reader():
        if recorded:reader.append(RecordedPgnReader(path,tid))
        else:reader.append(OfficialPgnReader(path,tid,request.query.get('style','compact'),
              request.query.get('perspective','engine'),annotations,export_options=presentation,
              roster_revision=request.query.get('roster_revision')))
    def read():
        chunk=reader[0].chunk()
        if compressor:return (compressor.compress(chunk),False) if chunk else (compressor.flush(),True)
        return chunk,not chunk
    def close():
        if reader:reader[0].close()
    try:
        await loop.run_in_executor(executor,open_reader)
        content_type={'txt':'text/plain; charset=utf-8','pgn':'application/x-chess-pgn; charset=utf-8',
                      'pgn.gz':'application/gzip'}[filetype]
        chunk,done=await loop.run_in_executor(executor,read)
        response=web.StreamResponse(headers={'Content-Type':content_type,
            'Content-Disposition':f'attachment; filename="official-{tid}.{filetype}"'})
        await response.prepare(request)
        try:
            while True:
                if chunk:await response.write(chunk)
                if done:break
                chunk,done=await loop.run_in_executor(executor,read)
            await response.write_eof()
        except BaseException:
            # After HTTP headers are sent, fail the chunked transfer rather
            # than making a partial database read look like a complete PGN.
            if request.transport is not None:request.transport.abort()
            raise
        return response
    finally:
        try:await asyncio.shield(loop.run_in_executor(executor,close))
        finally:executor.shutdown(wait=False)
