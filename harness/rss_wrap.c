#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static volatile pid_t g_child = -1;

static void forward_sig(int sig) {
    if (g_child > 0) kill(g_child, sig);
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: %s <rss_file> <cmd> [args...]\n", argv[0]);
        return 2;
    }
    const char *rss_file = argv[1];
    signal(SIGTERM, forward_sig);
    signal(SIGINT, forward_sig);

    pid_t pid = -1;
    int rc = posix_spawnp(&pid, argv[2], NULL, NULL, &argv[2], environ);
    if (rc != 0) {
        errno = rc;
        perror("posix_spawnp");
        return 127;
    }
    g_child = pid;

    int status = 0;
    struct rusage ru;
    while (wait4(pid, &status, 0, &ru) < 0) {
        if (errno == EINTR) continue;
        perror("wait4");
        return 1;
    }
    long kb = ru.ru_maxrss;
#ifdef __APPLE__
    kb /= 1024;
#endif
    FILE *f = fopen(rss_file, "w");
    if (f) {
        fprintf(f, "%ld\n", kb);
        fclose(f);
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 1;
}
