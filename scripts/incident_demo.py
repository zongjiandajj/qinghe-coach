"""Inject fake transport results only during single-threaded showcase seeding."""

import json
import time
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from app.services.observability import observe
from app.adapters import bailian
from app.db.core import uid, HOME


def seed():
    if not HOME.name.startswith("test-") or bailian.config():
        raise RuntimeError("Use the offline demo")
    scope = "DEMO/QH/01"

    def reply(content, n, m):
        return httpx.Response(
            200,
            json=dict(
                choices=[
                    dict(message=dict(content=json.dumps(content, ensure_ascii=False)))
                ],
                usage=dict(prompt_tokens=n, completion_tokens=m),
            ),
        )

    def run():
        return bailian.Run(bailian.Config(key="offline-example"))

    def speak(r, tone="normal"):
        return r.buyer(
            dict(opening="包裹怎么还没送到？", summary={}),
            "帮我查一下进度。",
            tone=tone,
        )

    state = SimpleNamespace(
        history=[], assisted=True, card={"family": "delayed_delivery"}
    )
    text = "可以提供一下订单号吗？"
    success = reply(dict(actions=[dict(kind="ask_order", quote=text)]), 240, 28)
    trace = uid()
    responses = iter(
        [
            reply(dict(reply="还没收到，能查下进度吗？"), 320, 19),
            reply(dict(ok=True), 205, 5),
            success,
            httpx.ReadTimeout("synthetic"),
            httpx.Response(429),
            reply(dict(unexpected=True), 205, 11),
            success,
        ]
    )
    delays = iter((0.055, 0.028, 0.044, 0.21, 0.025, 0.038, 0.039))

    def transport(*args, **kwargs):
        time.sleep(next(delays))
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    with patch.object(bailian.httpx, "post", side_effect=transport):
        with observe(scope, trace, "OPEN", 0, simulated=True):
            speak(run(), "opening")
        with observe(scope, trace, "TURN", 1, simulated=True):
            r = run()
            r.extract(state, text)
            speak(r)
        with observe(scope, uid(), "TURN", 1, simulated=True):
            run().extract(state, text)
        with observe(scope, uid(), "TURN", 1, simulated=True):
            run().extract(state, text)
