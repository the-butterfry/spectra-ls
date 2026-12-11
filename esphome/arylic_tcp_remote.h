// Description: Queued Arylic TCP transport helpers for Spectra LS Remote direct control path.
// Version: 2026.12.11.1
// Last updated: 2026-12-11
// PARITY DIRECTIVE: Review remote transport behavior against the component and runtime control contracts.

#pragma once

#include "esphome.h"
#include <arpa/inet.h>
#include <lwip/sockets.h>
#include <string>
#include <vector>
#include <unistd.h>
#include <errno.h>
#include <fcntl.h>
#include <cstring>
#include <algorithm>
#include <atomic>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

namespace esphome {
namespace arylic_tcp {

#ifndef REMOTE_ARYLIC_TCP_TIMEOUT_MS
#define REMOTE_ARYLIC_TCP_TIMEOUT_MS 180
#endif

#ifndef REMOTE_ARYLIC_TCP_MIN_INTERVAL_MS
#define REMOTE_ARYLIC_TCP_MIN_INTERVAL_MS 40
#endif

#ifndef REMOTE_ARYLIC_TCP_DUP_SUPPRESS_MS
#define REMOTE_ARYLIC_TCP_DUP_SUPPRESS_MS 35
#endif

#ifndef REMOTE_ARYLIC_TCP_BACKOFF_MS
#define REMOTE_ARYLIC_TCP_BACKOFF_MS 180
#endif

#ifndef REMOTE_ARYLIC_TCP_BURST_GUARD_ENABLED
#define REMOTE_ARYLIC_TCP_BURST_GUARD_ENABLED 1
#endif

#ifndef REMOTE_ARYLIC_TCP_BURST_WINDOW_MS
#define REMOTE_ARYLIC_TCP_BURST_WINDOW_MS 120
#endif

#ifndef REMOTE_ARYLIC_TCP_BURST_MAX_SENDS
#define REMOTE_ARYLIC_TCP_BURST_MAX_SENDS 5
#endif

#ifndef REMOTE_ARYLIC_TCP_QUEUE_LEN
#define REMOTE_ARYLIC_TCP_QUEUE_LEN 16
#endif

#ifndef REMOTE_ARYLIC_TCP_WORKER_STACK
#define REMOTE_ARYLIC_TCP_WORKER_STACK 4096
#endif

#ifndef REMOTE_ARYLIC_TCP_WORKER_PRIO
#define REMOTE_ARYLIC_TCP_WORKER_PRIO 1
#endif

#ifndef REMOTE_ARYLIC_TCP_LOG_INTERVAL_MS
#define REMOTE_ARYLIC_TCP_LOG_INTERVAL_MS 500
#endif

#ifndef REMOTE_ARYLIC_TCP_STALE_VOL_DROP_MS
#define REMOTE_ARYLIC_TCP_STALE_VOL_DROP_MS 900
#endif

#ifndef REMOTE_ARYLIC_TCP_VOL_MAX_ATTEMPTS
#define REMOTE_ARYLIC_TCP_VOL_MAX_ATTEMPTS 2
#endif

#ifndef REMOTE_ARYLIC_TCP_RETRY_DELAY_MS
#define REMOTE_ARYLIC_TCP_RETRY_DELAY_MS 12
#endif

inline void append_le_u32(std::vector<uint8_t> &out, uint32_t value) {
  out.push_back(static_cast<uint8_t>(value & 0xFF));
  out.push_back(static_cast<uint8_t>((value >> 8) & 0xFF));
  out.push_back(static_cast<uint8_t>((value >> 16) & 0xFF));
  out.push_back(static_cast<uint8_t>((value >> 24) & 0xFF));
}

inline void log_tx_throttled(const char *host, uint16_t port, const std::string &payload) {
  static uint32_t last_log_ms = 0;
  const uint32_t now = millis();
  if (now - last_log_ms < static_cast<uint32_t>(REMOTE_ARYLIC_TCP_LOG_INTERVAL_MS)) return;
  last_log_ms = now;
  ESP_LOGI("arylic_tcp", "TX host=%s port=%u payload=%s", host ? host : "", (unsigned) port,
           payload.c_str());
}

inline bool send_payload(const char *host, uint16_t port, const std::string &payload, uint32_t timeout_ms);

constexpr size_t ARYLIC_TCP_HOST_LEN = 64;
constexpr size_t ARYLIC_TCP_PAYLOAD_LEN = 128;
constexpr size_t ARYLIC_TCP_QUEUE_LEN = static_cast<size_t>(REMOTE_ARYLIC_TCP_QUEUE_LEN);
constexpr uint32_t ARYLIC_TCP_TIMEOUT_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_TIMEOUT_MS);
constexpr uint32_t ARYLIC_TCP_MIN_INTERVAL_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_MIN_INTERVAL_MS);
constexpr uint32_t ARYLIC_TCP_DUP_SUPPRESS_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_DUP_SUPPRESS_MS);
constexpr uint32_t ARYLIC_TCP_BACKOFF_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_BACKOFF_MS);
constexpr bool ARYLIC_TCP_BURST_GUARD_ENABLED = (REMOTE_ARYLIC_TCP_BURST_GUARD_ENABLED != 0);
constexpr uint32_t ARYLIC_TCP_BURST_WINDOW_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_BURST_WINDOW_MS);
constexpr uint8_t ARYLIC_TCP_BURST_MAX_SENDS = static_cast<uint8_t>(REMOTE_ARYLIC_TCP_BURST_MAX_SENDS);
constexpr uint32_t ARYLIC_TCP_WORKER_STACK = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_WORKER_STACK);
constexpr UBaseType_t ARYLIC_TCP_WORKER_PRIO = static_cast<UBaseType_t>(REMOTE_ARYLIC_TCP_WORKER_PRIO);
constexpr uint32_t ARYLIC_TCP_STALE_VOL_DROP_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_STALE_VOL_DROP_MS);
constexpr uint8_t ARYLIC_TCP_VOL_MAX_ATTEMPTS = static_cast<uint8_t>(REMOTE_ARYLIC_TCP_VOL_MAX_ATTEMPTS);
constexpr uint32_t ARYLIC_TCP_RETRY_DELAY_MS = static_cast<uint32_t>(REMOTE_ARYLIC_TCP_RETRY_DELAY_MS);

