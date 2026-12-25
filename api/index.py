"""Vercel entry point: serves the whole app through the same request handler the local server uses.

Vercel runs this file as a serverless function. The code folder is read-only there, so new test evidence and model attempts
go to /tmp (the saved attempts in the repository stay readable for replay). Visitor sessions live in this function's
memory, so they last only while one instance stays warm. See docs/DEPLOY_VERCEL.md for what that means in practice.
"""
import dataclasses
import os
from http.server import BaseHTTPRequestHandler

os.environ.setdefault("RUNS_DIR", "/tmp/integration-builder/runs")
os.environ.setdefault("GENERATIONS_DIR", "/tmp/integration-builder/generations")

from app.config import Settings  # noqa: E402  (after the environment is prepared)
from app.server import Handler, configure  # noqa: E402

# Always a non-loopback bind here, whatever HOST the platform sets: the loopback-only Host check would reject every
# *.vercel.app request. (Vercel's own proxy fronts this function; the app is never reachable as a local-only server.)
configure(dataclasses.replace(Settings.from_env(), host="0.0.0.0"))


# Vercel finds a function by scanning this file for a literal `class handler(BaseHTTPRequestHandler)`; an alias such as
# `handler = Handler` is not detected ("pattern api/index.py doesn't match any Serverless Functions"). So the class is
# declared here and takes over every behaviour of the app's Handler.
class handler(BaseHTTPRequestHandler):
    pass


for _name, _value in vars(Handler).items():
    if _name not in ("__dict__", "__weakref__", "__module__", "__doc__"):
        setattr(handler, _name, _value)
