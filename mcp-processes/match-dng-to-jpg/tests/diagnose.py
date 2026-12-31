"""Temporary: what differs on Windows."""
import collections, faulthandler, os, sys, threading, traceback
import pytest
T = os.path.dirname(os.path.abspath(__file__))
class P:
    def pytest_collection_finish(self, session):
        w = next(m for n, m in sys.modules.items() if n == "window")
        import thumbnails
        made = thumbnails.Loader.__init__
        def init(self, size):
            made(self, size); print("LOADER", threading.active_count(), "".join(traceback.format_stack(limit=6)[:-1]) if threading.active_count() > 6 else "", flush=True)
        thumbnails.Loader.__init__ = init
        close = w.App._on_close
        def on_close(self):
            try:
                close(self)
            except BaseException:
                traceback.print_exc(); raise
            print("CLOSED", self._closing, self.run, flush=True)
        w.App._on_close = on_close
    def pytest_runtest_logfinish(self, nodeid, location):
        print("THREADS", dict(collections.Counter(t.name for t in threading.enumerate())), nodeid.split("::")[1], flush=True)
sys.exit(pytest.main(["-v", "-s", "-p", "no:cacheprovider", os.path.join(T, "test_window.py")] + sys.argv[1:], plugins=[P()]))