struct ArylicTcpItem {
  char host[ARYLIC_TCP_HOST_LEN];
  uint16_t port;
  char payload[ARYLIC_TCP_PAYLOAD_LEN];
  uint32_t enqueue_ms;
};

static QueueHandle_t arylic_tcp_queue = nullptr;
static TaskHandle_t arylic_tcp_task = nullptr;
static SemaphoreHandle_t arylic_tcp_pending_mutex = nullptr;

struct ArylicTcpRecent {
  char host[ARYLIC_TCP_HOST_LEN];
  uint16_t port;
  uint32_t last_send_ms;
  uint32_t burst_window_start_ms;
  uint8_t burst_send_count;
  char last_sent_payload[ARYLIC_TCP_PAYLOAD_LEN];
};

struct ArylicTcpPending {
  char host[ARYLIC_TCP_HOST_LEN];
  uint16_t port;
  uint32_t last_enqueue_ms;
  char last_payload[ARYLIC_TCP_PAYLOAD_LEN];
};

static ArylicTcpRecent arylic_tcp_recent[4] = {};
static ArylicTcpPending arylic_tcp_pending[4] = {};
static std::atomic<uint32_t> arylic_tcp_queued{0};
static std::atomic<uint32_t> arylic_tcp_written{0};
static std::atomic<uint32_t> arylic_tcp_failed{0};
static std::atomic<uint32_t> arylic_tcp_dropped{0};
static uint32_t arylic_tcp_backoff_until_ms = 0;
static uint8_t arylic_tcp_consecutive_failures = 0;
static uint32_t arylic_tcp_last_transient_errno_log_ms = 0;
static int arylic_tcp_persistent_sock = -1;
static char arylic_tcp_persistent_host[ARYLIC_TCP_HOST_LEN] = {};
static uint16_t arylic_tcp_persistent_port = 0;
static uint32_t arylic_tcp_persistent_last_used_ms = 0;

inline void log_socket_failure_errno(const char *stage, const char *host, uint16_t port, int err, uint8_t attempt);
inline bool wait_writable(int sock, uint32_t timeout_ms);
inline uint32_t remaining_ms(uint32_t deadline_ms);

inline uint32_t compute_timeout_budget_ms(uint32_t base_timeout_ms) {
  const uint8_t failures = arylic_tcp_consecutive_failures;
  if (failures == 0) return base_timeout_ms;
  const uint32_t extra_ms = std::min<uint32_t>(static_cast<uint32_t>(failures) * 70U, 220U);
  return base_timeout_ms + extra_ms;
}

