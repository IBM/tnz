"""Session - an Ati session that can be used without switching by hand

The Ati class has a notion of a current session. Methods like send
and scrhas act on whichever session is current. A Session object
represents one session and makes sure it is the current session
before calling the corresponding Ati method.

Example:
    from tnz.ati import Ati
    from tnz.session import Session

    ati = Ati()
    ses1 = Session("SES1", session_host="host1")
    ses2 = Session("SES2", session_host="host2")

    ses1.send("[clear]")  # acts on SES1
    ses2.send("[clear]")  # acts on SES2, even though SES1 was current

Copyright 2026 IBM Inc. All Rights Reserved.

SPDX-License-Identifier: Apache-2.0
"""


class Session:
    """A single Ati session.

    Methods of Ati that act on the current session are available
    here. Each makes this session the current session of the Ati
    instance, if it is not already, and then calls the Ati method.
    """

    def __init__(self, name, /, *, ati=None, **kwargs):
        """Create (or attach to) the named session.

        Args:
            name: The name of the session.
            ati: The Ati instance that manages the session.
            **kwargs: session24 or any session_ variables (for example
                session_host, session_port, session_ssl,
                session_ps_size, session_code_page,
                session_tn_enhanced, session_lu_name or
                session_device_type). These apply to session creation
                and are restored afterward.

        Raises:
            TypeError: If an unexpected keyword argument is passed.
            ValueError: If name is not uppercase or already in sessions.
        """
        for key in kwargs:
            if key != "session24" and not key.startswith("session_"):
                raise TypeError(f"unexpected keyword argument {key!r}")

        if name != name.upper().strip() or " " in name:
            raise ValueError("name must be uppercase without spaces")

        if ati is None:
            from .ati import ati

        if name in ati.sessions.split():
            raise ValueError("name already in sessions")

        self.__ati = ati
        self.__name = name

        # Ati variables are global to the Ati instance. Set only for
        # the creation of this session.

        old = {}
        try:
            for key, value in kwargs.items():
                unam = key.upper()
                old[unam] = ati[unam]
                ati.set(unam, value)

            ati.set("SESSION", self.__name)
            if int(ati.rc) != 0:
                raise RuntimeError("error establishing session")

        finally:
            for unam, value in old.items():
                if value is None:
                    ati.drop(unam)
                else:
                    ati.set(unam, value)

    # Methods that act on the session

    async def drop(self):
        """Drop this session."""
        self.__session_check()
        tns = self.__ati.get_tnz()
        self.__ati.drop("SESSION")
        while not tns.seslost:
            await tns._wait_async()

        tns.seslost = True  # clear any exc that may ref tns
        self.__ati = None

    def extract(self, *args, wc=None):
        """Extract text from the session screen.

        See Ati.extract for full usage details.

        Args:
            *args: Positional arguments passed to Ati.extract.
            wc: Optional wildcard character.

        Returns:
            The extracted text string or list of strings.
        """
        self.__session_check()
        return self.__ati.extract(*args, wc=wc)

    def scrhas(self, *args, wc=None):
        """Check if session screen contains text.

        See Ati.scrhas for full usage details.

        Args:
            *args: Positional arguments passed to Ati.scrhas.
            wc: Optional wildcard character.

        Returns:
            bool: True if screen contains the text, False otherwise.
        """
        self.__session_check()
        return self.__ati.scrhas(*args, wc=wc)

    def send(self, *args):
        """Send keys and text to the session.

        See Ati.send for full usage details.

        Args:
            *args: Strings and key sequences to send.
        """
        self.__session_check()
        return self.__ati.send(*args)

    async def wait(self, *args, keylock=False):
        """Wait for a condition or timeout on this session.

        Args:
            *args: Optional timeout and/or condition callable.
            keylock: Expected keylock state (True for locked, False for
                unlocked, or None to ignore). Defaults to False.

        Returns:
            int: Wait return code (0 for timeout, 1 for satisfied,
                12 for session lost).

        Raises:
            ValueError: If a boolean is passed as condition argument.
        """
        if args and isinstance(args[-1], bool):
            raise ValueError("bool not supported")

        self.__session_check()
        assert keylock in (True, False, None)
        if keylock is not None and args and callable(args[-1]):
            # Add KEYLOCK checking to conditional wait
            condition = args[-1]
            keylock = "1" if keylock else "0"

            def condition_and_keylock_check():
                self.__session_check()
                return self.keylock == keylock and condition()

            args = list(args)
            args[-1] = condition_and_keylock_check

        elif keylock is not None:
            # Add KEYLOCK checking to unconditional wait
            # TODO need to figure out ONERROR processing
            keylock = "1" if keylock else "0"

            def keylock_check():
                self.__session_check()
                return self.keylock == keylock

            args = list(args)
            args.append(keylock_check)

        # await self.__ati.get_tnz(self.__name)._wait_async()
        return await self.__ati._wait_async(*args)

    # Read-only properties for the session

    @property
    def name(self):
        """The name of the session."""
        return self.__name

    @property
    def curcol(self):
        """The cursor column of the session screen. See Ati.curcol."""
        self.__session_check()
        return self.__ati.curcol

    @property
    def currow(self):
        """The cursor row of the session screen. See Ati.currow."""
        self.__session_check()
        return self.__ati.currow

    @property
    def keylock(self):
        """The keyboard lock status of the session. See Ati.keylock."""
        self.__session_check()
        return self.__ati.keylock

    @property
    def maxcol(self):
        """The maximum columns of the session screen. See Ati.maxcol."""
        self.__session_check()
        return self.__ati.maxcol

    @property
    def maxrow(self):
        """The maximum rows of the session screen. See Ati.maxrow."""
        self.__session_check()
        return self.__ati.maxrow

    # Private methods

    def __session_check(self):
        """Make this session the current session of Ati.

        Raises:
            RuntimeError: If session was dropped or lost.
        """
        if ati := self.__ati:
            if ati.session != self.__name:
                if self.__name not in ati.sessions.split():
                    raise RuntimeError("session lost")

                if ati.set("SESSION", self.__name) != 1:
                    if ati.rc == 0:
                        ati.drop("SESSION")

                    raise RuntimeError("session lost")
        else:
            raise RuntimeError("session was dropped")


def run(coro):
    """Run coroutine coro in a thread with a zti instance.

    When a zti instance cannot be created, coro is run directly.

    Args:
        coro: The coroutine to run.

    Returns:
        The result of the coroutine.

    Raises:
        Any exception raised by coro.
    """
    import asyncio
    from . import ati

    return ati.run(asyncio.run, coro)
