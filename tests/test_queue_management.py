"""Tests for bounded live-candidate queue behavior."""
import asyncio
import unittest

from queue_management import enqueue_latest


class EnqueueLatestTests(unittest.IsolatedAsyncioTestCase):
    async def test_keeps_newest_candidates_when_full(self):
        queue = asyncio.Queue(maxsize=2)
        self.assertFalse(enqueue_latest(queue, "old-1"))
        self.assertFalse(enqueue_latest(queue, "old-2"))
        self.assertTrue(enqueue_latest(queue, "new"))

        self.assertEqual(queue.qsize(), 2)
        self.assertEqual(await queue.get(), "old-2")
        queue.task_done()
        self.assertEqual(await queue.get(), "new")
        queue.task_done()
        await asyncio.wait_for(queue.join(), timeout=0.1)

    async def test_does_not_drop_when_space_is_available(self):
        queue = asyncio.Queue(maxsize=2)
        self.assertFalse(enqueue_latest(queue, "first"))
        self.assertFalse(enqueue_latest(queue, "second"))
        self.assertEqual(await queue.get(), "first")
        queue.task_done()
        self.assertEqual(await queue.get(), "second")
        queue.task_done()
        await asyncio.wait_for(queue.join(), timeout=0.1)

    async def test_full_queue_drop_preserves_task_accounting(self):
        queue = asyncio.Queue(maxsize=1)
        enqueue_latest(queue, 1)
        self.assertTrue(enqueue_latest(queue, 2))
        self.assertEqual(await queue.get(), 2)
        queue.task_done()
        await asyncio.wait_for(queue.join(), timeout=0.1)


if __name__ == "__main__":
    unittest.main()
