"""Terminals in the page. Each is an ordinary SSH login as the person's own Linux user: this program
types nothing, knows no password, and never offers the Fleet page's own key."""
import fcntl
import os
import pty
import secrets
import signal
import struct
import subprocess
import termios
import threading
import time

KEEP = 300000        # bytes of output kept for a page that comes back
ALONE = 20 * 60      # seconds a terminal lives without anybody looking
MOST = 6             # per person


class Terminal:
    def __init__(self, who, name, user, host, known_hosts, size, run=None):
        self.id, self.who, self.name, self.user = secrets.token_hex(12), who, name, user
        self.data, self.start, self.done = b"", 0, False
        self.news = threading.Condition()
        self.watching, self.seen = 0, time.time()
        self.master, slave = pty.openpty()
        self.resize(*size)
        command = ["setsid", "--ctty", "--wait", "ssh", "-F", "/dev/null", "-tt", "-e", "none",
                   "-o", "UserKnownHostsFile=" + known_hosts, "-o", "StrictHostKeyChecking=yes",
                   "-o", "PubkeyAuthentication=no", "-o", "IdentityAgent=none", "-o", "GSSAPIAuthentication=no",
                   "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=20", "-l", user,
                   "127.0.0.1" if host == "local" else host]
        if run:
            command.append(run)
        env = {"PATH": "/usr/bin:/bin", "TERM": "xterm-256color", "LANG": "C.UTF-8", "HOME": "/nonexistent"}
        self.process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave, env=env, cwd="/", close_fds=True)
        os.close(slave)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while True:
            try:
                piece = os.read(self.master, 65536)
            except OSError:
                piece = b""
            with self.news:
                if piece:
                    self.data += piece
                    if len(self.data) > KEEP:
                        cut = len(self.data) - KEEP
                        self.data, self.start = self.data[cut:], self.start + cut
                else:
                    self.done = True
                self.news.notify_all()
            if not piece:
                break
        self.process.wait()
        os.close(self.master)

    def write(self, text):
        data = text.encode()
        while data and not self.done:
            data = data[os.write(self.master, data[:1024]):]

    def resize(self, cols, rows):
        if self.done:
            return
        cols, rows = max(10, min(500, int(cols))), max(4, min(200, int(rows)))
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def follow(self, position):
        """Yields (offset after, bytes), or None now and then when there is nothing to say."""
        with self.news:
            self.watching += 1
        try:
            while True:
                with self.news:
                    position = max(self.start, min(position, self.start + len(self.data)))
                    if position == self.start + len(self.data) and not self.done:
                        self.news.wait(15)
                    piece = self.data[position - self.start:][:65536]
                    finished = self.done and not piece
                if finished:
                    return
                position += len(piece)
                yield (position, piece) if piece else None
        finally:
            with self.news:
                self.watching -= 1
                self.seen = time.time()

    def close(self):
        if not self.done:
            try:
                self.process.send_signal(signal.SIGTERM)
                os.killpg(os.getpgid(self.process.pid), signal.SIGHUP) if os.getpgid(self.process.pid) != os.getpgid(0) else None
            except (ProcessLookupError, PermissionError):
                pass


class Terminals:
    def __init__(self, known_hosts):
        self.known_hosts, self.all, self.lock = known_hosts, {}, threading.Lock()
        threading.Thread(target=self.tidy, daemon=True).start()

    def open(self, who, name, user, host, size, run=None):
        with self.lock:
            if sum(1 for t in self.all.values() if t.who == who and not t.done) >= MOST:
                raise ValueError("You have %d terminals open. Close one first." % MOST)
            terminal = Terminal(who, name, user, host, self.known_hosts, size, run)
            self.all[terminal.id] = terminal
        return terminal

    def get(self, who, ident):
        terminal = self.all.get(ident)
        return terminal if terminal and terminal.who == who else None

    def mine(self, who):
        with self.lock:
            return [{"id": t.id, "name": t.name, "user": t.user} for t in self.all.values() if t.who == who and not t.done]

    def tidy(self):
        while True:
            time.sleep(30)
            with self.lock:
                for ident, t in list(self.all.items()):
                    if not t.watching and time.time() - t.seen > (60 if t.done else ALONE):
                        t.close()
                        del self.all[ident]
