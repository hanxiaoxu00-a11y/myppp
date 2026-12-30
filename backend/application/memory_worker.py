"""只在显式开启批量提取时启动一个后台线程。"""
from threading import Event, Thread

from backend.application.long_term_memory import BATCH_SIZE, classify


class MemoryWorker:
    def __init__(self, store, generate):
        self.store = store
        self.generate = generate
        self.wake = Event()
        self.stop = Event()
        self.thread = Thread(target=self._run, name="memory-extract", daemon=True)

    def start(self):
        self.thread.start()
        self.wake.set()

    def close(self):
        # 等待正在处理的整批，未满一批的候选留在 SQLite。
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def _run(self):
        try:
            while True:
                self.wake.wait()
                self.wake.clear()
                while job := self.store.claim(BATCH_SIZE):
                    token, role, batch = job
                    try:
                        chosen = classify(batch, lambda messages: self.generate(role, messages))
                        self.store.finish(token, role, batch, chosen)
                    except Exception:
                        self.store.release(token)
                        raise
                if self.stop.is_set() and not self.wake.is_set():
                    return
        except Exception as exc:
            # 不能打印供应商异常正文，可能包含私人消息。
            print(f"记忆批量提取暂停（{type(exc).__name__}），候选保留至下次开启。")
