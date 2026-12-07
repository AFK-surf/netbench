#include <signal.h>
#include <stdint.h>

static volatile sig_atomic_t g_stop = 0;

static void on_sig(int sig) {
    (void)sig;
    g_stop = 1;
}

int main(void) {
    signal(SIGTERM, on_sig);
    signal(SIGINT, on_sig);
    volatile uint64_t x = 0x123456789abcdef0ULL;
    while (!g_stop) {
        x = x * 6364136223846793005ULL + 1442695040888963407ULL;
        x ^= (x >> 33);
    }
    return (int)(x & 1U);
}
