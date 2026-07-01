"""
AUX Model Context Protocol (MCP) Server.
Exposes usability testing tools to AI agents.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any, Dict, List, Optional

from simulation_backend.core.models import (
    SimulationMode,
    SimulationParameters,
    StartSimulationRequest,
)
from simulation_backend.core.orchestrator import get_orchestrator
from simulation_backend.core.persona_manager import get_persona_manager
from simulation_backend.core.job_store import get_job_store

# Set up logging
logging.basicConfig(level=logging.INFO, stream=sys.stderr)
log = logging.getLogger("aux_mcp_server")

class AUXMCPServer:
    """
    Standard JSON-RPC implementation of the Model Context Protocol.
    Supports 'tools/list' and 'tools/call'.
    """

    def __init__(self):
        self.pm = get_persona_manager()
        self.orch = get_orchestrator()
        self.js = get_job_store()

    async def run(self):
        """Read from stdin, write to stdout (standard MCP transport)."""
        log.info("AUX MCP Server starting...")
        while True:
            line = await asyncio.get_event_loop().run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            try:
                request = json.loads(line)
                response = await self.handle_request(request)
                if response:
                    sys.stdout.write(json.dumps(response) + "\n")
                    sys.stdout.flush()
            except Exception as e:
                log.error(f"Error handling request: {e}")

    async def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = request.get("method")
        req_id = request.get("id")

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "aux-mcp-server", "version": "1.0.0"}
                }
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": "generate_personas",
                            "description": "Generate a new focus group of personas for testing.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "business_description": {"type": "string"},
                                    "customer_profile": {"type": "string"},
                                    "num_personas": {"type": "integer", "default": 5}
                                },
                                "required": ["business_description", "customer_profile"]
                            }
                        },
                        {
                            "name": "start_usability_test",
                            "description": "Start a usability testing simulation.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "focus_group_id": {"type": "string"},
                                    "target_url": {"type": "string"},
                                    "task_description": {"type": "string"},
                                    "mode": {"type": "integer", "default": 2}
                                },
                                "required": ["focus_group_id", "target_url", "task_description"]
                            }
                        },
                        {
                            "name": "get_test_status",
                            "description": "Poll the status and results of a usability test.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "job_id": {"type": "string"}
                                },
                                "required": ["job_id"]
                            }
                        }
                    ]
                }
            }

        if method == "tools/call":
            params = request.get("params", {})
            name = params.get("name")
            arguments = params.get("arguments", {})

            result = await self.call_tool(name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": result
            }

        return None

    async def call_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        try:
            if name == "generate_personas":
                group = await self.pm.generate_personas(
                    business_description=args["business_description"],
                    customer_profile=args["customer_profile"],
                    num_personas=args.get("num_personas", 5)
                )
                return {
                    "content": [{"type": "text", "text": f"Focus group created with ID: {group.id}"}],
                    "isError": False
                }

            elif name == "start_usability_test":
                params = SimulationParameters(
                    mode=SimulationMode(args.get("mode", 2)),
                    target_url=args["target_url"]
                )
                request = StartSimulationRequest(
                    focus_group_id=args["focus_group_id"],
                    content_type="url",
                    content_payload=args["task_description"],
                    parameters=params
                )
                job_id = self.orch.enqueue(request)
                return {
                    "content": [{"type": "text", "text": f"Simulation started. Job ID: {job_id}"}],
                    "isError": False
                }

            elif name == "get_test_status":
                job = self.js.get(args["job_id"])
                if not job:
                    return {"content": [{"type": "text", "text": "Job not found"}], "isError": True}

                status_info = {
                    "status": job.status,
                    "progress": job.progress_percentage,
                    "message": job.message,
                    "results": job.results
                }
                return {
                    "content": [{"type": "text", "text": json.dumps(status_info, indent=2)}],
                    "isError": False
                }

            else:
                return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
        except Exception as e:
            log.exception(f"Tool execution failed: {e}")
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}

if __name__ == "__main__":
    server = AUXMCPServer()
    asyncio.run(server.run())
