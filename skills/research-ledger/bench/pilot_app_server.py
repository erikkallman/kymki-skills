"""Stream Codex app-server usage updates to the pilot controller."""

import json
import re
import subprocess


TOOL_TYPES = {
    "commandExecution": "command_execution",
    "fileChange": "file_change",
    "mcpToolCall": "mcp_tool_call",
    "webSearch": "web_search",
}


def emit(kind, **fields):
    print(json.dumps({"type": kind, **fields}), flush=True)


def usage_breakdown(params):
    total = params["tokenUsage"]["total"]
    return {
        "input_tokens": total["inputTokens"],
        "output_tokens": total["outputTokens"],
        "cached_input_tokens": total["cachedInputTokens"],
    }


class Client:
    def __init__(self, process):
        self.process = process
        self.next_id = 0
        self.usage = None
        self.turn_status = None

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
        if method and "id" in event:
            raise RuntimeError(f"unexpected Codex client request: {method}")
        if method == "thread/tokenUsage/updated":
            self.usage = usage_breakdown(params)
            emit("usage.updated", usage=self.usage)
        elif method in ("item/started", "item/completed"):
            item = params["item"]
            kind = TOOL_TYPES.get(item["type"])
            if kind:
                emit(method.replace("/", "."), item={
                    "id": item["id"], "type": kind, "command": item.get("command"),
                    "duration_ms": item.get("durationMs"), "exit_code": item.get("exitCode"),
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


def run(codex, cwd, config, model, prompt, check_only=False):
    config = [*config, *disabled_servers(codex), "-c", "features.plugins=false",
              "-c", "features.hooks=false", "-c", "features.memories=false",
              "-c", "agents.enabled=false", "-c", "allow_login_shell=false",
              "-c", "project_doc_max_bytes=0"]
    with subprocess.Popen(
        [codex, "app-server", *config, "--listen", "stdio://"],
        cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        try:
            client = Client(process)
            identity = client.request("initialize", {
                "clientInfo": {"name": "research_ledger_pilot", "version": "0.1.0"},
            })
            client.send({"method": "initialized"})
            opts = {"cwd": str(cwd), "ephemeral": True, "approvalPolicy": "never"}
            if model:
                opts["model"] = model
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
            client.request("turn/start", {
                "threadId": thread_id, "input": [{"type": "text", "text": prompt}],
            })
            while client.turn_status is None:
                client.handle(client.receive())
            return 0 if client.turn_status == "completed" else 1
        finally:
            if process.poll() is None:
                process.kill()
