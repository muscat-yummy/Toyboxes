// Optional Linux-only measurement helper, never linked into ToyBoxes.
// A small parent avoids the Python harness's pre-exec RSS contaminating wait4.
#define _DEFAULT_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 2) {
        fputs("usage: bench-rss /path/to/toyboxes [args...]\n", stderr);
        return 2;
    }
    pid_t child = fork();
    if (child < 0) {
        perror("fork");
        return 1;
    }
    if (child == 0) {
        struct rlimit bound = {128 * 1024 * 1024, 128 * 1024 * 1024};
        if (setrlimit(RLIMIT_AS, &bound)) {
            perror("setrlimit");
            _exit(1);
        }
        execv(argv[1], argv + 1);
        perror("execv");
        _exit(1);
    }
    int status;
    struct rusage usage;
    if (wait4(child, &status, 0, &usage) != child) {
        perror("wait4");
        return 1;
    }
    long long cpu_us = ((long long)usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) * 1000000
        + usage.ru_utime.tv_usec + usage.ru_stime.tv_usec;
    fprintf(stderr, "maxrss_kib=%ld\nchild_cpu_us=%lld\n", usage.ru_maxrss, cpu_us);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
