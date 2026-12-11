"""ops — git helpers, backup/restore, completions, workflows, templates.

CLI-only surface (`aledger git|backup|restore|completions|workflow|
template`, dispatched by ops.cli.main). Nothing here is exposed to
the web UI: in particular workflows can never be created or run
from the web. No shell is ever invoked; subprocesses use argv lists.
"""
__all__: list[str] = []
