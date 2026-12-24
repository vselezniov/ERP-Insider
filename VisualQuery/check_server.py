"""
Сквозная проверка HTTP-сервера:
  1. «Пустые» запасные сокеты браузера не блокируют ответы другим запросам.
  2. Ctrl+C (SIGINT / CTRL_BREAK) завершает процесс сразу, не дожидаясь висящих сокетов.

Запуск: python check_server.py  (порт 8765 должен быть свободен).
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"


def main() -> int:
    _use_utf8_console()
    proc = _launch_server()
    failures = 0
    try:
        if not _wait_for_port(proc, timeout_sec=5.0):
            return 1
        if not _verify_idle_sockets_do_not_block():
            failures += 1
    finally:
        if not _stop_gracefully(proc, timeout_sec=5.0):
            failures += 1
    return 1 if failures else 0


# ================================================================ шаги проверки
def _launch_server() -> subprocess.Popen:
    # На Windows создаём отдельную группу процессов, чтобы сигнал остановки (CTRL_BREAK)
    # пришёл только дочернему серверу и не убил сам тестовый скрипт.
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.Popen(
        [sys.executable, "builder_server.py", "--no-browser"],
        cwd=HERE,
        creationflags=flags,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


def _wait_for_port(proc: subprocess.Popen, timeout_sec: float) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else "").strip()
            print(f"[СБОЙ] сервер завершился при старте (код {proc.returncode}): {err}")
            return False
        try:
            socket.create_connection((HOST, PORT), timeout=0.2).close()
            return True
        except OSError:
            time.sleep(0.1)
    print(f"[СБОЙ] сервер не открыл порт {PORT} за {timeout_sec:.0f} с")
    return False


def _verify_idle_sockets_do_not_block() -> bool:
    """Имитируем 3 «пустых» сокета Chrome: однопоточный сервер завис бы на первом из них."""
    idle: list[socket.socket] = []
    started = time.time()
    try:
        idle = [socket.create_connection((HOST, PORT)) for _ in range(3)]
        urllib.request.urlopen(f"{URL}/api/meta", timeout=3).read()
        urllib.request.urlopen(f"{URL}/", timeout=3).read()
        elapsed = time.time() - started
        print(f"[ОК] страница и /api/meta отвечают при открытых пустых соединениях ({elapsed:.2f} с)")
        return True
    except OSError as problem:
        print(f"[СБОЙ] сервер завис: {problem}")
        return False
    finally:
        for sock in idle:
            sock.close()


def _stop_gracefully(proc: subprocess.Popen, timeout_sec: float) -> bool:
    started = time.time()
    if proc.poll() is None:
        stop_signal = signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT
        proc.send_signal(stop_signal)
    try:
        proc.wait(timeout=timeout_sec)
        print(f"[ОК] сервер остановился за {time.time() - started:.2f} с")
        return True
    except subprocess.TimeoutExpired:
        proc.kill()
        print(f"[СБОЙ] сервер не остановился за {timeout_sec:.0f} с")
        return False


def _use_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    raise SystemExit(main())