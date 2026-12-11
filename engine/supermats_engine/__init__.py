"""SuperMats image engine.

Runs as a child process of the SketchUp extension and answers JSON-RPC 2.0
requests, one JSON object per line on stdin/stdout. All image processing and
library work happens here so SketchUp itself never blocks.
"""

__version__ = "0.10.3"
