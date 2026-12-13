# Description: Execute AppleTV watchdog YAML predicates and actions against controlled state clocks.
# Version: 2026.12.13.1
# Last updated: 2026-12-13

from datetime import UTC, datetime, timedelta
from pathlib import Path
import re
from types import SimpleNamespace
import unittest

from jinja2.nativetypes import NativeEnvironment
import yaml

_NO_DEFAULT = object()


class AppleTVRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.package = yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "packages/spectra_ls_hw_status.yaml").read_text()
        )
        self.clock = datetime(2026, 12, 11, 12, tzinfo=UTC)
        self.players = ["media_player.test_appletv"]
        self.entry = "appletv-entry"
        self.selected = self.players[0]
        self.attributes = {}
        self.entity_attributes = {}
        self.upstream = "idle"
        self.state_values = {
            "input_number.spectra_ls_appletv_recovery_attempts": 0,
            "input_text.spectra_ls_appletv_recovery_entry": self.entry,
            "input_datetime.spectra_ls_appletv_last_reload": "unknown",
        }
        self.calls = []
        self.fail_reload = False
        self.age = 120
        self.upstream_updated = self.clock
        self.health = self.package["template"][1]["action"][0]["variables"]
        self.watchdog = self.package["automation"][1]["action"][1]["choose"][1]
        self.environment = NativeEnvironment()
        test = self

        class States:
            def __getitem__(self, entity):
                return SimpleNamespace(last_updated=test.upstream_updated)

            @property
            def sensor(self):
                return SimpleNamespace(spectra_ls_appletv_health=SimpleNamespace(
                    last_updated=test.clock - timedelta(seconds=test.age)
                ))

            def __call__(self, entity):
                if entity == "sensor.component_now_playing_entity":
                    return test.selected
                if entity in test.players:
                    return test.upstream
                return test.state_values.get(entity, "unknown")

        self.environment.tests["match"] = lambda value, pattern: bool(re.match(pattern, value))
        self.environment.tests["search"] = lambda value, pattern: bool(re.search(pattern, value))
        self.environment.globals.update(
            states=States(),
            state_attr=lambda entity, attr: self.entity_attributes.get(entity, self.attributes).get(attr),
            integration_entities=lambda domain: self.players + ["remote.test_appletv"],
            config_entry_id=lambda entity: self.entry if entity in self.players else None,
            now=lambda: self.clock,
            as_timestamp=self.timestamp,
        )

    @staticmethod
    def timestamp(value, default=_NO_DEFAULT):
        if isinstance(value, datetime):
            return value.timestamp()
        try:
            return datetime.fromisoformat(str(value)).replace(tzinfo=UTC).timestamp()
        except ValueError:
            if default is _NO_DEFAULT:
                raise
            return default

    def render(self, value, context):
        return self.environment.from_string(value).render(context) if isinstance(value, str) else value

    def health_state(self):
        context = {}
        for name, value in self.health.items():
            context[name] = self.render(value, context)
        return context["health"].strip()

    def conditions(self, conditions, context):
        for condition in conditions:
            if condition["condition"] == "template":
                if not self.render(condition["value_template"], context):
                    return False
            else:
                h, m, s = map(int, condition["for"].split(":"))
                actual = ("on" if self.health_state() in {"suspected_stall", "unreachable"} else "off"
                          ) if condition["entity_id"].startswith("binary_sensor.") else self.health_state()
                if actual != condition["state"] or self.age < h*3600+m*60+s:
                    return False
        return True

    def execute(self, actions, context):
        for action in actions:
            if "variables" in action:
                for name, value in action["variables"].items():
                    context[name] = self.render(value, context)
            elif "if" in action:
                if self.conditions(action["if"], context):
                    if not self.execute(action["then"], context):
                        return False
            elif "condition" in action:
                if not self.conditions([action], context):
                    return False
            elif "stop" in action:
                return False
            else:
                service = action["service"]
                data = {k: self.render(v, context) for k, v in action.get("data", {}).items()}
                self.calls.append((service, data))
                target = action.get("target", {}).get("entity_id")
                if service == "input_number.increment":
                    self.state_values[target] += 1
                elif service in {"input_number.set_value", "input_text.set_value"}:
                    self.state_values[target] = data["value"]
                elif service == "input_datetime.set_datetime":
                    self.state_values[target] = datetime.fromtimestamp(data["timestamp"], UTC).isoformat()
                elif service == "homeassistant.reload_config_entry" and self.fail_reload:
                    raise RuntimeError("reload failed")
        return True

    def attempt(self):
        context = {"player": self.players[0], "entry": self.entry}
        if self.conditions(self.watchdog["conditions"], context):
            self.execute(self.watchdog["sequence"], context)

    def test_observed_idle_youtube_signature_is_suspected_not_healthy(self):
        self.attributes = {"app_name": "YouTube"}
        self.assertEqual(self.health_state(), "suspected_stall")
        self.age = 119
        self.attempt()
        self.assertEqual(self.calls, [])
        self.age = 120
        self.attempt()
        self.assertIn(("homeassistant.reload_config_entry", {"entry_id": self.entry}), self.calls)

    def test_normal_idle_and_unselected_idle_app_do_not_reload(self):
        self.attempt()
        self.assertEqual(self.calls, [])
        self.attributes = {"app_name": "YouTube"}
        self.selected = "media_player.test_music_assistant"
        self.attempt()
        self.assertEqual(self.calls, [])

    def test_active_optical_route_recovers_the_single_stalled_appletv(self):
        self.attributes = {"app_name": "YouTube"}
        self.selected = "media_player.test_wiim"
        self.state_values["sensor.component_active_target"] = self.selected
        self.state_values[self.selected] = "playing"
        self.entity_attributes[self.selected] = {"source": "Optical In"}
        self.assertEqual(self.health_state(), "suspected_stall")
        self.attempt()
        self.assertIn(("homeassistant.reload_config_entry", {"entry_id": self.entry}), self.calls)
        self.entity_attributes[self.selected]["source"] = "Spotify"
        self.assertEqual(self.health_state(), "idle")

    def test_playback_clock_expiry_uses_track_end_not_event_age(self):
        self.upstream = "playing"
        self.attributes = {
            "media_title": "Long YouTube video", "media_position": 1, "media_duration": 600,
            "media_position_updated_at": (self.clock - timedelta(seconds=719)).isoformat(),
        }
        self.assertEqual(self.health_state(), "healthy")
        self.attributes["media_position_updated_at"] = (
            self.clock - timedelta(seconds=720)).isoformat()
        self.assertEqual(self.health_state(), "suspected_stall")
        self.attempt()
        self.assertIn(("homeassistant.reload_config_entry", {"entry_id": self.entry}), self.calls)
        self.upstream = "paused"
        self.assertEqual(self.health_state(), "healthy")
        self.upstream = "playing"
        self.attributes["media_duration"] = 0
        self.assertEqual(self.health_state(), "healthy")
        self.attributes["media_duration"] = 600
        self.attributes["media_position_updated_at"] = None
        self.assertEqual(self.health_state(), "healthy")

    def test_selected_stale_paused_origin_uses_independent_active_carrier(self):
        self.upstream = "paused"
        self.attributes = {
            "app_name": "YouTube", "media_title": "Old video",
            "media_position_updated_at": (self.clock - timedelta(hours=14)).isoformat(),
        }
        carrier = "media_player.test_wiim"
        self.state_values["sensor.component_active_target"] = carrier
        self.state_values[carrier] = "playing"
        self.entity_attributes[carrier] = {"source": "Optical In"}
        self.entity_attributes["sensor.component_now_playing_freshness_age"] = {
            "suppression_reason": "paused_stale_hidden",
        }
        self.assertEqual(self.health_state(), "suspected_stall")
        self.age = 119
        self.attempt()
        self.assertEqual(self.calls, [])
        self.age = 120
        self.attempt()
        self.assertIn(("homeassistant.reload_config_entry", {"entry_id": self.entry}), self.calls)

        for state in ("paused", "buffering", "idle", "unavailable"):
            with self.subTest(carrier_state=state):
                self.state_values[carrier] = state
                self.assertEqual(self.health_state(), "idle")
        self.state_values[carrier] = "playing"
        self.entity_attributes[carrier]["source"] = "Spotify"
        self.assertEqual(self.health_state(), "idle")
        self.entity_attributes[carrier]["source"] = "Optical In"
        self.selected = carrier
        self.assertEqual(self.health_state(), "idle")
        self.selected = self.players[0]
        self.players.append("media_player.test_other_appletv")
        self.assertEqual(self.health_state(), "idle")

    def test_paused_suspicion_requires_known_old_clock_and_component_suppression(self):
        self.upstream = "paused"
        self.attributes = {"app_name": "YouTube", "media_title": "Paused video"}
        carrier = "media_player.test_wiim"
        self.state_values.update({"sensor.component_active_target": carrier, carrier: "playing"})
        self.entity_attributes[carrier] = {"source": "Optical In"}
        self.entity_attributes["sensor.component_now_playing_freshness_age"] = {
            "suppression_reason": "paused_stale_hidden",
        }
        for clock in (None, "invalid", self.clock + timedelta(seconds=1),
                      self.clock - timedelta(seconds=899)):
            with self.subTest(clock=clock):
                self.attributes["media_position_updated_at"] = clock
                self.assertEqual(self.health_state(), "healthy")
        self.attributes["media_position_updated_at"] = self.clock - timedelta(seconds=900)
        self.assertEqual(self.health_state(), "suspected_stall")
        self.entity_attributes["sensor.component_now_playing_freshness_age"] = {}
        self.assertEqual(self.health_state(), "idle")
        self.entity_attributes["sensor.component_now_playing_freshness_age"] = {
            "suppression_reason": "paused_stale_hidden",
        }
        self.attributes["app_name"] = "unknown"
        self.assertEqual(self.health_state(), "idle")

    def test_unavailable_player_is_recoverable_but_unknown_metadata_is_not_health(self):
        self.upstream = "unavailable"
        self.attempt()
        self.assertEqual(self.state_values["input_number.spectra_ls_appletv_recovery_attempts"], 1)
        self.upstream = "playing"
        self.attributes = {"media_title": "unknown", "media_artist": "unavailable"}
        self.assertEqual(self.health_state(), "suspected_stall")
        self.attributes = {"media_title": "Real track"}
        self.assertEqual(self.health_state(), "healthy")

    def test_discovery_does_not_select_music_assistant_or_ambiguous_players(self):
        self.players.append("media_player.test_other_appletv")
        self.selected = "media_player.test_music_assistant"
        self.assertEqual(self.health_state(), "ambiguous")
        self.players = []
        self.assertEqual(self.health_state(), "not_configured")

    def test_cooldown_boundary_and_persistent_three_attempt_budget(self):
        self.attributes = {"app_name": "YouTube"}
        self.attempt()
        self.clock += timedelta(seconds=899)
        self.attempt()
        self.assertEqual(self.state_values["input_number.spectra_ls_appletv_recovery_attempts"], 1)
        self.clock += timedelta(seconds=1)
        self.attempt()
        self.clock += timedelta(seconds=900)
        self.attempt()
        self.clock += timedelta(seconds=900)
        self.attempt()
        self.assertEqual(sum(s == "homeassistant.reload_config_entry" for s, _ in self.calls), 3)
        self.assertEqual(self.state_values["input_text.spectra_ls_appletv_recovery_result"], "exhausted")

    def test_reload_error_cannot_bypass_saved_budget_or_timestamp(self):
        self.attributes = {"app_name": "YouTube"}
        self.fail_reload = True
        with self.assertRaisesRegex(RuntimeError, "reload failed"):
            self.attempt()
        self.assertEqual(self.state_values["input_number.spectra_ls_appletv_recovery_attempts"], 1)
        self.assertEqual(self.timestamp(self.state_values["input_datetime.spectra_ls_appletv_last_reload"]),
                         self.clock.timestamp())
        self.fail_reload = False
        self.calls = []
        self.attempt()
        self.assertEqual(self.calls, [])

    def test_only_stable_post_attempt_metadata_resets_the_breaker(self):
        self.state_values["input_number.spectra_ls_appletv_recovery_attempts"] = 3
        self.state_values["input_datetime.spectra_ls_appletv_last_reload"] = (
            self.clock - timedelta(seconds=100)).isoformat()
        self.upstream = "playing"
        self.attributes = {"media_title": "Real track"}
        branch = self.package["automation"][1]["action"][1]["choose"][0]
        context = {"player": self.players[0], "entry": self.entry, "attempts": 3,
                   "recovery_clock": None}
        self.upstream_updated = self.clock - timedelta(seconds=200)
        self.assertFalse(self.conditions(branch["conditions"], context))
        self.upstream_updated = self.clock
        self.age = 59
        self.assertFalse(self.conditions(branch["conditions"], context))
        self.age = 60
        self.assertTrue(self.conditions(branch["conditions"], context))
        self.execute(branch["sequence"], context)
        self.assertEqual(self.state_values["input_number.spectra_ls_appletv_recovery_attempts"], 0)
        self.assertIn(("persistent_notification.dismiss",
                       {"notification_id": "spectra_ls_appletv_recovery"}), self.calls)

    def test_old_playback_clock_cannot_reset_breaker_on_unrelated_attribute_update(self):
        self.upstream = "playing"
        self.attributes = {"media_title": "Long video"}
        self.state_values["input_datetime.spectra_ls_appletv_last_reload"] = (
            self.clock - timedelta(seconds=100)).isoformat()
        branch = self.package["automation"][1]["action"][1]["choose"][0]
        context = {"player": self.players[0], "entry": self.entry, "attempts": 3,
                   "recovery_clock": (self.clock - timedelta(seconds=101)).timestamp()}
        self.assertFalse(self.conditions(branch["conditions"], context))
        context["recovery_clock"] = (self.clock - timedelta(seconds=100)).timestamp()
        self.assertTrue(self.conditions(branch["conditions"], context))
        self.upstream = "paused"
        self.attributes["media_position_updated_at"] = self.clock - timedelta(hours=14)
        self.assertFalse(self.conditions(branch["conditions"], context))


if __name__ == "__main__":
    unittest.main()
