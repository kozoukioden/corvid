"""Capability modules. Each registers its tasks with @task on import.

Listed explicitly so frozen builds (PyInstaller) load them without filesystem scanning.
"""

ALL = (
    "username", "email", "phone", "search", "infra", "leaks", "identity", "image", "geo", "forensics",
    "archive", "cases", "report", "monitor", "footprint", "opsec", "autopilot", "sitesdb",
)
