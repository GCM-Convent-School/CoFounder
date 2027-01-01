"""Stands in for an open Antigravity session: one JSON message per line in, events out."""
import json, os, sys, time
say = lambda **d: print(json.dumps(d), flush=True)
say(event="init")
for n, line in enumerate(sys.stdin):
    text = json.loads(line)["message"]["content"]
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
