"""Repeat the original eight requests in isolation without modifying earlier evidence."""
import asyncio

import local_model as suite

if __name__ == "__main__":
    suite.OUT = suite.DIST / "m13" / "model"
    asyncio.run(suite.main())
