"""Check the installed Responses handler in a network-isolated frontend container."""

import asyncio
import json
import time
from http.client import HTTPConnection


def metrics(total, chunk):
    return {"input_tokens": 10, "output_tokens": total, "chunk_tokens": chunk}


def annotation(total, chunk, event="llm_metrics"):
    return {
        "_dynamo_annotated": True,
        "event": event,
        "comment": [json.dumps(metrics(total, chunk))],
    }


async def generate(request, context):
    # Hidden generation arrives as annotations. Visible chunks carry typed metrics.
    yield annotation(1, 1)
    yield annotation(2, 1)
    await asyncio.sleep(1.1)
    # A replay and an accounting annotation must not displace real progress.
    yield annotation(2, 1)
    yield annotation(4, 2, "payload_usage")
    yield annotation(5, 3)
    await asyncio.sleep(1.1)
    yield {
        "_dynamo_annotated": True,
        "data": {
            "id": f"chatcmpl-{context.id()}",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "synthetic",
            "choices": [{"index": 0, "delta": {"content": "ready"}, "finish_reason": "stop"}],
            "llm_metrics": metrics(7, 2),
        },
    }


def check_stream(value):
    headers = {"Content-Type": "application/json"}
    if value is not None:
        headers["x-daedalus-progress"] = value
    body = json.dumps({"model": "synthetic", "input": "test", "stream": True})
    client = HTTPConnection("127.0.0.1", 18080, timeout=10)
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                client.connect()
                break
            except ConnectionRefusedError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        client.request("POST", "/v1/responses", body, headers)
        response = client.getresponse()
        assert response.status == 200, (response.status, response.read())
        events = []
        for line in response:
            assert b"llm_metrics" not in line
            if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
                events.append(json.loads(line[5:]))
    finally:
        client.close()

    assert [e["type"] for e in events[:2]] == ["response.created", "response.in_progress"]
    assert events[-1]["type"] == "response.completed"
    assert [e["delta"] for e in events if e["type"] == "response.output_text.delta"] == ["ready"]
    progress = [e for e in events if e["type"] == "daedalus.generation"]
    if value == "1":
        assert progress == [
            {"type": "daedalus.generation", "output_tokens": 1},
            {"type": "daedalus.generation", "output_tokens": 5},
            {"type": "daedalus.generation", "output_tokens": 7},
        ], progress
        assert events[2:5] == progress
    else:
        assert not progress


async def main():
    from dynamo._core import DistributedRuntime, HttpAsyncEngine, HttpService

    loop = asyncio.get_running_loop()
    runtime = DistributedRuntime(loop, "file", "tcp", event_plane="zmq")
    service = HttpService(port=18080)
    service.add_chat_completions_model("synthetic", "abc123", HttpAsyncEngine(generate, loop))
    service.enable_endpoint("chat", True)
    service.enable_endpoint("responses", True)
    server = service.run(runtime)
    try:
        # Concurrent streams must maintain separate counters.
        await asyncio.gather(*(asyncio.to_thread(check_stream, h) for h in (None, "0", "1", "1")))
    finally:
        service.shutdown()
        await server
        runtime.shutdown()
    print("PASS   per-request progress and standard Responses streams")


if __name__ == "__main__":
    asyncio.run(main())