inline void close_persistent_socket() {
  if (arylic_tcp_persistent_sock >= 0) {
    ::shutdown(arylic_tcp_persistent_sock, SHUT_RDWR);
    ::close(arylic_tcp_persistent_sock);
  }
  arylic_tcp_persistent_sock = -1;
  arylic_tcp_persistent_host[0] = '\0';
  arylic_tcp_persistent_port = 0;
  arylic_tcp_persistent_last_used_ms = 0;
}

inline bool persistent_socket_matches(const char *host, uint16_t port) {
  if (host == nullptr || host[0] == '\0') return false;
  if (arylic_tcp_persistent_sock < 0) return false;
  if (arylic_tcp_persistent_port != port) return false;
  return strncmp(arylic_tcp_persistent_host, host, ARYLIC_TCP_HOST_LEN) == 0;
}

inline int connect_socket_with_deadline(const char *host, uint16_t port, uint32_t deadline_ms, uint8_t attempt) {
  int sock = ::socket(AF_INET, SOCK_STREAM, IPPROTO_IP);
  if (sock < 0) {
    log_socket_failure_errno("socket()", host, port, errno, attempt);
    return -1;
  }

  sockaddr_in dest{};
  dest.sin_family = AF_INET;
  dest.sin_port = htons(port);
  dest.sin_addr.s_addr = inet_addr(host);
  if (dest.sin_addr.s_addr == INADDR_NONE) {
    ESP_LOGW("arylic_tcp", "invalid host=%s port=%u", host, (unsigned) port);
    ::close(sock);
    return -1;
  }

  int flags = ::fcntl(sock, F_GETFL, 0);
  if (flags >= 0) {
    ::fcntl(sock, F_SETFL, flags | O_NONBLOCK);
  }

  int conn_res = ::connect(sock, reinterpret_cast<sockaddr *>(&dest), sizeof(dest));
  if (conn_res != 0) {
    if (errno != EINPROGRESS) {
      log_socket_failure_errno("connect()", host, port, errno, attempt);
      ::close(sock);
      return -1;
    }
    const uint32_t wait_ms = remaining_ms(deadline_ms);
    if (!wait_writable(sock, wait_ms)) {
      if (attempt <= 1) {
        ESP_LOGD("arylic_tcp", "connect() timeout host=%s port=%u attempt=%u", host, (unsigned) port, (unsigned) attempt);
      } else {
        ESP_LOGW("arylic_tcp", "connect() timeout host=%s port=%u attempt=%u", host, (unsigned) port, (unsigned) attempt);
      }
      ::close(sock);
      return -1;
    }
    int err = 0;
    socklen_t err_len = sizeof(err);
    if (::getsockopt(sock, SOL_SOCKET, SO_ERROR, &err, &err_len) != 0 || err != 0) {
      log_socket_failure_errno("connect()", host, port, err, attempt);
      ::close(sock);
      return -1;
    }
  }

  return sock;
}

inline int ensure_persistent_socket(const char *host, uint16_t port, uint32_t deadline_ms, uint8_t attempt) {
  const uint32_t now = millis();
  if (arylic_tcp_persistent_sock >= 0) {
    const bool expired = (arylic_tcp_persistent_last_used_ms > 0) && (now - arylic_tcp_persistent_last_used_ms > 2500U);
    if (!persistent_socket_matches(host, port) || expired) {
      close_persistent_socket();
    }
  }

  if (persistent_socket_matches(host, port)) {
    arylic_tcp_persistent_last_used_ms = now;
    return arylic_tcp_persistent_sock;
  }

  int sock = connect_socket_with_deadline(host, port, deadline_ms, attempt);
  if (sock < 0) return -1;

  arylic_tcp_persistent_sock = sock;
  strncpy(arylic_tcp_persistent_host, host, ARYLIC_TCP_HOST_LEN - 1);
  arylic_tcp_persistent_host[ARYLIC_TCP_HOST_LEN - 1] = '\0';
  arylic_tcp_persistent_port = port;
  arylic_tcp_persistent_last_used_ms = now;
  return arylic_tcp_persistent_sock;
}

inline bool is_transient_socket_errno(int err) {
  switch (err) {
    case EAGAIN:
#if EWOULDBLOCK != EAGAIN
    case EWOULDBLOCK:
#endif
    case EINTR:
    case ETIMEDOUT:
    case ECONNABORTED:
    case ECONNRESET:
    case ENOTCONN:
    case EPIPE:
      return true;
    default:
      return false;
  }
}

