#!/usr/bin/env python3
# Description: Compile through an approved paired HA receiver and upload verified artifacts from its sender.
# Version: 2026.12.11.2
# Last updated: 2026-12-11

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePath
import sys
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect


def websocket_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Builder URL must be an absolute http:// or https:// URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use a builder URL without credentials, query or fragment")
    return urlunsplit((
        "wss" if parsed.scheme == "https" else "ws",
        parsed.netloc, parsed.path.rstrip("/") + "/ws", "", "",
    ))


class Builder:
    def __init__(self, socket: Any, timeout: float):
        self.socket = socket
        self.timeout = timeout
        self.receiver_pin = ""

    def receive(self, deadline: float) -> dict[str, Any]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("HA builder job timed out; inspect its dashboard before retrying")
        message = json.loads(self.socket.recv(timeout=remaining))
        if not isinstance(message, dict):
            raise ValueError("HA builder returned an invalid message")
        if message.get("error_code"):
            raise RuntimeError(f"HA builder {message['error_code']}: {message.get('details', '')}")
        return message

    def request(self, command: str, args: dict[str, Any], message_id: str) -> dict[str, Any]:
        self.socket.send(json.dumps({
            "message_id": message_id, "command": command, "args": args,
        }))
        deadline = time.monotonic() + self.timeout
        while True:
            message = self.receive(deadline)
            if message.get("message_id") == message_id and "result" in message:
                result = message["result"]
                if not isinstance(result, dict):
                    raise ValueError(f"HA builder returned an invalid {command} result")
                return result

    def run_job(self, command: str, args: dict[str, Any], phase: str) -> None:
        job = self.request(command, args, phase)
        job_id = job.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("HA builder did not return a job ID")
        if phase == "compile" and job.get("source") not in {"remote", "remote_pending"}:
            self.socket.send(json.dumps({
                "message_id": "cancel_local", "command": "firmware/cancel",
                "args": {"job_id": job_id},
            }))
            deadline = time.monotonic() + self.timeout
            while self.receive(deadline).get("message_id") != "cancel_local":
                pass
            raise RuntimeError("Sender selected local compilation; job cancelled, no fallback allowed")
        print(f"HA {phase} job: {job_id}", flush=True)
        stream_id = phase + "_follow"
        self.socket.send(json.dumps({
            "message_id": stream_id, "command": "firmware/follow_job",
            "args": {"job_id": job_id},
        }))
        deadline = time.monotonic() + self.timeout
        ota_proven = False
        while True:
            message = self.receive(deadline)
            if message.get("message_id") != stream_id:
                continue
            if message.get("event") == "output":
                line = str(message.get("data", ""))
                ota_proven = ota_proven or "OTA successful" in line
                print(line, flush=True)
            elif message.get("event") == "result":
                result = message.get("data")
                if not isinstance(result, dict):
                    raise ValueError("HA builder returned an invalid terminal job result")
                if result.get("status") != "completed" or result.get("exit_code") != 0:
                    raise RuntimeError(f"HA {phase} failed: {result}")
                if phase == "upload" and not ota_proven:
                    raise RuntimeError("HA upload finished without explicit OTA successful proof")
                if phase == "compile":
                    receipt = self.request("firmware/get_job", {"job_id": job_id}, "compile_receipt")
                    if (receipt.get("source") != "remote"
                            or receipt.get("source_pin_sha256") != self.receiver_pin
                            or receipt.get("status") != "completed"
                            or receipt.get("exit_code") != 0):
                        raise RuntimeError("Completed compile did not come from the approved receiver")
                    print(f"Verified remote source: {receipt.get('source_label')}; "
                          f"ESPHome: {receipt.get('source_esphome_version')}", flush=True)
                print(f"HA {phase}: completed, exit_code=0", flush=True)
                return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sender-url", required=True)
    parser.add_argument("--sender-auth-file", type=Path)
    parser.add_argument("--configuration", default="spectra_ls_system.yaml")
    parser.add_argument("--device", help="Explicit OTA target; omit for compile-only")
    parser.add_argument("--timeout", type=float, default=1800)
    args = parser.parse_args()
    if PurePath(args.configuration).name != args.configuration or not args.configuration.endswith(".yaml"):
        parser.error("configuration must be a device YAML filename, not a path")
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    headers = {}
    if token := os.environ.get("ESPHOME_BUILDER_TOKEN"):
        headers["Authorization"] = "Bearer " + token
    try:
        url = websocket_url(args.sender_url)
        with connect(url, additional_headers=headers, open_timeout=15, max_size=4*1024*1024) as socket:
            builder = Builder(socket, args.timeout)
            info = builder.receive(time.monotonic() + 15)
            if info.get("requires_auth"):
                if args.sender_auth_file is None:
                    raise RuntimeError("Sender requires authentication; provide a private sender-auth file or token")
                auth = json.loads(args.sender_auth_file.read_text())
                if not isinstance(auth, dict):
                    raise ValueError("Sender-auth file must contain an object")
                builder.request("auth/login", auth, "login")
            if not info.get("esphome_version"):
                raise ValueError("HA builder did not identify its ESPHome version")
            print(f"Sender dashboard version: {info.get('server_version')}; ESPHome: {info['esphome_version']}", flush=True)
            settings = builder.request("remote_build/get_offloader_settings", {}, "pairing")
            if (settings.get("remote_builds_enabled") is not True
                    or settings.get("include_local_in_pool") is not False):
                raise RuntimeError("Enable remote routing and disable the sender's local build pool")
            pairings = settings.get("pairings")
            if not isinstance(pairings, list):
                raise ValueError("Sender returned invalid pairing settings")
            active = [p for p in pairings if isinstance(p, dict)
                      and p.get("status") == "approved" and p.get("enabled") is True
                      and p.get("connected") is True]
            if len(active) != 1 or not isinstance(active[0].get("pin_sha256"), str):
                raise RuntimeError("Exactly one enabled, approved, connected receiver is required; no local fallback")
            builder.receiver_pin = active[0]["pin_sha256"]
            print(f"Approved receiver: {active[0].get('label')}; "
                  f"ESPHome: {active[0].get('esphome_version')}", flush=True)
            builder.run_job("firmware/compile", {
                "configuration": args.configuration, "force_local": False,
            }, "compile")
            if args.device:
                builder.run_job("firmware/upload", {
                    "configuration": args.configuration, "port": args.device,
                }, "upload")
    except (OSError, ValueError, RuntimeError, TimeoutError, WebSocketException) as error:
        print(f"HA builder failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
