# Description: Exercise remote sleep and guarded actions from the ESPHome YAML.
# Version: 2026.12.29.4
# Last updated: 2026-12-29

import ast
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from jinja2 import Environment
from jinja2.nativetypes import NativeEnvironment
import yaml


ROOT = Path(__file__).resolve().parents[2]


class ESPHomeLoader(yaml.SafeLoader):
    pass


ESPHomeLoader.add_constructor("!secret", lambda loader, node: "redacted")
ESPHomeLoader.add_constructor("!lambda", lambda loader, node: loader.construct_scalar(node))


class RemoteRegressionTests(unittest.TestCase):
    def test_lighting_relative_steps_saturate_independently(self):
        sequence = yaml.safe_load((ROOT / "packages/spectra_ls_remote.yaml").read_text())[
            "script"]["spectra_ls_remote_lighting"]["sequence"]
        template = sequence[3]["default"][0]["variables"]["plan"]
        states = {"light.full": "on", "light.mid": "on", "light.low": "on",
                  "light.off": "off", "light.switch": "on", "light.missing": "on"}
        brightness = {"light.full": 255, "light.mid": 230, "light.low": 10}
        env = NativeEnvironment()
        env.globals.update(
            is_state=lambda entity, value: states[entity] == value,
            state_attr=lambda entity, key: (["onoff"] if entity == "light.switch" else ["brightness"])
            if key == "supported_color_modes" else brightness.get(entity),
        )
        def plan(step):
            rendered = env.from_string(template).render(
                available_targets=list(states), operation="step", step=step)
            return ast.literal_eval(rendered.strip()) if isinstance(rendered, str) else rendered

        up = {item["entity"]: item for item in plan(6)}
        self.assertNotIn("light.full", up)
        self.assertEqual(up["light.mid"]["brightness"], 245)
        self.assertEqual(up["light.low"]["brightness"], 25)
        self.assertEqual(up["light.off"]["brightness"], 15)
        self.assertNotIn("light.switch", up)
        self.assertTrue(up["light.missing"]["invalid"])
        brightness["light.mid"] = 255
        up = {item["entity"]: item for item in plan(6)}
        self.assertNotIn("light.mid", up)
        self.assertEqual(up["light.low"]["brightness"], 25)
        down = {item["entity"]: item for item in plan(-6)}
        self.assertEqual(down["light.full"]["brightness"], 240)
        self.assertFalse(down["light.low"]["on"])
        self.assertNotIn("light.off", down)

    def test_lighting_label_scope_and_pulse_restore_guard(self):
        sequence = yaml.safe_load((ROOT / "packages/spectra_ls_remote.yaml").read_text())[
            "script"]["spectra_ls_remote_lighting"]["sequence"]
        env = NativeEnvironment()
        state = {"light.a": "on", "light.b": "off", "light.bad": "unavailable"}
        brightness = {"light.a": 100, "light.b": None}
        env.tests["match"] = lambda value, pattern: bool(re.match(pattern, value))
        env.tests["is_state"] = lambda entity, value: state.get(entity) == value
        env.globals.update(
            label_entities=lambda label: ["light.a", "light.b", "light.bad", "switch.unrelated"],
            is_state=lambda entity, value: state.get(entity) == value,
            state_attr=lambda entity, key: ["brightness"] if key == "supported_color_modes"
            else brightness.get(entity),
        )
        self.assertEqual(env.from_string(sequence[0]["variables"]["targets"]).render(
            resolved_label="remote"), ["light.a", "light.b", "light.bad"])
        self.assertEqual(env.from_string(sequence[0]["variables"]["targets"]).render(
            resolved_label=None), [])
        self.assertEqual(env.from_string(sequence[0]["variables"]["available_targets"]).render(
            targets=list(state)), ["light.a", "light.b"])
        template = sequence[3]["default"][0]["variables"]["plan"]
        rendered = env.from_string(template).render(
            available_targets=["light.a", "light.b"], operation="pulse", step=0)
        plan = ast.literal_eval(rendered.strip()) if isinstance(rendered, str) else rendered
        self.assertEqual(plan[0]["original_brightness"], 100)
        self.assertEqual(plan[0]["brightness"], 49)
        self.assertFalse(plan[1]["original_on"])
        guard = sequence[3]["default"][4]["then"][1]["repeat"]["sequence"][0]["if"][0]["value_template"]
        brightness["light.a"] = 49
        self.assertTrue(env.from_string(guard).render(repeat={"item": plan[0]}))
        brightness["light.a"] = 180
        self.assertFalse(env.from_string(guard).render(repeat={"item": plan[0]}))
        state["light.a"] = "off"
        self.assertFalse(env.from_string(guard).render(repeat={"item": plan[0]}))

    def test_control_packet_is_target_bound(self):
        config = yaml.safe_load((ROOT / "packages/spectra_ls_remote.yaml").read_text())
        template = config["template"][0]["sensor"][0]["state"]
        values = {
            "sensor.component_active_target": "media_player.test",
            "sensor.component_control_hosts": "192.0.2.10",
            "sensor.component_control_port": "8899",
            "media_player.test": "playing",
        }
        attributes = {
            "sensor.component_active_target": {"resolved_control_path": "linkplay_tcp"},
            "sensor.component_control_hosts": {
                "gate_status": "ready",
                "component_authoritative_candidate": {
                    "target": "media_player.test", "host": "192.0.2.10",
                    "control_path": "linkplay_tcp", "control_capable": True,
                },
            },
            "sensor.component_control_port": {"control_hosts": "192.0.2.10"},
            "media_player.test": {"volume_level": 0.4, "is_volume_muted": False},
        }
        env = Environment()
        env.globals.update(
            states=lambda entity: values.get(entity, "unknown"),
            state_attr=lambda entity, key: attributes.get(entity, {}).get(key),
        )

        def packet():
            return env.from_string(template).render().strip()

        self.assertEqual(packet(), "media_player.test|192.0.2.10|8899|0.4|False")
        candidate = attributes["sensor.component_control_hosts"]["component_authoritative_candidate"]
        for key, invalid in (("target", "media_player.other"), ("host", "192.0.2.11"),
                             ("control_capable", False), ("control_path", "unsupported")):
            original = candidate[key]
            candidate[key] = invalid
            self.assertEqual(packet(), "unavailable", key)
            candidate[key] = original
        attributes["sensor.component_control_port"]["control_hosts"] = "192.0.2.11"
        self.assertEqual(packet(), "unavailable")
        attributes["sensor.component_control_port"]["control_hosts"] = "192.0.2.10"
        attributes["sensor.component_control_hosts"]["gate_status"] = "blocked"
        self.assertEqual(packet(), "unavailable")
        attributes["sensor.component_control_hosts"]["gate_status"] = "ready"
        values["sensor.component_control_hosts"] = "unknown"
        candidate["host"] = "unknown"
        attributes["sensor.component_control_port"]["control_hosts"] = "unknown"
        self.assertEqual(packet(), "unavailable")
        candidate["host"] = "192.0.2.10"
        values["sensor.component_control_hosts"] = "192.0.2.10"
        attributes["sensor.component_control_port"]["control_hosts"] = "192.0.2.10"
        attributes["media_player.test"]["volume_level"] = True
        self.assertEqual(packet(), "media_player.test|192.0.2.10|8899|unknown|False")
        values["media_player.test"] = "unavailable"
        self.assertEqual(packet(), "unavailable")

    def test_sleep_charge_and_action_guards(self):
        config = yaml.load(
            (ROOT / "esphome/spectra_ls_remote.yaml").read_text(),
            Loader=ESPHomeLoader,
        )
        self.assertEqual(
            ["${encoder_press_pin}", "${encoder_pin_a}"],
            [pin["number"] for pin in config["deep_sleep"]["esp32_ext1_wakeup"]["pins"]],
        )
        self.assertNotIn("remote_next_track_button", {item.get("id") for item in config["binary_sensor"]})

        def expand(code):
            code = re.sub(
                r"\$\{([^}]+)\}",
                lambda match: str(config["substitutions"][match[1]]),
                code,
            )
            return re.sub(r"id\((\w+)\)", r"\1", code)

        globals_code = "\n".join(
            f"{item['type']} {item['id']} = {expand(item['initial_value'])};"
            for item in config["globals"]
        )
        battery = next(
            item for item in config["sensor"]
            if item.get("id") == "remote_battery_voltage"
        )["on_value"][0]["lambda"]
        sleep = config["interval"][1]["then"][0]["if"]["condition"]["lambda"]
        wake_pins = config["interval"][1]["then"][0]["if"]["then"][0]["if"]["condition"]["lambda"]
        scripts = {item["id"]: item for item in config["script"]}
        mute = scripts["remote_mute_guarded"]["then"][1]["lambda"]
        volume = scripts["remote_volume_adjust_guarded"]["then"][1]["lambda"]
        packet = next(
            item for item in config["text_sensor"]
            if item.get("id") == "remote_control_packet"
        )["on_value"][0]["lambda"]
        disconnect = config["api"]["on_client_disconnected"][0]["lambda"]
        mode_change = scripts["remote_emit_encoder_long_press"]["then"][3]["lambda"]
        lighting_step = scripts["remote_brightness_adjust_guarded"]["then"][1]["if"]["condition"]["lambda"]
        lighting_press = scripts["remote_emit_encoder_press"]["then"][2]["if"]
        press_mode = lighting_press["condition"]["lambda"]
        press_guard = lighting_press["then"][0]["if"]["condition"]["lambda"]
        timeout = config["interval"][0]["then"][0]["lambda"]
        lighting_flush = scripts["remote_flush_lighting_turn"]["then"][1]["lambda"]

        source = """
#include <string>
#include <string_view>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cctype>
#include <cassert>
#include <vector>
#include "remote_control_route.h"
using std::isnan;
struct StringRef {
  std::string_view value;
  explicit StringRef(std::string_view text = {}) : value(text) {}
  operator std::string() const { return std::string(value); }
};
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGD(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
using gpio_num_t = int;
using esp_err_t = int;
constexpr esp_err_t ESP_OK = 0;
int failing_pin = -1;
std::vector<int> initialized_pins, restored_pins, pulled_up_pins;
esp_err_t rtc_gpio_init(gpio_num_t pin) { initialized_pins.push_back(pin); return ESP_OK; }
esp_err_t rtc_gpio_pulldown_dis(gpio_num_t pin) { return pin == failing_pin ? 1 : ESP_OK; }
esp_err_t rtc_gpio_pullup_en(gpio_num_t pin) { pulled_up_pins.push_back(pin); return ESP_OK; }
esp_err_t rtc_gpio_deinit(gpio_num_t pin) { restored_pins.push_back(pin); return ESP_OK; }
uint32_t clock_ms = 0;
uint32_t millis() { return clock_ms; }
struct Text {
  std::string state;
  bool has_state() { return !state.empty(); }
  void publish_state(const std::string &value) { state = value; }
};
struct Script {
  int emitted = 0;
  void stop() {}
  void execute(int delta) { emitted += delta; }
};
struct Numeric { float state = 0; bool has_state() { return false; } };
struct Switch { bool state = false; bool has_state() { return true; } };
struct Api {
  bool connected = true;
  bool is_connected() { return connected; }
  bool is_connected_with_state_subscription() { return connected; }
};
Text remote_active_target{"media_player.test"};
Numeric remote_battery_voltage_raw;
Switch remote_volume_acceleration_enabled;
Switch remote_encoder_press_button, remote_encoder_wake_held;
Api remote_ha_api;
Text remote_control_mode;
Script remote_flush_encoder_turn;
Script remote_flush_lighting_turn, remote_emit_encoder_turn;
int sends = 0;
bool queue_succeeds = true;
std::string sent_hosts;
uint16_t sent_port = 0;
int sent_volume = -1;
namespace esphome { namespace arylic_tcp {
bool send_volume_multi(const std::string &hosts, uint16_t port, int volume) {
  ++sends; sent_hosts = hosts; sent_port = port; sent_volume = volume; return queue_succeeds;
}
bool send_mute_multi(const std::string &, uint16_t, bool) { ++sends; return queue_succeeds; }
} }
""" + globals_code + "\n"
        source += f"void sample(float x) {{ {expand(battery)} }}\n"
        source += f"bool should_sleep() {{ {expand(sleep)} }}\n"
        source += f"bool configure_wake_pins() {{ {expand(wake_pins)} }}\n"
        source += f"void receive(const std::string &x) {{ {expand(packet)} }}\n"
        source += f"template<typename ClientInfo> void disconnect(const ClientInfo &client_info) {{ {expand(disconnect)} }}\n"
        source += f"void mute() {{ {expand(mute)} }}\n"
        source += f"void volume(int delta) {{ {expand(volume)} }}\n"
        source += f"void change_mode() {{ {expand(mode_change)} }}\n"
        source += f"bool lighting_step(int delta) {{ {expand(lighting_step)} }}\n"
        source += f"void mode_timeout() {{ {expand(timeout)} }}\n"
        source += f"bool press_is_lighting() {{ {expand(press_mode)} }}\n"
        source += f"bool lighting_press() {{ {expand(press_guard)} }}\n"
        source += f"void lighting_flush() {{ {expand(lighting_flush)} }}\n"
        source += """
int main() {
  for (int i = 1; i <= 4; ++i) {
    clock_ms = i * 25000; sample(4.10f);
  }
  assert(!remote_battery_charging_estimated);
  assert(should_sleep());
  remote_encoder_press_button.state = true;
  assert(!should_sleep());
  remote_encoder_press_button.state = false;
  remote_encoder_wake_held.state = true;
  assert(!should_sleep());
  remote_encoder_wake_held.state = false;
  assert(configure_wake_pins());
  assert((pulled_up_pins == std::vector<int>{1, 2}));
  failing_pin = 2;
  assert(!configure_wake_pins());
  assert((restored_pins == std::vector<int>{2, 1}));
  remote_battery_voltage_last_ms = 0;
  remote_battery_voltage_last_v = NAN;
  float v[] = {3.70f, 3.71f, 3.71f, 3.72f, 3.73f};
  for (int i = 0; i < 5; ++i) {
    clock_ms = 200000 + i * 25000; sample(v[i]);
  }
  assert(remote_battery_charge_rise_count == 2);
  sample(3.74f);
  remote_battery_charging_estimated = true;
  assert(should_sleep());
  esphome::remote_control::Route parsed;
  assert(esphome::remote_control::parse_route("media_player.test|192.0.2.1, 192.0.2.2|8899|0.4|False", parsed));
  assert(!esphome::remote_control::parse_route("media_player.test|192.0.2.1,unknown|8899|0.4|False", parsed));
  assert(!esphome::remote_control::parse_route("media_player.test|192.0.2.1|8899garbage|0.4|False", parsed));
  assert(!esphome::remote_control::parse_route("media_player.test|192.0.2.1|8899|nan|False", parsed));
  assert(!esphome::remote_control::parse_route("media_player.test|192.0.2.1|8899|0.4|False|extra", parsed));
  clock_ms = 500000;
  receive("media_player.test|192.0.2.1|8899|0.4|False");
  remote_last_volume_step_ms = clock_ms;
  volume(1); volume(-1);
  assert(sends == 0);
  clock_ms += 100;
  volume(1);
  assert(sends == 1 && sent_hosts == "192.0.2.1" && sent_port == 8899 && sent_volume == 42);
  clock_ms += 100;
  remote_last_encoder_turn_interval_ms = 50;
  const float shadow_before_failure = remote_volume_level_shadow;
  queue_succeeds = false;
  volume(1);
  assert(remote_volume_level_shadow == shadow_before_failure);
  clock_ms += 300;
  mute();
  assert(!remote_mute_state);
  clock_ms += 300;
  queue_succeeds = true;
  mute();
  assert(remote_mute_state);
  clock_ms += 300;
  remote_active_target.state = "media_player.other";
  const int sends_before_block = sends;
  volume(-1); mute();
  assert(sends == sends_before_block);
  receive("media_player.other|192.0.2.2|9000|0.8|True");
  volume(-1);
  assert(sent_hosts == "192.0.2.2" && sent_port == 9000 && sent_volume == 78);
  assert(remote_mute_state);
  receive("media_player.other|192.0.2.2|9000|unknown|unknown");
  const int sends_before_unknown = sends;
  volume(1); mute();
  assert(sends == sends_before_unknown);
  receive("media_player.other|192.0.2.2|9000|0.1|False");
  assert(std::fabs(remote_volume_level_shadow - 0.1f) < 0.0001f);
  assert(!remote_mute_state);
  receive("unavailable");
  assert(!remote_route_valid);
  receive("media_player.other|192.0.2.2|9000|0.4|False");
  disconnect(std::string("ESPHome dashboard"));
  assert(remote_route_valid);
  disconnect(std::string("Home Assistant 2026.12.2"));
  assert(!remote_route_valid);
  receive("media_player.other|192.0.2.2|9000|0.4|False");
  disconnect(StringRef("ESPHome dashboard"));
  assert(remote_route_valid);
  disconnect(StringRef("Home Assistant 2026.12.3"));
  assert(!remote_route_valid);
  receive("media_player.other|192.0.2.2|9000|0.4|False");
  disconnect(StringRef());
  assert(remote_route_valid);
  receive("media_player.other|192.0.2.2|9000|0.4|False");
  remote_ha_api.connected = false;
  disconnect(StringRef("other client"));
  assert(!remote_route_valid);
  const int sends_before_disconnect = sends;
  volume(1); mute();
  assert(sends == sends_before_disconnect);
  remote_ha_api.connected = true;
  volume(1);
  assert(sends == sends_before_disconnect);
  receive("media_player.other|192.0.2.2|9000|0.4|False");
  clock_ms += 100;
  volume(1);
  assert(sends == sends_before_disconnect + 1);
  remote_pending_encoder_delta = 3;
  change_mode();
  assert(remote_brightness_mode_active && remote_control_mode.state == "Lighting");
  assert(remote_pending_encoder_delta == 0);
  assert(remote_brightness_mode_until_ms == clock_ms + 30000);
  remote_pending_encoder_delta = 3;
  remote_lighting_request_busy = true;
  lighting_flush();
  assert(remote_pending_encoder_delta == 3 && remote_emit_encoder_turn.emitted == 0);
  remote_lighting_request_busy = false;
  lighting_flush();
  assert(remote_pending_encoder_delta == 0 && remote_emit_encoder_turn.emitted == 3);
  assert(press_is_lighting());
  clock_ms += 100;
  assert(lighting_press());
  assert(remote_brightness_mode_until_ms == clock_ms + 30000);
  clock_ms += 100;
  assert(lighting_step(2));
  assert(remote_brightness_step_pending_pct == 12);
  assert(remote_brightness_mode_until_ms == clock_ms + 30000);
  const auto previous_deadline = remote_brightness_mode_until_ms;
  assert(!lighting_step(0));
  change_mode();
  assert(!remote_brightness_mode_active && remote_control_mode.state == "Audio");
  assert(!press_is_lighting());
  remote_pending_encoder_delta = 2;
  lighting_flush();
  assert(remote_pending_encoder_delta == 0 && remote_emit_encoder_turn.emitted == 3);
  assert(!lighting_step(1));
  change_mode();
  remote_pending_encoder_delta = 2;
  clock_ms += 30000;
  mode_timeout();
  assert(!remote_brightness_mode_active && remote_pending_encoder_delta == 0);
  assert(remote_control_mode.state == "Audio");
  assert(!lighting_step(1));
  change_mode();
  remote_ha_api.connected = false;
  assert(!lighting_step(1));
  assert(press_is_lighting() && !lighting_press());
  clock_ms += 30000;
  assert(!lighting_press());
  assert(!press_is_lighting());
}
"""
        with tempfile.TemporaryDirectory(prefix="spectra-remote-test-") as directory:
            executable = Path(directory) / "remote-test"
            subprocess.run(
                ["g++", "-std=c++17", "-I", str(ROOT / "esphome"),
                 "-x", "c++", "-", "-o", str(executable)],
                input=source,
                text=True,
                check=True,
            )
            subprocess.run([str(executable)], check=True)

    def test_tcp_queue_preserves_pending_commands_and_reports_failures(self):
        headers = {
            "esphome.h": """
#pragma once
#include <cstdint>
#include <cstdio>
uint32_t millis();
void test_warn(const char *);
#define ESP_LOGW(tag, format, ...) test_warn(format)
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGD(...) ((void)0)
""",
            "lwip/sockets.h": "#pragma once\n#include <sys/socket.h>\n#include <sys/select.h>\n",
            "freertos/FreeRTOS.h": """
#pragma once
#include <cstddef>
#include <cstdint>
#include <deque>
#include <mutex>
#include <vector>
using UBaseType_t = unsigned;
struct FakeQueue { size_t capacity, item_size; std::deque<std::vector<char>> items; };
using QueueHandle_t = FakeQueue *;
using TaskHandle_t = void *;
using SemaphoreHandle_t = std::mutex *;
constexpr int pdTRUE = 1, pdPASS = 1, portMAX_DELAY = -1;
#define pdMS_TO_TICKS(ms) (ms)
""",
            "freertos/queue.h": """
#pragma once
#include "FreeRTOS.h"
#include <cstring>
struct QueueDrained {};
inline QueueHandle_t xQueueCreate(size_t n, size_t size) { return new FakeQueue{n, size, {}}; }
inline int xQueueSend(QueueHandle_t q, const void *item, int) {
  if (q->items.size() >= q->capacity) return 0;
  const char *p = static_cast<const char *>(item);
  q->items.emplace_back(p, p + q->item_size);
  return pdTRUE;
}
inline int xQueueReceive(QueueHandle_t q, void *item, int wait) {
  if (q->items.empty()) { if (wait == portMAX_DELAY) throw QueueDrained{}; return 0; }
  std::memcpy(item, q->items.front().data(), q->item_size);
  q->items.pop_front();
  return pdTRUE;
}
""",
            "freertos/semphr.h": """
#pragma once
#include "FreeRTOS.h"
inline SemaphoreHandle_t xSemaphoreCreateMutex() { return new std::mutex; }
inline int xSemaphoreTake(SemaphoreHandle_t mutex, int) { mutex->lock(); return pdTRUE; }
inline int xSemaphoreGive(SemaphoreHandle_t mutex) { mutex->unlock(); return pdTRUE; }
""",
            "freertos/task.h": """
#pragma once
#include "FreeRTOS.h"
inline int xTaskCreate(void (*)(void *), const char *, unsigned, void *, unsigned, TaskHandle_t *task) {
  *task = reinterpret_cast<void *>(1); return pdPASS;
}
inline void vTaskDelay(int) {}
""",
        }
        source = """
#include <cassert>
#include <cstring>
#include <cstdint>
uint32_t clock_ms = 100;
uint32_t millis() { return clock_ms; }
int failed_commands = 0;
void test_warn(const char *format) {
  if (std::strstr(format, "queued command failed")) ++failed_commands;
}
#define REMOTE_ARYLIC_TCP_QUEUE_LEN 2
#include "arylic_tcp_remote.h"
using namespace esphome::arylic_tcp;
int main() {
  assert(send_volume("first", 8899, 10));
  assert(!send_volume_multi("second,third", 8899, 20));
  assert(arylic_tcp_queue->items.size() == 2);
  assert(!send_volume("first", 8899, 30));
  xSemaphoreTake(arylic_tcp_pending_mutex, portMAX_DELAY);
  auto *pending = find_pending("first", 8899, false);
  assert(pending && std::strstr(pending->last_payload, "VOL:10"));
  assert(find_pending("third", 8899, false) == nullptr);
  xSemaphoreGive(arylic_tcp_pending_mutex);
  ArylicTcpItem item{};
  assert(xQueueReceive(arylic_tcp_queue, &item, 0) == pdTRUE);
  assert(std::strcmp(item.host, "first") == 0);
  assert(xQueueReceive(arylic_tcp_queue, &item, 0) == pdTRUE);
  assert(std::strcmp(item.host, "second") == 0);
  assert(send_mute("not-an-ip", 8899, true));
  try { arylic_tcp_worker(nullptr); } catch (const QueueDrained &) {}
  assert(failed_commands == 1);
  assert(arylic_tcp_queued.load() == 3);
  assert(arylic_tcp_failed.load() == 1);
  assert(arylic_tcp_written.load() == 0);
}
"""
        with tempfile.TemporaryDirectory(prefix="spectra-remote-tcp-test-") as directory:
            root = Path(directory)
            for name, content in headers.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            executable = root / "remote-tcp-test"
            subprocess.run(
                ["g++", "-std=c++17", "-pthread", "-I", str(root), "-I", str(ROOT / "esphome"),
                 "-x", "c++", "-", "-o", str(executable)],
                input=source,
                text=True,
                check=True,
            )
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