inline void log_socket_failure_errno(const char *stage, const char *host, uint16_t port, int err, uint8_t attempt) {
  if (is_transient_socket_errno(err)) {
    const uint32_t now = millis();
    if (now - arylic_tcp_last_transient_errno_log_ms < 1000U) return;
    arylic_tcp_last_transient_errno_log_ms = now;
    ESP_LOGD("arylic_tcp", "%s transient host=%s port=%u errno=%d (%s) attempt=%u",
             stage ? stage : "socket", host ? host : "", (unsigned) port, err, strerror(err), (unsigned) attempt);
    return;
  }

  ESP_LOGW("arylic_tcp", "%s failed host=%s port=%u errno=%d (%s) attempt=%u",
           stage ? stage : "socket", host ? host : "", (unsigned) port, err, strerror(err), (unsigned) attempt);
}

inline bool tcp_backoff_active() {
  if (arylic_tcp_backoff_until_ms == 0) return false;
  const uint32_t now = millis();
  return static_cast<int32_t>(arylic_tcp_backoff_until_ms - now) > 0;
}

inline void tcp_backoff_start() {
  const uint32_t now = millis();
  arylic_tcp_backoff_until_ms = now + ARYLIC_TCP_BACKOFF_MS;
}

inline void note_send_failure(const char *host, uint16_t port, const char *reason) {
  if (arylic_tcp_consecutive_failures < 0xFF) arylic_tcp_consecutive_failures++;
  if (arylic_tcp_consecutive_failures >= 2) {
    tcp_backoff_start();
    ESP_LOGW("arylic_tcp", "send failure host=%s port=%u reason=%s count=%u -> backoff %ums",
             host ? host : "", (unsigned) port, reason ? reason : "unknown",
             (unsigned) arylic_tcp_consecutive_failures, (unsigned) ARYLIC_TCP_BACKOFF_MS);
  } else {
    ESP_LOGD("arylic_tcp", "send failure host=%s port=%u reason=%s count=%u (retry window)",
             host ? host : "", (unsigned) port, reason ? reason : "unknown",
             (unsigned) arylic_tcp_consecutive_failures);
  }
}

inline void note_send_success() {
  arylic_tcp_consecutive_failures = 0;
}

inline uint32_t compute_burst_guard_wait_ms(ArylicTcpRecent *recent) {
  if (!ARYLIC_TCP_BURST_GUARD_ENABLED || recent == nullptr) return 0;
  const uint32_t now = millis();
  if (recent->burst_window_start_ms == 0 || now - recent->burst_window_start_ms >= ARYLIC_TCP_BURST_WINDOW_MS) {
    recent->burst_window_start_ms = now;
    recent->burst_send_count = 0;
    return 0;
  }
  if (recent->burst_send_count < ARYLIC_TCP_BURST_MAX_SENDS) return 0;
  return ARYLIC_TCP_BURST_WINDOW_MS - (now - recent->burst_window_start_ms);
}

inline void note_burst_send(ArylicTcpRecent *recent) {
  if (!ARYLIC_TCP_BURST_GUARD_ENABLED || recent == nullptr) return;
  const uint32_t now = millis();
  if (recent->burst_window_start_ms == 0 || now - recent->burst_window_start_ms >= ARYLIC_TCP_BURST_WINDOW_MS) {
    recent->burst_window_start_ms = now;
    recent->burst_send_count = 1;
    return;
  }
  if (recent->burst_send_count < 0xFF) {
    recent->burst_send_count++;
  }
}

inline ArylicTcpRecent *find_recent(const char *host, uint16_t port) {
  if (host == nullptr || host[0] == '\0') return nullptr;
  ArylicTcpRecent *empty = nullptr;
  for (auto &entry : arylic_tcp_recent) {
    if (entry.host[0] == '\0') {
      if (empty == nullptr) empty = &entry;
      continue;
    }
    if (entry.port == port && strncmp(entry.host, host, ARYLIC_TCP_HOST_LEN) == 0) {
      return &entry;
    }
  }
  if (empty != nullptr) {
    strncpy(empty->host, host, ARYLIC_TCP_HOST_LEN - 1);
    empty->host[ARYLIC_TCP_HOST_LEN - 1] = '\0';
    empty->port = port;
    empty->last_send_ms = 0;
    empty->burst_window_start_ms = 0;
    empty->burst_send_count = 0;
    empty->last_sent_payload[0] = '\0';
    return empty;
  }
  return nullptr;
}

