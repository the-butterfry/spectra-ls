# Description: Verify HA builder job identity, failure propagation, version source and OTA proof gates.
# Version: 2026.12.11.2
# Last updated: 2026-12-11

from collections import deque
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "ha_builder", Path(__file__).resolve().parents[2] / "bin/esphome_spectra_build_ha.py"
)
ha_builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ha_builder)


class Socket:
    def __init__(self, frames):
        self.frames = deque(frames)
        self.commands = []

    def recv(self, timeout):
        return json.dumps(self.frames.popleft())

    def send(self, message):
        self.commands.append(json.loads(message))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def job_frames(phase, *, status="completed", exit_code=0, output=""):
    frames = [
        {"message_id": phase, "result": {"job_id": phase + "_job",
                                       "source": "remote_pending" if phase == "compile" else "local"}},
        {"message_id": phase + "_follow", "event": "output", "data": output},
        {"message_id": phase + "_follow", "event": "result",
         "data": {"status": status, "exit_code": exit_code}},
    ]
    if phase == "compile" and status == "completed" and exit_code == 0:
        frames.append({"message_id": "compile_receipt", "result": {
            "job_id": "compile_job", "source": "remote", "source_pin_sha256": "test-pin",
            "source_esphome_version": "receiver-version", "status": "completed", "exit_code": 0,
        }})
    return frames


class HABuilderTests(unittest.TestCase):
    def run_client(self, frames, settings=None):
        if settings is None:
            settings = {"remote_builds_enabled": True, "include_local_in_pool": False,
                        "pairings": [{"status": "approved", "enabled": True, "connected": True,
                                      "pin_sha256": "test-pin", "esphome_version": "receiver-version"}]}
        socket = Socket([{"server_version": "1.28.2", "esphome_version": "server-version",
                          "requires_auth": False},
                         {"message_id": "pairing", "result": settings}] + frames)
        output = StringIO()
        with patch.object(ha_builder, "connect", return_value=socket), patch(
            "sys.argv", ["helper", "--sender-url", "http://sender.test:6054",
                         "--device", "spectra.test"]
        ), redirect_stdout(output), redirect_stderr(output):
            result = ha_builder.main()
        return result, socket.commands, output.getvalue()

    def test_server_version_and_exact_completed_job_gate_upload(self):
        result, commands, output = self.run_client(
            job_frames("compile") + job_frames("upload", output="INFO OTA successful")
        )
        self.assertEqual(result, 0)
        self.assertIn("ESPHome: server-version", output)
        compile_command = next(c for c in commands if c["command"] == "firmware/compile")
        upload_command = next(c for c in commands if c["command"] == "firmware/upload")
        self.assertEqual(compile_command["args"]["force_local"], False)
        self.assertEqual(upload_command["args"]["port"], "spectra.test")
        self.assertIn("Verified remote source", output)

    def test_failed_compile_never_enqueues_upload(self):
        for status, code in [("failed", 1), ("completed", 1), ("cancelled", None)]:
            with self.subTest(status=status):
                result, commands, _ = self.run_client(job_frames("compile", status=status, exit_code=code))
                self.assertEqual(result, 1)
                self.assertNotIn("firmware/upload", [c["command"] for c in commands])

    def test_api_error_and_missing_ota_proof_are_not_success(self):
        result, _, output = self.run_client([{"message_id": "compile", "error_code": "busy",
                                             "details": "another job owns this config"}])
        self.assertEqual(result, 1)
        self.assertIn("another job owns this config", output)
        result, _, output = self.run_client(job_frames("compile") + job_frames("upload"))
        self.assertEqual(result, 1)
        self.assertIn("without explicit OTA successful", output)

    def test_unrelated_stream_completion_cannot_pass_compile(self):
        result, commands, _ = self.run_client(
            [job_frames("compile")[0],
             {"message_id": "other_follow", "event": "result",
              "data": {"status": "completed", "exit_code": 0}},
             *job_frames("compile", status="failed", exit_code=1)[1:]]
        )
        self.assertEqual(result, 1)
        self.assertNotIn("firmware/upload", [c["command"] for c in commands])

    def test_url_preserves_ingress_path_and_rejects_embedded_secrets(self):
        self.assertEqual(ha_builder.websocket_url("https://ha.test/ingress/builder/"),
                         "wss://ha.test/ingress/builder/ws")
        with self.assertRaises(ValueError):
            ha_builder.websocket_url("http://user:password@builder.test")

    def test_pending_pairing_or_local_pool_never_enqueues_a_compile(self):
        for settings in [
            {"remote_builds_enabled": True, "include_local_in_pool": False,
             "pairings": [{"status": "pending", "enabled": True, "connected": False}]},
            {"remote_builds_enabled": True, "include_local_in_pool": True, "pairings": []},
        ]:
            result, commands, _ = self.run_client([], settings=settings)
            self.assertEqual(result, 1)
            self.assertNotIn("firmware/compile", [c["command"] for c in commands])

    def test_wrong_receiver_receipt_never_uploads(self):
        frames = job_frames("compile")
        frames[-1]["result"]["source_pin_sha256"] = "wrong-pin"
        result, commands, output = self.run_client(frames)
        self.assertEqual(result, 1)
        self.assertNotIn("firmware/upload", [c["command"] for c in commands])
        self.assertIn("approved receiver", output)

    def test_unexpected_local_job_is_cancelled_not_used(self):
        result, commands, _ = self.run_client([
            {"message_id": "compile", "result": {"job_id": "unexpected_local", "source": "local"}},
            {"message_id": "cancel_local", "result": None},
        ])
        self.assertEqual(result, 1)
        self.assertIn("firmware/cancel", [c["command"] for c in commands])
        self.assertNotIn("firmware/upload", [c["command"] for c in commands])


if __name__ == "__main__":
    unittest.main()
