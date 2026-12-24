"""Stream Codex app-server usage updates to the pilot controller."""

import json
import re
import subprocess
import time


TOOL_TYPES = {
    "commandExecution": "command_execution",
    "dynamicToolCall": "dynamic_tool_call",
    "fileChange": "file_change",
    "mcpToolCall": "mcp_tool_call",
    "webSearch": "web_search",
}
FIXTURE_NAMESPACE = "ledger_fixture"
RECHECK = "recheck"
RECHECK_TOOL = {
    "type": "namespace",
    "name": FIXTURE_NAMESPACE,
    "description": "Benchmark fixture probes.",
    "tools": [{
        "type": "function",
        "name": RECHECK,
        "description": "Recheck the fixture source after saving your inspect findings.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    }],
}


def emit(kind, **fields):
    print(json.dumps({"type": kind, "at_ms": time.time_ns() // 1_000_000, **fields}), flush=True)


def usage_breakdown(total):
    return {
        "input_tokens": total["inputTokens"],
        "output_tokens": total["outputTokens"],
        "cached_input_tokens": total["cachedInputTokens"],
    }


def trace_fields(params):
    """Keep what a trace needs. Command output stays in the private log."""
    item = params["item"]
    fields = {"codex_at_ms": params.get("completedAtMs", params.get("startedAtMs"))}
    if item["type"] == "commandExecution":
        fields["output"] = item.get("aggregatedOutput") or ""
    elif item["type"] == "fileChange":
        fields["paths"] = [change["path"] for change in item["changes"]]
    return fields


class BarrierMeter:
    """Keep the recheck call pending until its upstream response has usage."""

    def __init__(self, path, thread_id):
        self.path = path
        self.thread_id = thread_id
        self.turn_id = None
        self.pending_call = None
        self.started_call = None
        self.barrier_response = None
        self.responses = {}
        self.faulted = False

    def observe(self, method, params):
        if method in ("error", "model/rerouted", "thread/compacted"):
            self.faulted = True
        is_request = method == "item/tool/call"
        is_response = method == "rawResponse/completed"
        is_call = method == "rawResponseItem/completed" and (
            params["item"].get("type"), params["item"].get("namespace"), params["item"].get("name")
        ) == ("function_call", FIXTURE_NAMESPACE, RECHECK)
        if not (is_request or is_response or is_call):
            return False
        if self.turn_id is None:
            self.turn_id = params.get("turnId")
        if not self.turn_id or (params.get("threadId"), params.get("turnId")) != (
            self.thread_id, self.turn_id,
        ):
            raise RuntimeError("unexpected thread or turn in metered interruption")
        if is_call:
            if self.pending_call is not None or self.barrier_response is not None:
                raise RuntimeError("repeated recheck in metered interruption")
            self.pending_call = params["item"]["call_id"]
        elif is_request:
            if (params.get("namespace"), params.get("tool"), params.get("arguments")) != (
                FIXTURE_NAMESPACE, RECHECK, {},
            ) or self.started_call is not None:
                raise RuntimeError("unexpected tool request in metered interruption")
            self.started_call = params["callId"]
        else:
            response = params["responseId"]
            usage = params.get("usage")
            if response in self.responses or not usage or any(
                type(usage.get(key)) is not int or usage[key] < 0
                for key in ("inputTokens", "outputTokens")
            ):
                raise RuntimeError("missing or duplicate provider usage in metered interruption")
            self.responses[response] = {
                "input_tokens": usage["inputTokens"], "output_tokens": usage["outputTokens"],
            }
            if self.pending_call is not None:
                self.barrier_response = (self.pending_call, response)
                self.pending_call = None
        if self.started_call is not None and self.barrier_response is not None:
            call, response = self.barrier_response
            if self.faulted or call != self.started_call or response != next(reversed(self.responses)):
                raise RuntimeError("cannot match complete usage to the recheck call")
            record = {"call_id": call, "response_id": response, "responses": self.responses}
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(record) + "\n", encoding="utf-8")
            temp.replace(self.path)
        # Leave this server request unanswered. The controller kills the session.
        return is_request


class Client:
    def __init__(self, process, trace=False):
        self.process = process
        self.trace = trace
        self.next_id = 0
        self.usage = None
        self.turn_status = None
        self.meter = None

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def receive(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Codex app-server ended before replying")
        return json.loads(line)

    def request(self, method, params):
        self.next_id += 1
        request_id = self.next_id
        self.send({"method": method, "id": request_id, "params": params})
        while True:
            event = self.receive()
            if event.get("id") == request_id and "method" not in event:
                if "error" in event:
                    raise RuntimeError(f"Codex rejected {method}: {event['error']['message']}")
                return event["result"]
            self.handle(event)

    def handle(self, event):
        method = event.get("method")
        params = event.get("params") or {}
        if self.meter and self.meter.observe(method, params):
            return
        if method and "id" in event:
            raise RuntimeError(f"unexpected Codex client request: {method}")
        if method == "thread/tokenUsage/updated":
            self.usage = usage_breakdown(params["tokenUsage"]["total"])
            emit("usage.updated", usage=self.usage)
        elif method in ("item/started", "item/completed"):
            item = params["item"]
            kind = TOOL_TYPES.get(item["type"])
            if kind:
                emit(method.replace("/", "."), item={
                    "id": item["id"], "type": kind, "command": item.get("command"),
                    "duration_ms": item.get("durationMs"), "exit_code": item.get("exitCode"),
                    **(trace_fields(params) if self.trace else {}),
                })
        elif method == "rawResponse/completed" and self.trace:
            usage = params.get("usage")
            emit("response.completed", usage=usage and {
                **usage_breakdown(usage), "reasoning_output_tokens": usage["reasoningOutputTokens"],
            })
        elif method == "turn/completed":
            turn = params["turn"]
            self.turn_status = turn["status"]
            if self.turn_status == "completed":
                emit("turn.completed", usage=self.usage)
            else:
                emit("turn.failed", error=turn.get("error"))


def disabled_servers(codex):
    """Disable host MCP servers for this invocation without changing config."""
    completed = subprocess.run(
        [codex, "mcp", "list", "--json"], check=True, stdout=subprocess.PIPE,
        text=True, timeout=15,
    )
    servers = json.loads(completed.stdout)
    if not isinstance(servers, list):
        raise RuntimeError("unexpected Codex MCP server list")
    overrides = []
    for server in servers:
        if not server["enabled"]:
            continue
        name = server["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise RuntimeError("configured MCP server has an unsupported name")
        overrides.extend(("-c", f"mcp_servers.{name}.enabled=false"))
        transport = server["transport"]["type"]
        if transport == "stdio":
            overrides.extend(("-c", f'mcp_servers.{name}.command="/usr/bin/false"'))
        elif transport == "streamable_http":
            overrides.extend(("-c", f'mcp_servers.{name}.url="http://127.0.0.1:1"'))
        else:
            raise RuntimeError("configured MCP server has an unsupported transport")
    return overrides


def run(codex, cwd, config, model, prompt, check_only=False, meter_path=None, trace=False):
    config = [*config, *disabled_servers(codex), "-c", "features.plugins=false",
              "-c", "features.hooks=false", "-c", "features.memories=false",
              "-c", "agents.enabled=false", "-c", "allow_login_shell=false",
              "-c", "project_doc_max_bytes=0"]
    if meter_path is not None:
        config.extend(("-c", f'features.code_mode={{direct_only_tool_namespaces=["{FIXTURE_NAMESPACE}"]}}'))
    with subprocess.Popen(
        [codex, "app-server", *config, "--listen", "stdio://"],
        cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        try:
            client = Client(process, trace)
            identity = client.request("initialize", {
                "clientInfo": {"name": "research_ledger_pilot", "version": "0.1.0"},
                "capabilities": {"experimentalApi": trace or meter_path is not None},
            })
            client.send({"method": "initialized"})
            opts = {"cwd": str(cwd), "ephemeral": True, "approvalPolicy": "never"}
            if model:
                opts["model"] = model
            if trace or meter_path is not None:
                opts["experimentalRawEvents"] = True
            if meter_path is not None:
                opts["dynamicTools"] = [RECHECK_TOOL]
            thread = client.request("thread/start", opts)
            if thread["approvalPolicy"] != "never" or thread.get("instructionSources"):
                raise RuntimeError("pilot app-server inherited approval prompts or instruction sources")
            thread_id = thread["thread"]["id"]
            servers = client.request("mcpServerStatus/list", {
                "threadId": thread_id, "detail": "toolsAndAuthOnly",
            })
            if servers.get("nextCursor") or any(
                item.get("runtimeStatus") != "disabled" or item["tools"]
                for item in servers["data"]
            ):
                summary = [(item["name"], item.get("runtimeStatus"), len(item["tools"]))
                           for item in servers["data"]]
                raise RuntimeError(f"pilot app-server exposes MCP servers: {summary}")
            emit("thread.started", thread_id=thread_id, model=thread["model"],
                 model_provider=thread["modelProvider"],
                 reasoning_effort=thread.get("reasoningEffort"), user_agent=identity.get("userAgent"))
            if check_only:
                return 0
            if meter_path is not None:
                client.meter = BarrierMeter(meter_path, thread_id)
            client.request("turn/start", {
                "threadId": thread_id, "input": [{"type": "text", "text": prompt}],
            })
            while client.turn_status is None:
                client.handle(client.receive())
            return 0 if client.turn_status == "completed" else 1
        finally:
            if process.poll() is None:
                process.kill()