// Call only while holding arylic_tcp_pending_mutex.
inline ArylicTcpPending *find_pending(const char *host, uint16_t port, bool create) {
  ArylicTcpPending *empty = nullptr;
  for (auto &entry : arylic_tcp_pending) {
    if (entry.host[0] == '\0') {
      if (empty == nullptr) empty = &entry;
    } else if (entry.port == port && strncmp(entry.host, host, ARYLIC_TCP_HOST_LEN) == 0) {
      return &entry;
    }
  }
  if (!create || empty == nullptr) return nullptr;
  strncpy(empty->host, host, ARYLIC_TCP_HOST_LEN - 1);
  empty->host[ARYLIC_TCP_HOST_LEN - 1] = '\0';
  empty->port = port;
  return empty;
}

inline void arylic_tcp_worker(void *) {
  ArylicTcpItem item{};
  for (;;) {
    if (arylic_tcp_queue == nullptr) {
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    if (xQueueReceive(arylic_tcp_queue, &item, portMAX_DELAY) != pdTRUE) {
      continue;
    }
    std::string payload(item.payload);
    ArylicTcpRecent *recent = find_recent(item.host, item.port);
    if (recent != nullptr) {
      const bool payload_is_vol = payload.find(":VOL:") != std::string::npos;
      char latest[ARYLIC_TCP_PAYLOAD_LEN] = {};
      if (payload_is_vol) {
        xSemaphoreTake(arylic_tcp_pending_mutex, portMAX_DELAY);
        const auto *pending = find_pending(item.host, item.port, false);
        if (pending != nullptr) {
          strncpy(latest, pending->last_payload, ARYLIC_TCP_PAYLOAD_LEN - 1);
        }
        xSemaphoreGive(arylic_tcp_pending_mutex);
      }
      const bool latest_is_vol = strstr(latest, ":VOL:") != nullptr;
      if (payload_is_vol && latest_is_vol &&
          strncmp(latest, payload.c_str(), ARYLIC_TCP_PAYLOAD_LEN) != 0) {
        ESP_LOGI("arylic_tcp", "drop superseded queued VOL host=%s port=%u queued=%s latest=%s",
                 item.host, (unsigned) item.port, payload.c_str(), latest);
        arylic_tcp_dropped.fetch_add(1, std::memory_order_relaxed);
        continue;
      }
      const uint32_t burst_wait_ms = compute_burst_guard_wait_ms(recent);
      if (burst_wait_ms > 0) {
        static uint32_t last_burst_log_ms = 0;
        const uint32_t now = millis();
        if (now - last_burst_log_ms >= 500) {
          last_burst_log_ms = now;
          ESP_LOGI("arylic_tcp", "burst_guard host=%s port=%u wait=%ums", item.host,
                   (unsigned) item.port, (unsigned) burst_wait_ms);
        }
        vTaskDelay(pdMS_TO_TICKS(burst_wait_ms));
      }
      if (recent->last_sent_payload[0] != '\0' &&
          strncmp(recent->last_sent_payload, payload.c_str(), ARYLIC_TCP_PAYLOAD_LEN) == 0) {
        const uint32_t now = millis();
        if (now - recent->last_send_ms < ARYLIC_TCP_MIN_INTERVAL_MS) {
          arylic_tcp_dropped.fetch_add(1, std::memory_order_relaxed);
          vTaskDelay(1);
          continue;
        }
      }
    }

    const uint32_t now = millis();
    const uint32_t age_ms = (item.enqueue_ms == 0) ? 0 : (now - item.enqueue_ms);
    if (ARYLIC_TCP_STALE_VOL_DROP_MS > 0 && age_ms > ARYLIC_TCP_STALE_VOL_DROP_MS &&
        payload.find(":VOL:") != std::string::npos) {
      ESP_LOGW("arylic_tcp", "drop stale queued VOL host=%s port=%u age=%ums payload=%s",
               item.host, (unsigned) item.port, (unsigned) age_ms, payload.c_str());
      arylic_tcp_dropped.fetch_add(1, std::memory_order_relaxed);
      continue;
    }

    if (!send_payload(item.host, item.port, payload, ARYLIC_TCP_TIMEOUT_MS)) {
      arylic_tcp_failed.fetch_add(1, std::memory_order_relaxed);
      ESP_LOGW("arylic_tcp", "queued command failed host=%s port=%u payload=%s",
               item.host, (unsigned) item.port, payload.c_str());
    } else {
      arylic_tcp_written.fetch_add(1, std::memory_order_relaxed);
    }
    vTaskDelay(1);
  }
}

inline bool ensure_arylic_tcp_worker() {
  if (arylic_tcp_pending_mutex == nullptr) {
    arylic_tcp_pending_mutex = xSemaphoreCreateMutex();
  }
  if (arylic_tcp_queue == nullptr) {
    arylic_tcp_queue = xQueueCreate(ARYLIC_TCP_QUEUE_LEN, sizeof(ArylicTcpItem));
  }
  if (arylic_tcp_pending_mutex == nullptr || arylic_tcp_queue == nullptr) {
    ESP_LOGW("arylic_tcp", "queue or mutex not available");
    return false;
  }
  if (arylic_tcp_task == nullptr) {
    if (xTaskCreate(arylic_tcp_worker, "arylic_tcp_r", ARYLIC_TCP_WORKER_STACK, nullptr,
                    ARYLIC_TCP_WORKER_PRIO, &arylic_tcp_task) != pdPASS) {
      ESP_LOGW("arylic_tcp", "worker task not available");
      return false;
    }
  }
  return true;
}

inline bool enqueue_payload(const char *host, uint16_t port, const std::string &payload) {
  if (host == nullptr || host[0] == '\0') {
    ESP_LOGW("arylic_tcp", "host not set");
    return false;
  }
  if (strlen(host) >= ARYLIC_TCP_HOST_LEN) {
    ESP_LOGW("arylic_tcp", "host too long");
    return false;
  }
  if (payload.empty()) {
    ESP_LOGW("arylic_tcp", "payload empty");
    return false;
  }
  if (payload.size() >= ARYLIC_TCP_PAYLOAD_LEN) {
    ESP_LOGW("arylic_tcp", "payload too long len=%u", (unsigned) payload.size());
    return false;
  }

  if (!ensure_arylic_tcp_worker()) return false;

  ArylicTcpItem item{};
  strncpy(item.host, host, ARYLIC_TCP_HOST_LEN - 1);
  item.host[ARYLIC_TCP_HOST_LEN - 1] = '\0';
  item.port = port;
  strncpy(item.payload, payload.c_str(), ARYLIC_TCP_PAYLOAD_LEN - 1);
  item.payload[ARYLIC_TCP_PAYLOAD_LEN - 1] = '\0';
  item.enqueue_ms = millis();

  xSemaphoreTake(arylic_tcp_pending_mutex, portMAX_DELAY);
  auto *pending = find_pending(host, port, false);
  if (pending != nullptr && pending->last_payload[0] != '\0' &&
      (item.enqueue_ms - pending->last_enqueue_ms) < ARYLIC_TCP_DUP_SUPPRESS_MS &&
      strncmp(pending->last_payload, payload.c_str(), ARYLIC_TCP_PAYLOAD_LEN) == 0) {
    xSemaphoreGive(arylic_tcp_pending_mutex);
    return true;
  }

  const bool queued = xQueueSend(arylic_tcp_queue, &item, 0) == pdTRUE;
  if (queued) {
    arylic_tcp_queued.fetch_add(1, std::memory_order_relaxed);
    if (pending == nullptr) pending = find_pending(host, port, true);
    if (pending != nullptr) {
      pending->last_enqueue_ms = item.enqueue_ms;
      strncpy(pending->last_payload, item.payload, ARYLIC_TCP_PAYLOAD_LEN - 1);
      pending->last_payload[ARYLIC_TCP_PAYLOAD_LEN - 1] = '\0';
    }
  }
  xSemaphoreGive(arylic_tcp_pending_mutex);

  if (!queued) ESP_LOGW("arylic_tcp", "queue full; command not queued");
  return queued;
}

inline bool wait_writable(int sock, uint32_t timeout_ms) {
  if (timeout_ms == 0) return false;
  fd_set write_set;
  FD_ZERO(&write_set);
  FD_SET(sock, &write_set);
  timeval tv{};
  tv.tv_sec = static_cast<int>(timeout_ms / 1000);
  tv.tv_usec = static_cast<int>((timeout_ms % 1000) * 1000);
  const int res = ::select(sock + 1, nullptr, &write_set, nullptr, &tv);
  return res > 0 && FD_ISSET(sock, &write_set);
}

inline uint32_t remaining_ms(uint32_t deadline_ms) {
  const uint32_t now = millis();
  const int32_t delta = static_cast<int32_t>(deadline_ms - now);
  return delta <= 0 ? 0u : static_cast<uint32_t>(delta);
}

inline bool send_payload(const char *host, uint16_t port, const std::string &payload, uint32_t timeout_ms = ARYLIC_TCP_TIMEOUT_MS) {
  if (host == nullptr || host[0] == '\0') {
    ESP_LOGW("arylic_tcp", "host not set");
    return false;
  }
  if (tcp_backoff_active()) {
    return false;
  }

  ArylicTcpRecent *recent = find_recent(host, port);
  if (recent != nullptr) {
    const uint32_t now = millis();
    if (now - recent->last_send_ms < ARYLIC_TCP_MIN_INTERVAL_MS) {
      const uint32_t wait_ms = ARYLIC_TCP_MIN_INTERVAL_MS - (now - recent->last_send_ms);
      vTaskDelay(pdMS_TO_TICKS(wait_ms));
    }
  }

  const uint8_t header[4] = {0x18, 0x96, 0x18, 0x20};
  uint32_t checksum = 0;
  for (uint8_t b : payload) checksum += b;

  std::vector<uint8_t> packet;
  packet.reserve(4 + 4 + 4 + 8 + payload.size());
  packet.insert(packet.end(), header, header + 4);
  append_le_u32(packet, static_cast<uint32_t>(payload.size()));
  append_le_u32(packet, checksum);
  for (int i = 0; i < 8; i++) packet.push_back(0x00);
  packet.insert(packet.end(), payload.begin(), payload.end());

  log_tx_throttled(host, port, payload);

  const bool payload_is_vol = payload.find(":VOL:") != std::string::npos;
  uint8_t max_attempts = payload_is_vol ? ARYLIC_TCP_VOL_MAX_ATTEMPTS : 2;
  if (max_attempts < 1) max_attempts = 1;
  bool sent_ok = false;

  for (uint8_t attempt = 1; attempt <= max_attempts; attempt++) {
    const uint32_t timeout_budget_ms = compute_timeout_budget_ms(timeout_ms);
    const uint32_t deadline_ms = millis() + timeout_budget_ms;
    int sock = ensure_persistent_socket(host, port, deadline_ms, attempt);
    if (sock < 0) {
      note_send_failure(host, port, "connect_fail");
      if (attempt < max_attempts) vTaskDelay(pdMS_TO_TICKS(ARYLIC_TCP_RETRY_DELAY_MS));
      continue;
    }

    size_t total_sent = 0;
    bool attempt_ok = true;
    while (total_sent < packet.size()) {
      const uint32_t wait_ms = remaining_ms(deadline_ms);
      if (wait_ms == 0) {
        ESP_LOGW("arylic_tcp", "send() timeout host=%s port=%u attempt=%u", host, (unsigned) port, (unsigned) attempt);
        attempt_ok = false;
        break;
      }
      if (!wait_writable(sock, wait_ms)) {
        ESP_LOGW("arylic_tcp", "send() wait timeout host=%s port=%u attempt=%u", host, (unsigned) port, (unsigned) attempt);
        attempt_ok = false;
        break;
      }

      const uint8_t *data = packet.data() + total_sent;
      const size_t remaining = packet.size() - total_sent;
      const ssize_t sent = ::send(sock, data, remaining, 0);
      if (sent > 0) {
        total_sent += static_cast<size_t>(sent);
        continue;
      }
      if (sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        continue;
      }
      log_socket_failure_errno("send()", host, port, errno, attempt);
      attempt_ok = false;
      break;
    }

    if (attempt_ok) {
      sent_ok = true;
      arylic_tcp_persistent_last_used_ms = millis();
      break;
    }

    close_persistent_socket();
    note_send_failure(host, port, "send_fail");
    if (attempt < max_attempts) vTaskDelay(pdMS_TO_TICKS(ARYLIC_TCP_RETRY_DELAY_MS));
  }

  if (!sent_ok) {
    return false;
  }

  note_send_success();
  if (recent != nullptr) {
    recent->last_send_ms = millis();
    note_burst_send(recent);
    strncpy(recent->last_sent_payload, payload.c_str(), ARYLIC_TCP_PAYLOAD_LEN - 1);
    recent->last_sent_payload[ARYLIC_TCP_PAYLOAD_LEN - 1] = '\0';
  }

  return true;
}

inline bool send_passthrough(const char *host, uint16_t port, const std::string &uart_cmd) {
  if (uart_cmd.empty()) {
    ESP_LOGW("arylic_tcp", "passthrough cmd empty");
    return false;
  }
  std::string payload = "MCU+PAS+RAKOIT:";
  payload += uart_cmd;
  if (payload.back() != '&') payload += "&";
  return enqueue_payload(host, port, payload);
}

inline bool send_passthrough(const char *host, uint16_t port, const char *uart_cmd) {
  if (uart_cmd == nullptr) {
    ESP_LOGW("arylic_tcp", "passthrough cmd null");
    return false;
  }
  return send_passthrough(host, port, std::string(uart_cmd));
}

inline std::vector<std::string> split_hosts(const std::string &csv) {
  std::vector<std::string> hosts;
  if (csv.empty()) return hosts;

  auto trim_ascii = [](std::string value) {
    size_t start = value.find_first_not_of(" \t\n\r[]\"'");
    size_t end = value.find_last_not_of(" \t\n\r[]\"'");
    if (start == std::string::npos || end == std::string::npos) return std::string();
    return value.substr(start, end - start + 1);
  };

  auto normalize_host_token = [&](std::string token) {
    token = trim_ascii(token);
    if (token.empty()) return std::string();

    std::string low = token;
    for (auto &c : low) c = (char) ::tolower(c);
    if (low == "unknown" || low == "unavailable" || low == "none" || low == "null") return std::string();

    const size_t scheme = token.find("://");
    if (scheme != std::string::npos) {
      token = token.substr(scheme + 3);
      const size_t slash = token.find('/');
      if (slash != std::string::npos) token = token.substr(0, slash);
      token = trim_ascii(token);
      if (token.empty()) return std::string();
    }

    if (!token.empty() && token[0] == '[') {
      const size_t close = token.find(']');
      if (close != std::string::npos) {
        return token.substr(0, close + 1);
      }
    }

    const size_t first_colon = token.find(':');
    const size_t last_colon = token.rfind(':');
    if (first_colon != std::string::npos && first_colon == last_colon) {
      std::string host_part = trim_ascii(token.substr(0, first_colon));
      std::string port_part = trim_ascii(token.substr(first_colon + 1));
      if (!host_part.empty() && !port_part.empty()) {
        char *end = nullptr;
        long parsed = strtol(port_part.c_str(), &end, 10);
        if (end != port_part.c_str() && *end == '\0' && parsed > 0 && parsed <= 65534) {
          return host_part;
        }
      }
    }

    return token;
  };

  std::string token;
  auto push_token = [&]() {
    std::string host = normalize_host_token(token);
    if (!host.empty()) hosts.push_back(host);
    token.clear();
  };

  for (char ch : csv) {
    if (ch == ',' || ch == ';' || ch == '|' || ch == '\n' || ch == '\r') {
      push_token();
      continue;
    }
    token.push_back(ch);
  }
  push_token();

  return hosts;
}

inline bool send_volume(const char *host, uint16_t port, int volume) {
  if (volume < 0) volume = 0;
  if (volume > 100) volume = 100;
  char cmd[24];
  snprintf(cmd, sizeof(cmd), "VOL:%d", volume);
  ESP_LOGI("arylic_tcp", "VOL enqueue host=%s port=%u value=%d", host ? host : "", (unsigned) port, volume);
  return send_passthrough(host, port, cmd);
}

inline bool send_volume_multi(const std::string &hosts_csv, uint16_t port, int volume) {
  auto hosts = split_hosts(hosts_csv);
  if (hosts.empty()) ESP_LOGW("arylic_tcp", "volume command has no hosts");
  bool ok = !hosts.empty();
  for (const auto &host : hosts) {
    const bool queued = send_volume(host.c_str(), port, volume);
    ok = queued && ok;
  }
  return ok;
}

inline bool send_mute(const char *host, uint16_t port, bool muted) {
  char cmd[16];
  snprintf(cmd, sizeof(cmd), "MUT:%d", muted ? 1 : 0);
  return send_passthrough(host, port, cmd);
}

inline bool send_mute_multi(const std::string &hosts_csv, uint16_t port, bool muted) {
  auto hosts = split_hosts(hosts_csv);
  if (hosts.empty()) ESP_LOGW("arylic_tcp", "mute command has no hosts");
  bool ok = !hosts.empty();
  for (const auto &host : hosts) {
    const bool queued = send_mute(host.c_str(), port, muted);
    ok = queued && ok;
  }
  return ok;
}

}  // namespace arylic_tcp
}  // namespace esphome
