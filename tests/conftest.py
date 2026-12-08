"""Test configuration.

On Windows, asyncio needs a local TCP socket pair for its event loop, which
the Home Assistant test plugin blocks. Turn that guard off there (tests only).
"""

import sys

if sys.platform == "win32":
    import pytest_socket

    pytest_socket.disable_socket = lambda *args, **kwargs: None
