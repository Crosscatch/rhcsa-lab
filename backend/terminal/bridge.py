"""Single-purpose virsh console PTY. No interactive virsh or host shell."""
import asyncio
import errno
import fcntl
import os
import pty
import struct
import termios
import tty

from starlette.websockets import WebSocketDisconnect

from backend.virtualization.guest import execute


async def ready(fd, write=False):
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    add = loop.add_writer if write else loop.add_reader
    remove = loop.remove_writer if write else loop.remove_reader
    def wake():
        if not future.done():
            future.set_result(None)
    add(fd, wake)
    try:
        await future
    finally:
        remove(fd)


async def bridge(ws, dom, port, active):
    await ws.accept()
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    try:
        proc = await asyncio.create_subprocess_exec("virsh", "-c", "qemu:///system", "console",
            dom.UUIDString(), f"serial{port}", "--safe", stdin=slave, stdout=slave, stderr=slave)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)

    async def outgoing():
        while active():
            await ready(master)
            try:
                data = os.read(master, 16384)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    return
                raise
            if not data:
                return
            await ws.send_bytes(data)

    async def incoming():
        while active():
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect" or not active():
                return
            if msg.get("bytes") is not None:
                data = msg["bytes"]
                if len(data) > 32768:
                    return
                while data and active():
                    try:
                        data = data[os.write(master, data):]
                    except BlockingIOError:
                        await ready(master, True)
            elif msg.get("text", "").startswith("resize "):
                _, cols, rows = msg["text"].split()
                cols, rows = int(cols), int(rows)
                if 2 <= rows <= 300 and 2 <= cols <= 600:
                    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                    try:
                        await execute(dom, ["stty", "-F", f"/dev/ttyS{port}", "rows", str(rows), "cols", str(cols)], 2)
                    except RuntimeError:
                        pass  # Boot console can be used before the agent starts.

    async def watch():
        while active():
            await asyncio.sleep(.25)

    tasks = [asyncio.create_task(fn()) for fn in (outgoing, incoming, watch)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, OSError, ValueError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        os.close(master)
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        await proc.wait()
        try:
            await ws.close(code=1000 if active() else 1008)
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass
