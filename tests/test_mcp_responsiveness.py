"""Keep MCP control messages responsive without overlapping workspace operations."""
import asyncio
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from mcp_server import server


class Responsiveness(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.app = server(work.name, only="psasp_doctor")

    async def test_ping_arrives_during_a_synchronous_tool(self):
        loop = asyncio.get_running_loop()
        started, release = asyncio.Event(), threading.Event()

        def slow_call(command):
            loop.call_soon_threadsafe(started.set)
            return {"ping_before_completion": release.wait(3)}

        with patch("pfkit.service.Service.call", side_effect=slow_call):
            async with create_connected_server_and_client_session(self.app) as client:
                pending = asyncio.create_task(client.call_tool("psasp_doctor", {}))
                try:
                    await asyncio.wait_for(started.wait(), 5)
                    await asyncio.wait_for(client.send_ping(), 5)
                finally:
                    release.set()
                reply = await pending
        self.assertFalse(reply.isError)
        self.assertTrue(reply.structuredContent["ping_before_completion"])

    async def test_cancel_does_not_overlap_running_work_or_execute_cancelled_queue(self):
        loop = asyncio.get_running_loop()
        started, release = asyncio.Event(), threading.Event()
        calls = []

        def operation(command):
            calls.append("enter")
            if len(calls) == 1:
                loop.call_soon_threadsafe(started.set)
                release.wait(3)
            calls.append("leave")
            return {"ok": True}

        def submit():
            return asyncio.create_task(self.app.call_tool("psasp_doctor", {}))

        with patch("pfkit.service.Service.call", side_effect=operation):
            running = submit()
            try:
                await asyncio.wait_for(started.wait(), 5)
                running.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await running
                queued = submit()
                await asyncio.sleep(0)
                queued.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await queued
                last = submit()
                await asyncio.sleep(0)
                self.assertEqual(calls, ["enter"])
            finally:
                release.set()
            await asyncio.wait_for(last, 5)
        self.assertEqual(calls, ["enter", "leave", "enter", "leave"])
