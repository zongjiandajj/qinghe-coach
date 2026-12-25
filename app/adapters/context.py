from contextvars import ContextVar

active_run = ContextVar("active_run", default=None)
