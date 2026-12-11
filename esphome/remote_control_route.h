// Description: Parse the target-bound Home Assistant remote control snapshot.
// Version: 2026.12.11.1
// Last updated: 2026-12-11
// PARITY DIRECTIVE: Review remote routing against component contracts and version metadata.
#pragma once

#include <arpa/inet.h>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <string>

namespace esphome {
namespace remote_control {

struct Route {
  std::string target;
  std::string hosts;
  uint16_t port = 0;
  float volume = NAN;
  int mute = -1;
};

inline bool parse_route(const std::string &packet, Route &result) {
  std::string fields[5];
  size_t start = 0;
  for (size_t i = 0; i < 5; ++i) {
    const size_t end = packet.find('|', start);
    if ((i < 4 && end == std::string::npos) ||
        (i == 4 && end != std::string::npos)) return false;
    fields[i] = packet.substr(start, end == std::string::npos ? end : end - start);
    start = end == std::string::npos ? packet.size() : end + 1;
  }
  if (fields[0].compare(0, 13, "media_player.") != 0 || fields[0].size() == 13) return false;
  for (size_t i = 13; i < fields[0].size(); ++i) {
    const char c = fields[0][i];
    if (!(c >= 'a' && c <= 'z') && !(c >= '0' && c <= '9') && c != '_') return false;
  }
  size_t host_start = 0;
  while (host_start < fields[1].size()) {
    const size_t end = fields[1].find(',', host_start);
    std::string host = fields[1].substr(host_start, end == std::string::npos ? end : end - host_start);
    const size_t first = host.find_first_not_of(" \t");
    const size_t last = host.find_last_not_of(" \t");
    if (first == std::string::npos) return false;
    host = host.substr(first, last - first + 1);
    in_addr address{};
    if (inet_pton(AF_INET, host.c_str(), &address) != 1) return false;
    if (end == std::string::npos) break;
    host_start = end + 1;
    if (host_start == fields[1].size()) return false;
  }
  if (fields[1].empty() || fields[2].empty()) return false;
  for (char c : fields[2]) if (c < '0' || c > '9') return false;
  char *end = nullptr;
  const long port = std::strtol(fields[2].c_str(), &end, 10);
  if (*end != '\0' || port < 1 || port > 65535) return false;
  float volume = NAN;
  if (fields[3] != "unknown") {
    volume = std::strtof(fields[3].c_str(), &end);
    if (end == fields[3].c_str() || *end != '\0' ||
        !std::isfinite(volume) || volume < 0 || volume > 1) return false;
  }
  int mute = -1;
  if (fields[4] == "True") mute = 1;
  else if (fields[4] == "False") mute = 0;
  else if (fields[4] != "unknown") return false;
  result = {fields[0], fields[1], static_cast<uint16_t>(port), volume, mute};
  return true;
}

}  // namespace remote_control
}  // namespace esphome
