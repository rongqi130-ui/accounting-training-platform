"""Stop admitting WSGI requests and wait for accepted work to finish."""
from threading import Condition


class ActiveResponse:
    def __init__(self, iterable, finished):
        self.iterable = iterable
        self.iterator = iter(iterable)
        self.finished = finished
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        try:
            return next(self.iterator)
        except BaseException:
            self.close()
            raise

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                close = getattr(self.iterable, "close", None)
                if close:
                    close()
            finally:
                self.finished()


class DrainGate:
    def __init__(self, application):
        self.application = application
        self.condition = Condition()
        self.stopping = False
        self.active = 0

    def __call__(self, environ, start_response):
        with self.condition:
            if self.stopping:
                start_response("503 Service Unavailable", [
                    ("Content-Type", "text/plain"), ("Retry-After", "30"),
                ])
                return [b"Service stopping. Please retry later."]
            self.active += 1
        try:
            return ActiveResponse(self.application(environ, start_response), self.finished)
        except BaseException:
            self.finished()
            raise

    def finished(self):
        with self.condition:
            self.active -= 1
            self.condition.notify_all()

    def drain(self, timeout):
        with self.condition:
            self.stopping = True
            return self.condition.wait_for(lambda: self.active == 0, timeout)
