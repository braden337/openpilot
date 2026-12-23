#include "system/camerad/cameras/camera_common.h"

#include <csignal>
#include <cstdlib>
#include <cstring>
#include <sched.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <unistd.h>

int main(int argc, char **argv) {
  // CameraConfig reads these at static initialization, before main.
  if (!getenv("DISABLE_ROAD") || !getenv("DISABLE_WIDE_ROAD") || getenv("DISABLE_DRIVER") ||
      getenv("LOG_RAW_FRAMES") || getenv("CTRL_EXP_FROM_PARAMS") || getenv("DEBUG_FRAMES")) return 1;
  if (argc == 2 && strcmp(argv[1], "--check") == 0) return 0;  // Linker smoke test, no device access.
  if (!getenv("OPENPILOT_PREFIX") || argc != 2 || getppid() <= 1 || atoi(argv[1]) != getppid()) return 1;
  if (prctl(PR_SET_PDEATHSIG, SIGKILL) != 0 || atoi(argv[1]) != getppid()) return 1;

  // Never depend on IsOffroad, the manager, or a specific online core.
  struct sched_param param = {};
  struct rlimit limit = {0, 0};
  if (sched_setscheduler(0, SCHED_OTHER, &param) || setrlimit(RLIMIT_CORE, &limit)) return 1;
  alarm(35);  // Independent upper bound if setup hangs during a 30 s scan.
  camerad_thread();
  return 0;
}
