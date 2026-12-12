"""
Gunicorn configuration.

post_fork restarts the asyncio event loop thread inside each worker process.
This is required because threads do not survive a fork — without this,
run_coroutine_threadsafe() submits to a dead loop and the bot never responds.
"""

import threading
import asyncio


def post_fork(server, worker):
    """Called in the worker process just after forking from the master."""
    import bot  # import the already-loaded module

    # Create a fresh event loop for this worker process
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    bot._loop = loop

    # Re-initialize PTB on the new loop (must run before serving requests)
    loop.run_until_complete(bot.ptb_app.initialize())

    # Start the loop running in a background thread
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    bot._loop_thread = t
