"""pytest configuration for tnz tests."""

import os


def _clear_session_environment():
    """Delete SESSION_* (all uppercase) and SESSION24 variables.

    Values such as SESSION_PS_SIZE=MAX can cause tests to fail when run
    in an environment without a terminal.
    """
    for name in list(os.environ):
        if name == "SESSION24" or (
            name.startswith("SESSION_") and name.isupper()
        ):
            del os.environ[name]


# Done at import time so the variables are gone before any test module
# (or the tnz package) is imported and reads the environment.
_clear_session_environment()
