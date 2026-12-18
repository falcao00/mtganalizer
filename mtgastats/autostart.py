"""Abrir o MTGA Stats junto com o MTG Arena (Windows).

Com a opção ligada, o app se registra para iniciar com o Windows em modo vigia
(`--watch`): um processo sem janela que confere a cada poucos segundos se o MTGA.exe
abriu e, quando abre, inicia o MTGA Stats. Desligar a opção apaga o registro, e o
vigia em execução percebe isso e se encerra sozinho.
"""
import os
import subprocess
import sys
import time

from .collection import find_arena_pid

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "MTGA Stats (MTG Arena)"
WINDOW_MUTEX = "Local\\MTGAStats.Window"
WATCHER_MUTEX = "Local\\MTGAStats.Watcher"
INTERVAL = 5   # segundos entre uma conferência e outra

SUPPORTED = sys.platform == "win32"

if SUPPORTED:
    import ctypes
    import winreg
    from ctypes import wintypes as wt

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateMutexW.restype = wt.HANDLE
    _k32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    _k32.OpenMutexW.restype = wt.HANDLE
    _k32.OpenMutexW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    _k32.CloseHandle.argtypes = [wt.HANDLE]
    SYNCHRONIZE = 0x00100000
    ERROR_ALREADY_EXISTS = 183


def _app_command(*args):
    """Linha de comando que abre o app: o exe empacotado ou o app.py com o pythonw."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
        cmd = [pyw if os.path.exists(pyw) else exe, script]
    return cmd + list(args)


def _spawn(cmd):
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if SUPPORTED else 0
    subprocess.Popen(cmd, close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _registered():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, VALUE)[0]
    except OSError:
        return None


def _mutex_exists(name):
    h = _k32.OpenMutexW(SYNCHRONIZE, False, name)
    if h:
        _k32.CloseHandle(h)
        return True
    return False


def claim(name):
    """Cria o mutex com esse nome; devolve None se outro processo já o tem."""
    h = _k32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(h)
        return None
    return h


def is_enabled():
    return SUPPORTED and _registered() is not None


def set_enabled(on):
    if not SUPPORTED:
        return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(_app_command("--watch")))
        else:
            try:
                winreg.DeleteValue(k, VALUE)
            except FileNotFoundError:
                pass
    if on:
        ensure_watcher()
    return is_enabled()


def ensure_watcher():
    """Com a opção ligada, atualiza o caminho registrado e inicia o vigia se ele não estiver rodando."""
    if not is_enabled():
        return
    cmd = subprocess.list2cmdline(_app_command("--watch"))
    if _registered() != cmd:   # o app mudou de pasta (ou foi reinstalado em outro lugar)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, cmd)
    if not _mutex_exists(WATCHER_MUTEX):
        _spawn(_app_command("--watch"))


def watch():
    """Laço do vigia: abre o app quando o Arena abre (uma vez por abertura do Arena)."""
    if not SUPPORTED or not claim(WATCHER_MUTEX):
        return
    was_running = find_arena_pid() is not None   # Arena já aberto ao ligar a opção: não abre na hora
    while is_enabled():
        running = find_arena_pid() is not None
        if running and not was_running and not _mutex_exists(WINDOW_MUTEX):
            _spawn(_app_command())
        was_running = running
        time.sleep(INTERVAL)
