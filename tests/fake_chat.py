"""Stands in for an open Antigravity session: one JSON message per line in, events out."""
import json, os, sys, time
CLAUDE = "claude" in sys.argv


def say(**d):
    """The same story in either engine's words."""
    if not CLAUDE:
        return print(json.dumps(d), flush=True)
    u, r = d.get("step_update") or {}, d.get("result")
    if "text_delta" in u:
        print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": u["text_delta"]}}}), flush=True)
    elif "tool_info" in u:
        print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": os.getcwd() + "/add.py"}}]}}), flush=True)
    elif r:
        bad = "limit" in asked
        print(json.dumps({"type": "result", "is_error": bad, "result": "Usage limit reached" if bad else "", "usage": {"input_tokens": 3, "output_tokens": 4}}), flush=True)



say(event="init")
for n, line in enumerate(sys.stdin):
    d = json.loads(line)
    assert d.get("type" if CLAUDE else "event") == "user"
    text = d["message"]["content"]
    asked = text.rsplit("\n", 1)[-1]
    with open(os.environ["FAKE_SEEN"], "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "text": text}) + "\n")
    if "die" in asked and n:
        sys.exit(1)
    say(event="step_update", step_update={"step_type": "agent_response", "text_delta": "Let me look."})
    say(event="step_update", step_update={"step_type": "tool", "state": "ACTIVE", "tool_info": {"name": "read_file", "parameters": {"Path": os.getcwd() + "/add.py", "StartLine": 1, "EndLine": 9}}})
    for part in ("It adds ", "numbers."):
        say(event="step_update", step_update={"step_type": "agent_response", "text_delta": part})
    if "slow" in asked:
        time.sleep(30)
    if "decide" in asked:
        say(event="step_update", step_update={"step_type": "agent_response", "text_delta": "\n\nBUTTON: accept\nNOTE: Only for phones.", "usage": {"total_tokens": 7}})
    say(event="result", result={"status": "SUCCESS", "response": ""})
