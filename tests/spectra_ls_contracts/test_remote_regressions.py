# Description: Exercise remote sleep and guarded actions from the ESPHome YAML.
# Version: 2026.12.11.2
# Last updated: 2026-12-11

from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


class ESPHomeLoader(yaml.SafeLoader):
    pass


ESPHomeLoader.add_constructor("!secret", lambda loader, node: "redacted")
ESPHomeLoader.add_constructor("!lambda", lambda loader, node: loader.construct_scalar(node))


class RemoteRegressionTests(unittest.TestCase):
    def test_sleep_charge_and_action_guards(self):
        config = yaml.load(
            (ROOT / "esphome/spectra_ls_remote.yaml").read_text(),
            Loader=ESPHomeLoader,
        )
        self.assertIn(
            "${next_button_pin}",
            [pin["number"] for pin in config["deep_sleep"]["esp32_ext1_wakeup"]["pins"]],
        )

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
        next_steps = scripts["remote_next_track_guarded"]["then"]
        next_guard = next_steps[1]["lambda"]
        next_condition = next_steps[2]["if"]["condition"]["lambda"]
        volume_functions = []
        for direction in ("up", "down"):
            steps = scripts[f"remote_volume_{direction}_guarded"]["then"]
            volume_functions.append(
                f"void volume_{direction}(int steps) {{"
                f"auto prepare = [&]() {{ {expand(steps[1]['lambda'])} }}; prepare();"
                f"auto send = [&]() {{ {expand(steps[2]['lambda'])} }}; send(); }}"
            )

        source = """
#include <string>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cctype>
#include <cassert>
#include <vector>
using std::isnan;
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
struct Text { std::string state; bool has_state() { return !state.empty(); } };
struct Numeric { float state = 0; bool has_state() { return false; } };
struct Switch { bool state = false; bool has_state() { return true; } };
struct Api { bool is_connected() { return true; } };
Text remote_active_target{"media_player.test"}, remote_fallback_target{""};
Text remote_esp_control_target{""}, remote_active_source{"Optical In"};
Text remote_control_hosts{"192.0.2.1"}, remote_control_hosts_prefixed{""};
Text remote_control_host{""}, remote_control_host_prefixed{""};
Text remote_control_port{""}, remote_control_port_prefixed{""};
Numeric remote_battery_voltage_raw, remote_active_volume_pct;
Switch remote_volume_acceleration_enabled;
Switch remote_encoder_press_button, remote_next_track_button, remote_encoder_wake_held;
Api remote_ha_api;
int sends = 0;
namespace esphome { namespace arylic_tcp {
bool send_volume_multi(const std::string &, uint16_t, int) { ++sends; return true; }
} }
""" + globals_code + "\n"
        source += f"void sample(float x) {{ {expand(battery)} }}\n"
        source += f"bool should_sleep() {{ {expand(sleep)} }}\n"
        source += f"bool configure_wake_pins() {{ {expand(wake_pins)} }}\n"
        source += f"void next_guard() {{ {expand(next_guard)} }}\n"
        source += f"bool next_allowed() {{ {expand(next_condition)} }}\n"
        source += "\n".join(volume_functions)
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
  remote_next_track_button.state = true;
  assert(!should_sleep());
  remote_next_track_button.state = false;
  remote_encoder_wake_held.state = true;
  assert(!should_sleep());
  remote_encoder_wake_held.state = false;
  assert(configure_wake_pins());
  assert((pulled_up_pins == std::vector<int>{1, 2, 7}));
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
  remote_resolved_target = "media_player.previous";
  next_guard();
  assert(!next_allowed());
  remote_active_source.state = "Spotify";
  next_guard();
  assert(next_allowed());
  assert(remote_resolved_target == "media_player.test");
  clock_ms = 500000;
  remote_last_volume_step_ms = clock_ms;
  volume_up(1); volume_down(1);
  assert(sends == 0);
  clock_ms += 100;
  volume_up(1);
  assert(sends == 1);
}
"""
        with tempfile.TemporaryDirectory(prefix="spectra-remote-test-") as directory:
            executable = Path(directory) / "remote-test"
            subprocess.run(
                ["g++", "-std=c++17", "-x", "c++", "-", "-o", str(executable)],
                input=source,
                text=True,
                check=True,
            )
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
