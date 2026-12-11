"""Thread-safe Server-Sent Events 브로커."""
import json
import queue
import threading


def format_event(event, data):
    return ("event: %s\ndata: %s\n\n" % (event, json.dumps(data, ensure_ascii=False))).encode("utf-8")


class Broker:
    """구독자마다 유한 큐를 두고 이벤트를 복사해 넣는다.

    큐가 가득 찬(읽지 않는) 구독자는 끊는다. 브라우저 EventSource가 재연결하면서
    /api/bootstrap을 다시 읽으므로 누락된 이벤트는 복구된다.
    """

    def __init__(self, max_pending=200):
        self._lock = threading.Lock()
        self._subscribers = set()
        self._max_pending = max_pending
        self._closed = False

    def subscribe(self):
        # 마지막 한 칸은 종료 신호(None)를 위해 남겨 둔다.
        q = queue.Queue(self._max_pending + 1)
        with self._lock:
            if self._closed:
                q.put_nowait(None)
            else:
                self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event, data):
        message = format_event(event, data)
        with self._lock:
            for q in list(self._subscribers):
                if q.qsize() >= self._max_pending:
                    self._subscribers.discard(q)
                    q.put_nowait(None)
                else:
                    q.put_nowait(message)

    def close(self):
        with self._lock:
            self._closed = True
            for q in self._subscribers:
                q.put_nowait(None)
            self._subscribers.clear()

    @property
    def subscriber_count(self):
        with self._lock:
            return len(self._subscribers)
