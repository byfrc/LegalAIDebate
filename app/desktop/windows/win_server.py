"""Windows entry for the private desktop service."""
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
from pathlib import Path
import queue
import sys
import threading
import time
import traceback
from server import serve, PROTOCOL
from ollama_runtime import owned

def main():
    root, frontend = map(Path, sys.argv[1:3])
    root.mkdir(parents=True, exist_ok=True)
    control = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    # A blocking CRT stdin read on a worker competes with native libraries
    # initialized on the main thread. Read the host's pipe through Win32.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    read_file = kernel.ReadFile
    read_file.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    read_file.restype = wintypes.BOOL
    peek_pipe = kernel.PeekNamedPipe
    peek_pipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                          ctypes.POINTER(wintypes.DWORD)]
    peek_pipe.restype = wintypes.BOOL
    input_handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    pending = bytearray()
    block = ctypes.create_string_buffer(4096)

    def receive_line():
        while b'\n' not in pending:
            available = wintypes.DWORD()
            count = wintypes.DWORD()
            if peek_pipe(input_handle, None, 0, None, ctypes.byref(available), None):
                # Leave the idle pipe free while native modules initialize.
                # This thread is the only reader, so the reported bytes are ours.
                if not available.value:
                    time.sleep(0.1)
                    continue
                if read_file(input_handle, block, min(available.value, len(block)),
                             ctypes.byref(count), None) and count.value:
                    pending.extend(block.raw[:count.value])
                    if len(pending) > 65536:
                        os._exit(2)
                    continue
            try:
                owned.shutdown()
            finally:
                os._exit(0)
        line, _, extra = pending.partition(b'\n')
        pending[:] = extra
        return json.loads(line.decode('utf-8-sig'))
    hello = receive_line()
    token = hello['token']
    def report(kind, **details):
        print(json.dumps(dict(event=kind, protocol=PROTOCOL, token=token, **details)), file=control)
    inbox = queue.Queue()
    def listen():
        while True:
            inbox.put(receive_line())
    threading.Thread(target=listen, daemon=True).start()
    try:
        with (root/'.desktop.lock').open('a+b') as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                report('busy')
                return
            serve(root, frontend, inbox.get, report, token, hello.get('chooseModel') is True,
                  skip_model=hello.get('skipModel') is True)
    except Exception as exc:
        traceback.print_exc()
        report('error',message=str(exc))
        sys.exit(1)

if __name__=='__main__':
    main()
