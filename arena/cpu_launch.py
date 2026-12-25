"""Constrain the new child before it runs its loader or reads a UCI option."""
import ctypes as C
from ctypes import wintypes as W
import os
import subprocess
import psutil


def check(ok):
    if not ok:
        raise C.WinError(C.get_last_error())


def api(lib, name, args, result=W.BOOL):
    fn=getattr(lib,name)
    fn.argtypes=args
    fn.restype=result
    return fn


def ordinary_memory(k, child):
    """Only remove Lock Pages from this suspended child's primary token.

    Never enable privileges, change the parent token, driver or account policy.
    """
    a=C.WinDLL('advapi32',use_last_error=True)
    open_token=api(a,'OpenProcessToken',[W.HANDLE,W.DWORD,C.POINTER(W.HANDLE)])
    read_token=api(a,'GetTokenInformation',[W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.POINTER(W.DWORD)])
    lookup=api(a,'LookupPrivilegeValueW',[W.LPCWSTR,W.LPCWSTR,C.c_void_p])
    adjust=api(a,'AdjustTokenPrivileges',[W.HANDLE,W.BOOL,C.c_void_p,W.DWORD,C.c_void_p,C.c_void_p])
    token,parent=W.HANDLE(),W.HANDLE()
    def identity(handle):
        info=C.create_string_buffer(128)
        size=W.DWORD()
        check(read_token(handle,10,info,C.sizeof(info),C.byref(size)))
        return info.raw[:8]
    try:
        check(open_token(child,0x28,C.byref(token)))
        check(open_token(api(k,'GetCurrentProcess',[],W.HANDLE)(),8,C.byref(parent)))
        if identity(token)==identity(parent):
            raise OSError('Cannot isolate this engine’s large-page policy.')
        req=(W.DWORD*4)(1,0,0,4)  # one LUID, SE_PRIVILEGE_REMOVED
        check(lookup(None,'SeLockMemoryPrivilege',C.byref(req,4)))
        C.set_last_error(0)
        check(adjust(token,False,C.byref(req),0,None,None))
        code=C.get_last_error()
        if code not in (0,1300):raise C.WinError(code)  # not assigned is already safe
    finally:
        for h in (parent,token):
            if h:k.CloseHandle(h)


def restricted(args,job,cpus,ordinary_pages=False,**kwargs):
    if os.name!='nt' or not cpus or job is None or not job.handle:
        raise OSError('A Windows CPU assignment and job are required.')
    kwargs['creationflags']=kwargs.get('creationflags',0)|4  # CREATE_SUSPENDED
    proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kwargs)
    try:
        k=job.k
        job.assign(proc.pid)
        mask=sum(1<<n for n in set(cpus))
        p=psutil.Process(proc.pid)
        handle=k.OpenProcess(0x0600,False,proc.pid)
        check(handle)
        try:
            check(api(k,'SetProcessAffinityMask',[W.HANDLE,C.c_size_t])(handle,mask))
            if ordinary_pages:ordinary_memory(k,handle)
            if set(p.cpu_affinity())!=set(cpus):raise OSError('CPU mask readback mismatch')
        finally:k.CloseHandle(handle)
        # subprocess closes its copy of the primary thread handle. Only the
        # never-started primary thread is eligible here. Reject ambiguity.
        threads=p.threads()
        if len(threads)!=1:raise OSError('Could not identify suspended primary thread')
        h=api(k,'OpenThread',[W.DWORD,W.BOOL,W.DWORD],W.HANDLE)(0x802,False,threads[0].id)
        check(h)
        try:
            if api(k,'GetProcessIdOfThread',[W.HANDLE],W.DWORD)(h)!=proc.pid:
                raise OSError('Primary thread does not belong to the engine')
            if api(k,'ResumeThread',[W.HANDLE],W.DWORD)(h)!=1:
                raise OSError('Unexpected engine startup state')
        finally:k.CloseHandle(h)
        return proc
    except BaseException as exc:
        try:
            proc.kill()
            proc.wait(timeout=5)
        finally:
            for f in (proc.stdin,proc.stdout,proc.stderr):f.close()
        if isinstance(exc,psutil.Error):raise OSError('Cannot verify suspended child') from exc
        raise
