"""Exercise LiteLLM through its in-process ASGI app with mock model output."""

import asyncio
import json
import os
import sys
from pathlib import Path

os.environ.update(
    JSON_LOGS="True",
    LITELLM_LOCAL_MODEL_COST_MAP="True",
    LITELLM_LOG="INFO",
    LITELLM_TELEMETRY="False",
)
import httpx
from litellm.proxy import proxy_server as p


async def run(n):
    await p.initialize(config=str(Path(__file__).with_name("models.yaml")))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=p.app), base_url="http://test"
    ) as c:
        for mode in ["normal", "rejected", "stream"]:
            print("BEGIN", mode, flush=True)
            for i in range(n):
                res = await c.post(
                    "/v1/chat/completions",
                    json=dict(
                        model="missing" if mode == "rejected" else "demo",
                        messages=[dict(role="user", content="Hello")],
                        stream=mode == "stream",
                    ),
                )
                if mode == "normal":
                    assert (
                        res.status_code == 200
                        and res.json()["choices"][0]["message"]["content"] == "hello"
                    ), res.text[:350]
                elif mode == "rejected":
                    assert res.status_code == 400 and "missing" in res.text, res.text[
                        :350
                    ]
                else:
                    events = [
                        line[6:]
                        for line in res.text.splitlines()
                        if line.startswith("data: ")
                    ]
                    assert res.status_code == 200 and events[-1] == "[DONE]"
                    assert (
                        "".join(
                            json.loads(e)["choices"][0]["delta"].get("content") or ""
                            for e in events[:-1]
                        )
                        == "hello"
                    )
            await asyncio.sleep(0.3)
            print("END", mode, flush=True)


asyncio.run(run(int(sys.argv[1])))
